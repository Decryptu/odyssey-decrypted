#!/usr/bin/env python3
"""Monte Carlo seed pacing simulator for Odyssey Decrypted.

Loads the apworld's real data files (`data/regions.json`, `data/locations.json`,
`data/items.json`, `data/categories.json`), builds the filtered location graph
and item pool for any option set, runs AP-style assumed-fill placement across
N random seeds, and measures sphere-by-sphere progression pacing:

  - Fill success rate (and pool / location counts)
  - Spheres to goal (mean / median / p90 / min / max)
  - Check utilization at goal (% of checks reachable when goal opens)
  - Per-kingdom unlock spheres along the Odyssey chain
  - Longest kingdom-to-kingdom stall (pacing smoothness)
  - Top bottleneck items (captures / kingdom moons gating late spheres)

Standalone: requires only the Python 3.10+ standard library (no Archipelago
checkout needed).

Examples:
    python tools/simulate_pacing.py
    python tools/simulate_pacing.py --preset default,capturesanity,festival_caps,lean --seeds 200
    python tools/simulate_pacing.py --preset capturesanity --option sand_moon_count=12 --option difficult_mode=true
    python tools/simulate_pacing.py --preset all --seeds 100 --json
"""

from __future__ import annotations

import argparse
import json
import math
import random
import re
import statistics
import sys
from collections import Counter, deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "apworld" / "smo_archipelago" / "data"

# Mirrors apworld/smo_archipelago/hooks/World.py
KINGDOM_MOON_GATES: dict[str, int] = {
    "Cascade":  5,
    "Sand":    16,
    "Lake":     8,
    "Wooded":  16,
    "Lost":    10,
    "Metro":   20,
    "Snow":    10,
    "Seaside": 10,
    "Luncheon": 18,
    "Ruined":   3,
    "Bowser's": 8,
}

KINGDOM_MOON_COUNT_OPTIONS: dict[str, str] = {
    "Cascade":  "cascade_moon_count",
    "Sand":     "sand_moon_count",
    "Lake":     "lake_moon_count",
    "Wooded":   "wooded_moon_count",
    "Lost":     "lost_moon_count",
    "Metro":    "metro_moon_count",
    "Snow":     "snow_moon_count",
    "Seaside":  "seaside_moon_count",
    "Luncheon": "luncheon_moon_count",
    "Ruined":   "ruined_moon_count",
    "Bowser's": "bowsers_moon_count",
}

MOON_COUNT_FLOORS: dict[str, int] = {
    "cascade_moon_count":  3,
    "sand_moon_count":     12,
    "lake_moon_count":     6,
    "wooded_moon_count":   12,
    "lost_moon_count":     10,
    "metro_moon_count":    16,
    "snow_moon_count":     8,
    "seaside_moon_count":  8,
    "luncheon_moon_count": 14,
    "ruined_moon_count":   1,
    "bowsers_moon_count":  6,
}

FESTIVAL_ITEMS_TO_DROP: frozenset[str] = frozenset({
    "Snow Kingdom Power Moon", "Snow Kingdom Multi-Moon",
    "Seaside Kingdom Power Moon", "Seaside Kingdom Multi-Moon",
    "Luncheon Kingdom Power Moon", "Luncheon Kingdom Multi-Moon",
    "Ruined Kingdom Power Moon", "Ruined Kingdom Multi-Moon",
    "Bowser's Kingdom Power Moon", "Bowser's Kingdom Multi-Moon",
    "Moon Kingdom Power Moon",
    "Ty-foo", "Shiverian Racer", "Snow Cheep Cheep", "Gushen",
    "Lava Bubble", "Volbonan", "Hammer Bro", "Meat", "Fire Piranha Plant",
    "Pokio", "Jizo", "Bowser Statue", "Parabones", "Banzai Bill",
    "Chargin' Chuck",
    "Snow Kingdom Pass", "Seaside Kingdom Pass", "Luncheon Kingdom Pass",
    "Bowser's Kingdom Pass", "Moon Kingdom Pass",
})

FESTIVAL_REGIONS_TO_EMPTY: tuple[str, ...] = (
    "Snow Kingdom",
    "Seaside Kingdom", "Very Early Luncheon",
    "Luncheon Kingdom", "Ruined Kingdom", "Pokino",
    "Bowser's Kingdom", "Moon Kingdom",
)

GOAL_TO_VICTORY: dict[str, str] = {
    "mushroom_kingdom": "Arrive in the Mushroom Kingdom",
    "festival": "Metro: A Traditional Festival!",
    "dark_side": "Dark Side: Arrival at Rabbit Ridge!",
    "darker_side": "Darker Side: Long Journey's End",
    "moon_hunt": "Moon Hunt",
}

# Goal -> moon-total options it is gated on.
MOON_GOAL_OPTIONS: dict[str, tuple[str, ...]] = {
    "dark_side": ("dark_side_moons",),
    "darker_side": ("dark_side_moons", "darker_side_moons"),
    "moon_hunt": ("moon_hunt_moons",),
}
MOON_GOAL_MAX_DENSITY = 0.9

KINGDOM_CHAIN_ORDER: tuple[str, ...] = (
    "Cascade Kingdom",
    "Sand Kingdom",
    "Cap Kingdom",
    "Lake Kingdom",
    "Wooded Kingdom",
    "Lost Kingdom",
    "Night Metro",
    "Cloud Kingdom",
    "Metro Kingdom",
    "Snow Kingdom",
    "Seaside Kingdom",
    "Luncheon Kingdom",
    "Ruined Kingdom",
    "Bowser's Kingdom",
    "Moon Kingdom",
    "Dark Side",
    "Darker Side",
)

