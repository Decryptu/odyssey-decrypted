"""Generate site/yaml-schema.json directly from apworld/smo_archipelago/hooks/Options.py."""
import argparse
import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OPTIONS_PY = ROOT / "apworld" / "smo_archipelago" / "hooks" / "Options.py"
AP_JSON = ROOT / "apworld" / "smo_archipelago" / "archipelago.json"
OUT_PATH = ROOT / "site" / "yaml-schema.json"

GROUP_META = [
    ("core", "Core & Gameplay Modes", "Victory goal, kingdom order, capturesanity, shop checks, Talkatoo mode, kingdom sweep, and difficulty."),
    ("goal_moons", "Goal Moon Totals", "Moons needed for the Dark Side, Darker Side and Moon Hunt goals. Other goals ignore these."),
    ("links", "Traps & Links", "Traps in place of filler, and sharing deaths, coins or energy with other players."),
    ("peace", "Kingdom Peace Moons", "Toggle post-story / peace-state moons for each kingdom."),
    ("clusters", "Moon Clusters", "Toggle optional high-effort moon clusters (minigames, hint art, long courses, etc.)."),
    ("counts", "Per-Kingdom Moon Caps", "Cap how many Power/Multi-Moons for each kingdom enter the item pool (excess becomes filler)."),
]

PRESETS = [
    {
        "id": "standard",
        "name": "Standard Odyssey",
        "summary": "Full game to Mushroom Kingdom with all default moon pools enabled.",
        "values": {},
    },
    {
        "id": "festival",
        "name": "Quick Festival",
        "summary": "Shorter run ending at the New Donk City Festival with kingdom sweep on exit.",
        "values": {
            "goal": "festival",
            "sweep_kingdom_on_exit": True,
        },
    },
    {
        "id": "capturesanity",
        "name": "Capturesanity",
        "summary": "Full game with all captures shuffled into the multiworld pool.",
        "values": {
            "capturesanity": True,
        },
    },
    {
        "id": "moon_hunt",
        "name": "Moon Hunt",
        "summary": "Win by receiving 150 moons, with the kingdom forks open in any order.",
        "values": {
            "goal": "moon_hunt",
            "kingdom_order": "open_forks",
        },
    },
    {
        "id": "explorer",
        "name": "Kingdom Passes",
        "summary": "Find a pass before each new kingdom, with Crazy Cap checks and a few traps.",
        "values": {
            "kingdom_order": "kingdom_passes",
            "shop_checks": True,
            "filler_traps": 25,
        },
    },
    {
        "id": "casual",
        "name": "Casual (Skip Tedious)",
        "summary": "Skips minigames, hint art, tourist chain, long courses, precision captures, and Deep Woods.",
        "values": {
            "include_deep_woods_moons": False,
            "include_minigame_moons": False,
            "include_hint_art_moons": False,
            "include_tourist_moons": False,
            "include_long_course_moons": False,
            "include_precision_capture_moons": False,
        },
    },
    {
        "id": "talkatoo",
        "name": "Talkatoo%",
        "summary": "Talkatoo names 3 reachable AP moons at a time; use a dedicated fresh save.",
        "values": {
            "talkatoo_mode": True,
        },
    },
    {
        "id": "hardcore",
        "name": "Hardcore",
        "summary": "Difficult movement logic, Capturesanity, and Death Link enabled.",
        "values": {
            "difficult_mode": True,
            "capturesanity": True,
            "death_link": True,
        },
    },
    {
        "id": "kaizo",
        "name": "Kaizo",
        "summary": "One hit, instant retries, cursed challenge rooms, and Shadow Traps in the filler.",
        "values": {
            "kaizo_mode": "kaizo",
            "shop_checks": True,
            "filler_traps": 25,
        },
    },
]


def classify_group(key: str) -> str:
    if key.endswith("_peace_moons"):
        return "peace"
    if key.startswith("include_"):
        return "clusters"
    if key in ("dark_side_moons", "darker_side_moons", "moon_hunt_moons"):
        return "goal_moons"
    if key in ("filler_traps", "ring_link", "energy_link", "kaizo_deaths_per_death_link"):
        return "links"
    if key.endswith("_moon_count"):
        return "counts"
    return "core"