PEACE_TOGGLES: tuple[str, ...] = (
    "include_cap_peace_moons",
    "include_cascade_peace_moons",
    "include_sand_peace_moons",
    "include_lake_peace_moons",
    "include_wooded_peace_moons",
    "include_lost_peace_moons",
    "include_metro_peace_moons",
    "include_snow_peace_moons",
    "include_seaside_peace_moons",
    "include_luncheon_peace_moons",
    "include_bowsers_peace_moons",
    "include_cloud_peace_moons",
)

CLUSTER_TOGGLES: tuple[str, ...] = (
    "include_deep_woods_moons",
    "include_minigame_moons",
    "include_hint_art_moons",
    "include_tourist_moons",
    "include_long_course_moons",
    "include_precision_capture_moons",
)


def default_options() -> dict[str, Any]:
    opts: dict[str, Any] = {
        "goal": "mushroom_kingdom",
        "capturesanity": False,
        "talkatoo_mode": False,
        "difficult_mode": False,
        "dark_side_moons": 250,
        "darker_side_moons": 350,
        "moon_hunt_moons": 150,
        "kingdom_order": "linear",
        "shop_checks": False,
    }
    for k in PEACE_TOGGLES + CLUSTER_TOGGLES:
        opts[k] = True
    # None = no cap (keep full items.json count)
    for opt in KINGDOM_MOON_COUNT_OPTIONS.values():
        opts[opt] = None
    return opts


def build_presets() -> dict[str, dict[str, Any]]:
    def merged(**overrides: Any) -> dict[str, Any]:
        o = default_options()
        o.update(overrides)
        return o

    lean_overrides: dict[str, Any] = {"capturesanity": True}
    for k in CLUSTER_TOGGLES:
        lean_overrides[k] = False

    no_peace_overrides: dict[str, Any] = {"capturesanity": True}
    for k in PEACE_TOGGLES:
        no_peace_overrides[k] = False

    min_moons_overrides: dict[str, Any] = {"capturesanity": True, **MOON_COUNT_FLOORS}

    return {
        "default": merged(),
        "capturesanity": merged(capturesanity=True),
        "festival": merged(goal="festival", capturesanity=False),
        "festival_caps": merged(goal="festival", capturesanity=True),
        "lean": merged(**lean_overrides),
        "no_peace": merged(**no_peace_overrides),
        "min_moons": merged(**min_moons_overrides),
        "talkatoo": merged(capturesanity=True, talkatoo_mode=True),
        "difficult": merged(capturesanity=True, difficult_mode=True),
        "dark_side": merged(goal="dark_side"),
        "darker_side": merged(goal="darker_side"),
        "moon_hunt": merged(goal="moon_hunt"),
        "open_forks": merged(kingdom_order="open_forks"),
        "passes": merged(kingdom_order="kingdom_passes", capturesanity=True),
        "shops": merged(shop_checks=True, capturesanity=True),
    }


PRESETS: dict[str, dict[str, Any]] = build_presets()


# ---------------------------------------------------------------------------
# Data loading & rule compilation
# ---------------------------------------------------------------------------

@dataclass
class RawApworldData:
    regions: dict[str, dict[str, Any]]
    locations: list[dict[str, Any]]
    items: list[dict[str, Any]]
    categories: dict[str, dict[str, Any]]


def load_apworld_data(data_dir: Path = DATA_DIR) -> RawApworldData:
    with open(data_dir / "regions.json", encoding="utf-8") as f:
        regions = json.load(f)
    with open(data_dir / "locations.json", encoding="utf-8") as f:
        locations = json.load(f)
    with open(data_dir / "items.json", encoding="utf-8") as f:
        items = json.load(f)
    with open(data_dir / "categories.json", encoding="utf-8") as f:
        categories = json.load(f)
    return RawApworldData(regions=regions, locations=locations, items=items, categories=categories)


def _needs_metro_peace(loc: Mapping[str, Any]) -> bool:
    if "Metro Peace" in (loc.get("category") or []):
        return True
    req = loc.get("requires", "")
    if isinstance(req, str) and "MetroPeace(" in req:
        return True
    return False


def _is_category_enabled(cat_name: str, categories: Mapping[str, dict[str, Any]], options: Mapping[str, Any]) -> bool:
    if cat_name == "Kingdom Pass":
        return options.get("kingdom_order") == "kingdom_passes"
    if cat_name == "Snow/Seaside Peace":
        return bool(options.get("include_snow_peace_moons", True) or options.get("include_seaside_peace_moons", True))
    cat = categories.get(cat_name)
    if not cat:
        return True
    yaml_opts = cat.get("yaml_option") or []
    for opt in yaml_opts:
        negated = opt.startswith("!")
        key = opt[1:] if negated else opt
        val = bool(options.get(key, True))
        if negated:
            val = not val
        if not val:
            return False
    return True


def _is_location_enabled(loc: Mapping[str, Any], categories: Mapping[str, dict[str, Any]], options: Mapping[str, Any]) -> bool:
    cats = loc.get("category") or []
    if not cats:
        return True
    for c in cats:
        if not _is_category_enabled(c, categories, options):
            return False
    return True


# Fast boolean rule evaluator: compiles resolved `requires` strings into
# lightweight tuples evaluated against `owned: dict[str, int]`.

_FUNC_RE = re.compile(r"\{(\w+)\(([^)]*)\)\}")
_TOKEN_RE = re.compile(r"\(|\)|\bAND\b|\bOR\b|!|\|[^|]+\||KINGDOM_MOONS\[[^\]]+\]|TOTAL_MOONS\[\d+\]|[01]", re.IGNORECASE)

_ALWAYS_TRUE_FUNCS = frozenset({
    "SwimOrCheepCheep", "SwimOrCapJump", "CheepCheepOrGroundPound",
    "ShermOrLongJump", "FromTheTopOfTheTower", "WallJumpOrPole",
    "TyfooOrScaleATallWall", "PostEarlyLuncheon", "ClimbToTheMeat",
    "JumpHigh", "ScaleAWall", "ScaleAWallNoTripleJump", "NiceFrame",
})


# Captures needed for all of a kingdom's regional coins, from hooks/Rules.py.
_REGIONAL_CAPTURES: dict[str, tuple[str, ...]] = {
    "RegionalCap": ("Paragoomba",),
    "RegionalCascade": (),
    "RegionalSand": ("Bullet Bill", "Knucklotec's Fist", "Mini Rocket", "Goomba"),
    "RegionalLake": ("Zipper",),
    "RegionalWooded": ("Sherm", "Uproot", "Boulder"),
    "RegionalLost": ("Tropical Wiggler",),
    "RegionalMetro": ("Manhole", "Mini Rocket"),
    "RegionalSnow": ("Ty-foo", "Goomba"),
    "RegionalSeaside": ("Gushen",),
    "RegionalLuncheon": ("Hammer Bro", "Volbonan", "Meat", "Lava Bubble"),
    "RegionalBowser": ("Pokio",),
}


def _moon_worth(name: str) -> int:
    if name.endswith(" Kingdom Multi-Moon"):
        return 3
    return 1 if name.endswith(" Kingdom Power Moon") else 0


def _total_moons(owned: Mapping[str, int]) -> int:
    return sum(count * _moon_worth(name) for name, count in owned.items())