def parse_options() -> list[dict]:
    tree = ast.parse(OPTIONS_PY.read_text(encoding="utf-8"))
    classes: dict[str, ast.ClassDef] = {}
    order: list[tuple[str, str]] = []

    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            classes[node.name] = node
        elif isinstance(node, ast.FunctionDef) and node.name == "before_options_defined":
            for stmt in node.body:
                if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
                    target = stmt.targets[0]
                    if (
                        isinstance(target, ast.Subscript)
                        and isinstance(target.value, ast.Name)
                        and target.value.id == "options"
                        and isinstance(target.slice, ast.Constant)
                        and isinstance(target.slice.value, str)
                        and isinstance(stmt.value, ast.Name)
                    ):
                        order.append((target.slice.value, stmt.value.id))

    result = []
    for key, cls_name in order:
        cls = classes[cls_name]
        base = cls.bases[0].id if cls.bases and isinstance(cls.bases[0], ast.Name) else ""
        doc = ast.get_docstring(cls) or ""
        attrs: dict[str, object] = {}
        choices: list[tuple[str, int]] = []

        for stmt in cls.body:
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                name = stmt.targets[0].id
                val = ast.literal_eval(stmt.value)
                if name.startswith("option_"):
                    choices.append((name[len("option_"):], int(val)))
                else:
                    attrs[name] = val

        display = str(attrs.get("display_name") or key.replace("_", " ").title())
        entry: dict[str, object] = {
            "key": key,
            "display_name": display,
            "group": classify_group(key),
            "description": " ".join(line.strip() for line in doc.splitlines() if line.strip()),
        }

        if base == "Toggle":
            entry["type"] = "toggle"
            entry["default"] = bool(attrs.get("default", False))
        elif base == "DefaultOnToggle":
            entry["type"] = "toggle"
            entry["default"] = bool(attrs.get("default", True))
        elif base == "Choice":
            entry["type"] = "choice"
            default_num = int(attrs.get("default", 0))
            entry["choices"] = [c[0] for c in choices]
            default_label = next((c[0] for c in choices if c[1] == default_num), choices[0][0])
            entry["default"] = default_label
        elif base == "Range":
            entry["type"] = "range"
            entry["min"] = int(attrs.get("range_start", 0))
            entry["max"] = int(attrs.get("range_end", 100))
            entry["default"] = int(attrs.get("default", entry["min"]))
        else:
            raise ValueError(f"Unsupported option base {base!r} for {cls_name}")

        result.append(entry)

    # DeathLink is conditionally added in Options.py (standard PerGameCommonOptions toggle).
    result.append({
        "key": "death_link",
        "display_name": "Death Link",
        "group": "links",
        "type": "toggle",
        "default": False,
        "description": "When you die, everyone else with Death Link enabled dies too (and vice versa).",
    })
    return result


def build_schema() -> dict:
    ap_meta = json.loads(AP_JSON.read_text(encoding="utf-8"))
    return {
        "game": ap_meta["game"],
        "world_version": ap_meta["world_version"],
        "target_smo_version": "1.4.0 / 1.4.1",
        "groups": [{"id": gid, "title": title, "description": desc} for gid, title, desc in GROUP_META],
        "presets": PRESETS,
        "options": parse_options(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if site/yaml-schema.json is out of date.")
    args = parser.parse_args()

    rendered = json.dumps(build_schema(), indent=2) + "\n"
    if args.check:
        if not OUT_PATH.exists() or OUT_PATH.read_text(encoding="utf-8") != rendered:
            print("site/yaml-schema.json is out of date. Run: python tools/build_yaml_schema.py", file=sys.stderr)
            return 1
        print("site/yaml-schema.json is up to date.")
        return 0

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(rendered, encoding="utf-8")
    print(f"Wrote {OUT_PATH.relative_to(ROOT)} ({len(rendered)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