class RuleCompiler:
    """Resolves apworld `{Func(args)}` macros against options & pool counts,
    then compiles the resulting boolean expression into a fast callable."""

    def __init__(
        self,
        regions: Mapping[str, dict[str, Any]],
        options: Mapping[str, Any],
        pool_counts: Mapping[str, int],
        captures: tuple[str, ...] = (),
    ):
        self.captures = captures
        self.regions = regions
        self.options = options
        self.pool_counts = pool_counts
        self.capturesanity = bool(options.get("capturesanity", False))
        self.difficult = bool(options.get("difficult_mode", False))
        self.talkatoo = bool(options.get("talkatoo_mode", False))
        self.starting_regions = [r for r, cfg in regions.items() if cfg.get("starting")]

    def _region_path_to(self, target: str) -> list[str]:
        queue: deque[tuple[str, list[str]]] = deque((s, [s]) for s in self.starting_regions)
        seen = set(self.starting_regions)
        while queue:
            node, path = queue.popleft()
            if node == target:
                return path
            for nxt in self.regions.get(node, {}).get("connects_to") or []:
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append((nxt, path + [nxt]))
        return []

    def _opt_one(self, item: str) -> str:
        if not item:
            return "1"
        cleaned = item.strip().lstrip("|").rstrip("|")
        parts = cleaned.split(":")
        name = parts[0].strip()
        need = int(parts[1].strip()) if len(parts) > 1 and parts[1].strip().isdigit() else 1
        avail = self.pool_counts.get(name, 0)
        clamped = max(0, min(need, avail))
        return "1" if clamped == 0 else f"|{name}:{clamped}|"

    def _eval_func(self, fn: str, arg_str: str) -> str:
        args = [a.strip() for a in arg_str.split(",") if a.strip() != ""]
        if fn in _ALWAYS_TRUE_FUNCS:
            return "1"
        if fn == "DifficultMode":
            return "1" if self.difficult else "0"
        if fn == "YamlDisabled":
            opt_name = args[0] if args else ""
            return "0" if bool(self.options.get(opt_name, False)) else "1"
        if fn == "SandPeace":
            return "(|Bullet Bill| AND |Knucklotec's Fist|)" if self.capturesanity else "1"
        if fn == "LakePeace":
            return "|Zipper|" if self.capturesanity else "1"
        if fn == "LakeDifficult":
            return "1" if self.difficult else self._eval_func("LakePeace", "")
        if fn == "WoodedPeace":
            return "(|Uproot| AND |Sherm|)" if self.capturesanity else "1"
        if fn == "WoodedDifficult":
            return "1" if self.difficult else self._opt_one("Uproot")
        if fn == "PostNightMetro":
            return "|Sherm|" if self.capturesanity else "1"
        if fn == "PostTrumpeter":
            return "|Sherm|" if self.capturesanity else "1"
        if fn == "MetroPeace":
            return "(|Sherm| AND |Manhole|)" if self.capturesanity else "1"
        if fn == "SnowPeace":
            return "(|Ty-foo| AND |Shiverian Racer|)" if self.capturesanity else "1"
        if fn == "SeasidePeace":
            return "|Gushen|" if self.capturesanity else "1"
        if fn == "SnowSeasidePeace":
            return "((|Ty-foo| AND |Shiverian Racer|) OR |Gushen|)" if self.capturesanity else "1"
        if fn == "LuncheonPeace":
            return "(|Hammer Bro| AND |Meat| AND |Lava Bubble|)" if self.capturesanity else "1"
        if fn == "BowserPeace":
            return "|Pokio|" if self.capturesanity else "1"
        if fn == "Meat":
            return "(|Hammer Bro| AND |Meat|)" if self.capturesanity else "1"
        if fn == "UprootOrFireBro":
            return "(|Uproot| OR |Fire Bro|)" if self.capturesanity else "1"
        if fn == "Lighthouse":
            return "(|Gushen| OR |Cheep Cheep|)" if self.capturesanity else "1"
        if fn == "KingdomMoons":
            kingdom = args[0]
            need = int(args[1])
            if need <= 0:
                return "1"
            pm = self.pool_counts.get(f"{kingdom} Kingdom Power Moon", 0)
            mm = self.pool_counts.get(f"{kingdom} Kingdom Multi-Moon", 0)
            if pm + 3 * mm < need:
                return "0"
            return f"KINGDOM_MOONS[{kingdom}:{need}]"
        if fn == "OpenForks":
            return "0" if self.options.get("kingdom_order") == "linear" else "1"
        if fn == "KingdomPass":
            if self.options.get("kingdom_order") != "kingdom_passes":
                return "1"
            return f"|{args[0]} Kingdom Pass|"
        if fn == "GoalMoons":
            return f"TOTAL_MOONS[{int(self.options[args[0] + '_moons'])}]"
        if fn == "AllCaptures" or fn in _REGIONAL_CAPTURES:
            needed = self.captures if fn == "AllCaptures" else _REGIONAL_CAPTURES[fn]
            if not self.capturesanity or not needed:
                return "1"
            return "(" + " AND ".join(f"|{c}|" for c in needed) + ")"
        if fn == "OptOne":
            return self._opt_one(arg_str)
        if fn == "OptAll":
            s = arg_str
            for atom in re.findall(r"\|[^|]+\|", s):
                s = s.replace(atom, self._opt_one(atom))
            return f"({s})" if s.strip() else "1"
        if fn == "TalkatooReach":
            if not self.talkatoo:
                return "1"
            target = f"{args[0]} Kingdom"
            clauses = []
            for rname in self._region_path_to(target):
                raw_req = self.regions.get(rname, {}).get("requires", "")
                res = self.resolve_string(raw_req)
                if res and res != "1":
                    clauses.append(f"({res})")
            return "(" + " AND ".join(clauses) + ")" if clauses else "1"
        raise ValueError(f"Unknown rule function {fn!r}({arg_str!r})")

    def resolve_string(self, req: Any) -> str:
        if not req or isinstance(req, list):
            return "1"
        s = str(req).strip()
        if not s:
            return "1"
        # Resolve iteratively in case nested macros expand into other macros.
        for _ in range(6):
            matches = list(_FUNC_RE.finditer(s))
            if not matches:
                break
            out_parts = []
            last = 0
            for m in matches:
                out_parts.append(s[last:m.start()])
                out_parts.append(self._eval_func(m.group(1), m.group(2)))
                last = m.end()
            out_parts.append(s[last:])
            s = "".join(out_parts)
        return s.strip() or "1"

    def compile(self, req: Any) -> Callable[[Mapping[str, int]], bool]:
        resolved = self.resolve_string(req)
        if resolved == "1":
            return _TRUE_FN
        if resolved == "0":
            return _FALSE_FN

        tokens = _TOKEN_RE.findall(resolved)
        if not tokens:
            return _TRUE_FN

        # Shunting-yard to RPN
        prec = {"OR": 1, "AND": 2, "!": 3}
        output: list[Any] = []
        ops: list[str] = []

        for tok in tokens:
            upper = tok.upper()
            if tok == "(":
                ops.append(tok)
            elif tok == ")":
                while ops and ops[-1] != "(":
                    output.append(("OP", ops.pop()))
                if ops:
                    ops.pop()
            elif upper in ("AND", "OR") or tok == "!":
                op = upper if upper in ("AND", "OR") else "!"
                while ops and ops[-1] != "(" and prec.get(ops[-1], 0) >= prec[op]:
                    output.append(("OP", ops.pop()))
                ops.append(op)
            elif tok == "1":
                output.append(("CONST", True))
            elif tok == "0":
                output.append(("CONST", False))
            elif tok.startswith("KINGDOM_MOONS["):
                inner = tok[len("KINGDOM_MOONS["):-1]
                k, n_s = inner.rsplit(":", 1)
                output.append(("KM", f"{k} Kingdom Power Moon", f"{k} Kingdom Multi-Moon", int(n_s)))
            elif tok.startswith("TOTAL_MOONS["):
                output.append(("TM", int(tok[len("TOTAL_MOONS["):-1])))
            elif tok.startswith("|") and tok.endswith("|"):
                inner = tok[1:-1].strip()
                if inner.startswith("@"):
                    output.append(("CONST", False))
                else:
                    parts = inner.split(":")
                    name = parts[0].strip()
                    need = int(parts[1].strip()) if len(parts) > 1 and parts[1].strip().isdigit() else 1
                    output.append(("ITEM", name, need))

        while ops:
            op = ops.pop()
            if op != "(":
                output.append(("OP", op))

        rpn = tuple(output)

        # Fast-path common single-atom rules
        if len(rpn) == 1:
            node = rpn[0]
            if node[0] == "CONST":
                return _TRUE_FN if node[1] else _FALSE_FN
            if node[0] == "ITEM":
                name, need = node[1], node[2]
                return lambda owned, _n=name, _c=need: owned.get(_n, 0) >= _c
            if node[0] == "KM":
                pm, mm, need = node[1], node[2], node[3]
                return lambda owned, _p=pm, _m=mm, _c=need: owned.get(_p, 0) + 3 * owned.get(_m, 0) >= _c

        def _eval(owned: Mapping[str, int], _rpn: tuple = rpn) -> bool:
            stack: list[bool] = []
            for node in _rpn:
                kind = node[0]
                if kind == "ITEM":
                    stack.append(owned.get(node[1], 0) >= node[2])
                elif kind == "KM":
                    stack.append(owned.get(node[1], 0) + 3 * owned.get(node[2], 0) >= node[3])
                elif kind == "TM":
                    stack.append(_total_moons(owned) >= node[1])
                elif kind == "CONST":
                    stack.append(node[1])
                else:
                    op = node[1]
                    if op == "AND":
                        b = stack.pop()
                        a = stack.pop()
                        stack.append(a and b)
                    elif op == "OR":
                        b = stack.pop()
                        a = stack.pop()
                        stack.append(a or b)
                    elif op == "!":
                        stack.append(not stack.pop())
            return stack[-1] if stack else True

        return _eval


def _TRUE_FN(_owned: Mapping[str, int]) -> bool:
    return True


def _FALSE_FN(_owned: Mapping[str, int]) -> bool:
    return False


# ---------------------------------------------------------------------------
# Compiled world model for a single option set
# ---------------------------------------------------------------------------

@dataclass
class CompiledLocation:
    name: str
    region: str
    rule: Callable[[Mapping[str, int]], bool]
    filler_only: bool


@dataclass
class CompiledWorld:
    options: dict[str, Any]
    starting_regions: list[str]
    region_edges: dict[str, list[str]]
    region_rules: dict[str, Callable[[Mapping[str, int]], bool]]
    locations: list[CompiledLocation]
    victory_region: str
    victory_rule: Callable[[Mapping[str, int]], bool]
    progression_items: list[str]
    filler_count: int
    progression_set: frozenset[str]
    active_kingdoms: list[str]


def build_compiled_world(raw: RawApworldData, options: Mapping[str, Any]) -> CompiledWorld:
    opts = default_options()
    opts.update(options)
    goal = str(opts["goal"])
    if goal not in GOAL_TO_VICTORY:
        raise ValueError(f"Unknown goal {goal!r}; expected one of {sorted(GOAL_TO_VICTORY)}")
    victory_name = GOAL_TO_VICTORY[goal]
    is_festival = (goal == "festival")

    # 1. Filter locations
    active_locs_raw: list[dict[str, Any]] = []
    victory_loc_raw: dict[str, Any] | None = None
    for loc in raw.locations:
        name = loc["name"]
        if loc.get("victory"):
            if name == victory_name:
                victory_loc_raw = loc
            continue
        if is_festival:
            if loc["region"] in FESTIVAL_REGIONS_TO_EMPTY:
                continue
            if loc["region"] in ("Metro Kingdom", "Night Metro") and _needs_metro_peace(loc):
                continue
            if "Shop" in (loc.get("category") or []) and loc["region"] == "Metro Kingdom":
                continue
        if not _is_location_enabled(loc, raw.categories, opts):
            continue
        active_locs_raw.append(loc)

    if victory_loc_raw is None:
        raise RuntimeError(f"Victory location {victory_name!r} not found in locations.json")

    # 2. Build item pool (mirroring hooks/World.py)
    # Each entry: (name, is_progression)
    pool: list[tuple[str, bool]] = []
    for item in raw.items:
        cats = item.get("category") or []
        if not all(_is_category_enabled(c, raw.categories, opts) for c in cats):
            continue
        name = item["name"]
        if is_festival and name in FESTIVAL_ITEMS_TO_DROP:
            continue
        count = int(item.get("count", 1))
        is_prog = bool(item.get("progression", False))
        if is_festival and name in ("Metro Kingdom Power Moon", "Metro Kingdom Multi-Moon"):
            is_prog = False
        for _ in range(count):
            pool.append((name, is_prog))

    # Apply per-kingdom moon count caps (PMs dropped first, preserving MMs)
    for kingdom, opt_name in KINGDOM_MOON_COUNT_OPTIONS.items():
        cap = opts.get(opt_name)
        if cap is None:
            continue
        cap = int(cap)
        pm_name = f"{kingdom} Kingdom Power Moon"
        mm_name = f"{kingdom} Kingdom Multi-Moon"
        pm_idx = [i for i, (n, _) in enumerate(pool) if n == pm_name]
        mm_idx = [i for i, (n, _) in enumerate(pool) if n == mm_name]
        current = len(pm_idx) + len(mm_idx)
        if current <= cap:
            continue
        to_drop = current - cap
        drop_idx = sorted(
            pm_idx[:min(to_drop, len(pm_idx))] + mm_idx[:max(0, to_drop - len(pm_idx))],
            reverse=True,
        )
        for idx in drop_idx:
            pool.pop(idx)

    # Demote surplus progression kingdom moons to useful (keeps progression tight)
    for kingdom, threshold in KINGDOM_MOON_GATES.items():
        pm_name = f"{kingdom} Kingdom Power Moon"
        mm_name = f"{kingdom} Kingdom Multi-Moon"
        mm_prog_idx = [i for i, (n, p) in enumerate(pool) if n == mm_name and p]
        pm_prog_idx = [i for i, (n, p) in enumerate(pool) if n == pm_name and p]
        mms_kept = min(len(mm_prog_idx), threshold // 3)
        pms_kept = min(len(pm_prog_idx), max(0, threshold - 3 * mms_kept))
        for idx in mm_prog_idx[mms_kept:]:
            pool[idx] = (pool[idx][0], False)
        for idx in pm_prog_idx[pms_kept:]:
            pool[idx] = (pool[idx][0], False)

    # Moon-count goals: promote moons until the goal is in logic, or lower it.
    goal_options = MOON_GOAL_OPTIONS.get(goal, ())
    if goal_options:
        if len(goal_options) == 2:
            opts[goal_options[1]] = max(opts[goal_options[0]], opts[goal_options[1]])
        need = max(opts[o] for o in goal_options)
        total = sum(_moon_worth(n) for n, p in pool if p)
        advancement = sum(p for _, p in pool)
        limit = int(len(active_locs_raw) * MOON_GOAL_MAX_DENSITY)
        spare = [i for i, (n, p) in enumerate(pool) if not p and _moon_worth(n)]
        for i in sorted(spare, key=lambda i: -_moon_worth(pool[i][0])):
            if total >= need or advancement >= limit:
                break
            pool[i] = (pool[i][0], True)
            total += _moon_worth(pool[i][0])
            advancement += 1
        for o in goal_options:
            opts[o] = min(opts[o], total)

    # Count total pool items (including demoted useful moons, since KingdomMoons
    # can consume any moon of that kingdom, not just those tagged progression)
    pool_counts = Counter(n for n, _ in pool)

    # Progression items for assumed-fill: all items tagged progression.
    # Also note: demoted moons of a gated kingdom still help reach gates in
    # playthroughs (a player doesn't distinguish progression vs useful Sand moons),
    # so we keep track of all pool items and place progression first via
    # assumed-fill, then non-progression randomly.
    progression_items = [n for n, p in pool if p]
    non_progression_items = [n for n, p in pool if not p]

    # Match pool size to location count (trim non-progression or pad filler)
    loc_count = len(active_locs_raw)
    if len(progression_items) + len(non_progression_items) > loc_count:
        keep_non_prog = max(0, loc_count - len(progression_items))
        non_progression_items = non_progression_items[:keep_non_prog]
    filler_pad = max(0, loc_count - len(progression_items) - len(non_progression_items))
    non_progression_items.extend(["Filler"] * filler_pad)

    # 3. Compile region and location rules
    compiler = RuleCompiler(
        raw.regions, opts, pool_counts,
        tuple(i["name"] for i in raw.items
              if "Capture" in (i.get("category") or []) and pool_counts.get(i["name"])),
    )
    starting_regions = list(compiler.starting_regions)
    region_edges = {r: list(cfg.get("connects_to") or []) for r, cfg in raw.regions.items()}
    region_rules = {r: compiler.compile(cfg.get("requires", "")) for r, cfg in raw.regions.items()}

    compiled_locs = [
        CompiledLocation(
            name=loc["name"],
            region=loc["region"],
            rule=compiler.compile(loc.get("requires", "")),
            filler_only=bool(loc.get("filler_only", False)),
        )
        for loc in active_locs_raw
    ]
    victory_rule = compiler.compile(victory_loc_raw.get("requires", ""))

    # Active kingdoms for reporting
    active_kingdoms = [
        k for k in KINGDOM_CHAIN_ORDER
        if not (is_festival and k in FESTIVAL_REGIONS_TO_EMPTY)
    ]

    # Store full non-progression list in progression_items/filler? Keep both cleanly:
    # We'll return non_progression_items via a dedicated field by packing into
    # CompiledWorld below.
    world = CompiledWorld(
        options=opts,
        starting_regions=starting_regions,
        region_edges=region_edges,
        region_rules=region_rules,
        locations=compiled_locs,
        victory_region=victory_loc_raw["region"],
        victory_rule=victory_rule,
        progression_items=progression_items,
        filler_count=len(non_progression_items),
        progression_set=frozenset(progression_items),
        active_kingdoms=active_kingdoms,
    )
    # Attach exact non-progression names so playthroughs get real Useful moons too!
    world._non_progression_items = non_progression_items  # type: ignore[attr-defined]
    return world


# ---------------------------------------------------------------------------
# Assumed-fill + sphere-by-sphere simulation
# ---------------------------------------------------------------------------

def _reachable_regions(world: CompiledWorld, owned: Mapping[str, int]) -> set[str]:
    reached: set[str] = set()
    queue: deque[str] = deque()
    for s in world.starting_regions:
        if world.region_rules[s](owned):
            reached.add(s)
            queue.append(s)
    while queue:
        cur = queue.popleft()
        for nxt in world.region_edges.get(cur, ()):
            if nxt not in reached and world.region_rules[nxt](owned):
                reached.add(nxt)
                queue.append(nxt)
    return reached


def _sweep_state(
    world: CompiledWorld,
    placement: list[str | None],
    base_owned: Counter[str],
) -> tuple[set[str], set[int]]:
    """Expand reachable regions & locations starting from `base_owned`,
    collecting any already-placed progression items along the way."""
    owned = Counter(base_owned)
    collected_locs: set[int] = set()
    while True:
        regions = _reachable_regions(world, owned)
        gained = False
        for idx, loc in enumerate(world.locations):
            if idx in collected_locs:
                continue
            if loc.region in regions and loc.rule(owned):
                collected_locs.add(idx)
                placed = placement[idx]
                if placed is not None and placed != "Filler":
                    owned[placed] += 1
                    gained = True
        if not gained:
            return regions, collected_locs


@dataclass
class SeedResult:
    fill_ok: bool
    beatable: bool
    spheres_to_goal: int = 0
    checks_to_goal: int = 0
    total_locations: int = 0
    kingdom_unlock_sphere: dict[str, int] = field(default_factory=dict)
    longest_kingdom_gap: int = 0
    bottleneck_items: list[str] = field(default_factory=list)


def simulate_single_seed(world: CompiledWorld, rng: random.Random) -> SeedResult:
    n_locs = len(world.locations)
    non_prog_items: list[str] = list(world._non_progression_items)  # type: ignore[attr-defined]
    if len(world.progression_items) > n_locs:
        return SeedResult(fill_ok=False, beatable=False, total_locations=n_locs)

    # 1. AP-style assumed fill for progression items
    prog_to_place = list(world.progression_items)
    rng.shuffle(prog_to_place)

    placement: list[str | None] = [None] * n_locs
    assumed_owned = Counter(prog_to_place)
    # Include non-progression kingdom moons in assumed_owned? No: AP assumed-fill
    # only assumes remaining progression items, ensuring the seed is strictly
    # beatable using progression items alone.

    loc_order = list(range(n_locs))
    rng.shuffle(loc_order)

    # Track remaining unfilled candidate indices
    unfilled_prog_locs = [i for i in loc_order if not world.locations[i].filler_only]

    while prog_to_place:
        item = prog_to_place.pop()
        assumed_owned[item] -= 1
        if assumed_owned[item] <= 0:
            del assumed_owned[item]

        # Compute reachable locations under remaining assumed items + already placed
        regions, reachable_locs = _sweep_state(world, placement, assumed_owned)

        chosen = -1
        for pos, loc_idx in enumerate(unfilled_prog_locs):
            if loc_idx in reachable_locs:
                chosen = unfilled_prog_locs.pop(pos)
                break
        if chosen < 0:
            return SeedResult(fill_ok=False, beatable=False, total_locations=n_locs)
        placement[chosen] = item

    # Place non-progression items on remaining empty slots
    rng.shuffle(non_prog_items)
    empty_slots = [i for i, p in enumerate(placement) if p is None]
    for slot_idx, item_name in zip(empty_slots, non_prog_items):
        placement[slot_idx] = item_name

    # 2. Sphere-by-sphere playthrough
    owned: Counter[str] = Counter()
    checked: set[int] = set()
    kingdom_unlock: dict[str, int] = {}
    sphere = 0
    prev_sphere_items: list[str] = []

    while True:
        regions = _reachable_regions(world, owned)
        for k in world.active_kingdoms:
            if k in regions and k not in kingdom_unlock:
                kingdom_unlock[k] = sphere

        # Collect all newly reachable locations in this sphere
        new_locs: list[int] = []
        for idx, loc in enumerate(world.locations):
            if idx not in checked and loc.region in regions and loc.rule(owned):
                new_locs.append(idx)

        # Check victory condition
        if world.victory_region in regions and world.victory_rule(owned):
            checks_at_goal = len(checked) + len(new_locs)
            # Compute longest sphere gap between consecutive kingdoms along chain
            unlock_vals = [kingdom_unlock[k] for k in world.active_kingdoms if k in kingdom_unlock]
            longest_gap = 0
            for a, b in zip(unlock_vals, unlock_vals[1:]):
                if b - a > longest_gap:
                    longest_gap = b - a
            # Items collected in the immediately preceding sphere that unlocked goal
            bottlenecks = [it for it in prev_sphere_items if it in world.progression_set]
            return SeedResult(
                fill_ok=True,
                beatable=True,
                spheres_to_goal=sphere,
                checks_to_goal=checks_at_goal,
                total_locations=n_locs,
                kingdom_unlock_sphere=kingdom_unlock,
                longest_kingdom_gap=longest_gap,
                bottleneck_items=bottlenecks,
            )

        if not new_locs:
            return SeedResult(
                fill_ok=True,
                beatable=False,
                total_locations=n_locs,
                kingdom_unlock_sphere=kingdom_unlock,
            )

        sphere_items: list[str] = []
        for idx in new_locs:
            checked.add(idx)
            it = placement[idx]
            if it and it != "Filler":
                owned[it] += 1
                sphere_items.append(it)

        prev_sphere_items = sphere_items
        sphere += 1


# ---------------------------------------------------------------------------
# Aggregation & reporting
# ---------------------------------------------------------------------------

def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = math.floor(k)
    hi = math.ceil(k)
    if lo == hi:
        return float(sorted_vals[lo])
    return float(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo))


def run_monte_carlo(
    raw: RawApworldData,
    options: Mapping[str, Any],
    seeds: int = 100,
    rng_seed: int = 42,
    label: str = "custom",
) -> dict[str, Any]:
    world = build_compiled_world(raw, options)
    rng = random.Random(rng_seed)

    results = [simulate_single_seed(world, rng) for _ in range(seeds)]
    fill_ok = [r for r in results if r.fill_ok]
    beatable = [r for r in fill_ok if r.beatable]

    spheres = sorted(r.spheres_to_goal for r in beatable)
    utils = sorted(
        (100.0 * r.checks_to_goal / r.total_locations) if r.total_locations else 0.0
        for r in beatable
    )
    gaps = sorted(r.longest_kingdom_gap for r in beatable)

    kingdom_stats: dict[str, dict[str, float]] = {}
    for k in world.active_kingdoms:
        vals = sorted(r.kingdom_unlock_sphere[k] for r in beatable if k in r.kingdom_unlock_sphere)
        if vals:
            kingdom_stats[k] = {
                "mean": round(statistics.fmean(vals), 2),
                "p50": round(_percentile(vals, 50), 2),
                "p90": round(_percentile(vals, 90), 2),
            }

    bottleneck_counts: Counter[str] = Counter()
    for r in beatable:
        # Count distinct progression item names in the final unlocking sphere per seed
        for it in set(r.bottleneck_items):
            bottleneck_counts[it] += 1

    top_bottlenecks = [
        {"item": name, "rate_pct": round(100.0 * cnt / len(beatable), 1)}
        for name, cnt in bottleneck_counts.most_common(5)
    ] if beatable else []

    return {
        "label": label,
        "goal": world.options["goal"],
        "capturesanity": bool(world.options["capturesanity"]),
        "seeds": seeds,
        "locations": len(world.locations),
        "progression_items": len(world.progression_items),
        "fill_success_pct": round(100.0 * len(fill_ok) / seeds, 1) if seeds else 0.0,
        "beatable_pct": round(100.0 * len(beatable) / seeds, 1) if seeds else 0.0,
        "spheres_to_goal": {
            "mean": round(statistics.fmean(spheres), 2) if spheres else 0.0,
            "p50": round(_percentile(spheres, 50), 2) if spheres else 0.0,
            "p90": round(_percentile(spheres, 90), 2) if spheres else 0.0,
            "min": spheres[0] if spheres else 0,
            "max": spheres[-1] if spheres else 0,
        },
        "check_utilization_pct": {
            "mean": round(statistics.fmean(utils), 1) if utils else 0.0,
            "p50": round(_percentile(utils, 50), 1) if utils else 0.0,
            "p90": round(_percentile(utils, 90), 1) if utils else 0.0,
        },
        "longest_kingdom_gap": {
            "mean": round(statistics.fmean(gaps), 2) if gaps else 0.0,
            "p90": round(_percentile(gaps, 90), 2) if gaps else 0.0,
        },
        "kingdom_unlock_spheres": kingdom_stats,
        "top_bottlenecks": top_bottlenecks,
    }


def format_summary_table(reports: list[dict[str, Any]], verbose: bool = False) -> str:
    lines: list[str] = []
    header = (
        f"{'Preset':<15} {'Locs':>4} {'Prog':>4} {'Fill%':>6} "
        f"{'Sph(avg/p50/p90)':>18} {'Util%(avg/p90)':>15} {'MaxGap':>7}"
    )
    lines.append(header)
    lines.append("-" * len(header))
    for rep in reports:
        s = rep["spheres_to_goal"]
        u = rep["check_utilization_pct"]
        g = rep["longest_kingdom_gap"]
        sph_str = f"{s['mean']:.1f}/{s['p50']:.1f}/{s['p90']:.1f}"
        util_str = f"{u['mean']:.1f}/{u['p90']:.1f}"
        lines.append(
            f"{rep['label']:<15} {rep['locations']:>4} {rep['progression_items']:>4} "
            f"{rep['fill_success_pct']:>5.1f}% {sph_str:>18} {util_str:>15} {g['mean']:>7.2f}"
        )

    if verbose:
        for rep in reports:
            lines.append("")
            lines.append(f"=== {rep['label']} (goal={rep['goal']}, capturesanity={rep['capturesanity']}) ===")
            k_parts = [
                f"{k.replace(' Kingdom', '')}:{v['mean']:.1f}"
                for k, v in rep["kingdom_unlock_spheres"].items()
            ]
            lines.append("  Kingdom unlock sphere (mean): " + ", ".join(k_parts))
            if rep["top_bottlenecks"]:
                b_parts = [f"{b['item']} ({b['rate_pct']:.1f}%)" for b in rep["top_bottlenecks"]]
                lines.append("  Top final-sphere gates: " + ", ".join(b_parts))
    return "\n".join(lines)


def _parse_option_override(spec: str) -> tuple[str, Any]:
    if "=" not in spec:
        raise argparse.ArgumentTypeError(f"Expected key=value, got {spec!r}")
    key, raw_val = spec.split("=", 1)
    key = key.strip()
    low = raw_val.strip().lower()
    if low in ("true", "yes", "on"):
        return key, True
    if low in ("false", "no", "off"):
        return key, False
    if low in ("none", "null"):
        return key, None
    try:
        return key, int(raw_val.strip())
    except ValueError:
        return key, raw_val.strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Monte Carlo seed pacing simulator for Odyssey Decrypted.")
    parser.add_argument(
        "--preset",
        default="default,capturesanity,festival_caps,lean",
        help=f"Comma-separated preset names or 'all'. Available: {', '.join(PRESETS)}",
    )
    parser.add_argument("--seeds", type=int, default=100, help="Seeds to simulate per option set (default: 100)")
    parser.add_argument("--rng-seed", type=int, default=42, help="Base PRNG seed for reproducibility")
    parser.add_argument(
        "--option",
        action="append",
        default=[],
        help="Override option as key=value (repeatable, applied on top of selected presets)",
    )
    parser.add_argument("--verbose", "-v", action="store_true", help="Print per-kingdom unlock spheres and top bottlenecks")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON instead of a table")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR, help="Path to apworld data/ directory")
    args = parser.parse_args(argv)

    if args.preset.strip().lower() == "all":
        preset_names = list(PRESETS.keys())
    else:
        preset_names = [p.strip() for p in args.preset.split(",") if p.strip()]
        for p in preset_names:
            if p not in PRESETS:
                parser.error(f"Unknown preset {p!r}; available: {', '.join(PRESETS)}")

    overrides = dict(_parse_option_override(spec) for spec in args.option)
    raw = load_apworld_data(args.data_dir)

    reports = []
    for idx, pname in enumerate(preset_names):
        opts = dict(PRESETS[pname])
        opts.update(overrides)
        reports.append(run_monte_carlo(
            raw,
            opts,
            seeds=args.seeds,
            rng_seed=args.rng_seed + idx * 10_000,
            label=pname,
        ))

    if args.as_json:
        print(json.dumps(reports, indent=2))
    else:
        print(format_summary_table(reports, verbose=args.verbose))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
