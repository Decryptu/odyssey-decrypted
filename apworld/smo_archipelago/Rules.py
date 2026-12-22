from typing import TYPE_CHECKING, Callable
from worlds.generic.Rules import set_rule
from .Regions import regionMap
from .hooks import Rules
from BaseClasses import MultiWorld, CollectionState
from .Helpers import clamp, is_option_enabled
from worlds.AutoWorld import World

import re
import math

if TYPE_CHECKING:
    from . import SMOWorld

_FUNCTION_CALL = re.compile(r'\{(\w+)\(([^)]*)\)\}')
_ITEM_ATOM = re.compile(r'\|[^|]+\|')

Rule = Callable[[CollectionState], bool]


class _StateNeeded(Exception):
    """A rule function looked at the state while its rule was being compiled."""


class _NoState:
    """Stands in for the state at compile time, to spot functions that need it."""

    def __getattr__(self, name: str):
        raise _StateNeeded(name)


def _always(state: CollectionState) -> bool:
    return True


def _never(state: CollectionState) -> bool:
    return False


def _both(a: Rule, b: Rule) -> Rule:
    if a is _never or b is _never:
        return _never
    if a is _always:
        return b
    if b is _always:
        return a
    return lambda state: a(state) and b(state)


def _either(a: Rule, b: Rule) -> Rule:
    if a is _always or b is _always:
        return _always
    if a is _never:
        return b
    if b is _never:
        return a
    return lambda state: a(state) or b(state)


def _negate(a: Rule) -> Rule:
    if a is _always:
        return _never
    if a is _never:
        return _always
    return lambda state: not a(state)


def _required_count(text: str, in_pool: int) -> int:
    """An item count: a number, `all`, `half` or `N%` of what the pool holds."""
    if text.lower() == 'all':
        return in_pool
    if text.lower() == 'half':
        return int(in_pool / 2)
    if text.endswith('%') and len(text) > 1:
        return math.ceil(in_pool * clamp(float(text[:-1]) / 100, 0, 1))
    return int(text)


def _compile_item(world: "SMOWorld", player: int, atom: str, area) -> Rule:
    """Compile one `|Item:count|` or `|@Category:count|`."""
    name, *rest = atom.lstrip('|@$').rstrip('|').split(":")
    if rest:
        name = name.strip()
    count_text = rest[0].strip() if rest else "1"
    pool = world.get_item_counts()

    if '|@' in atom:
        names = [item["name"] for item in world.item_name_to_item.values() if name in item.get("category", [])]
        if not names:
            return _never
        in_pool = sum(pool.get(n, 0) for n in names)
    else:
        names = [name]
        in_pool = pool.get(name, 0)

    try:
        count = _required_count(count_text, in_pool)
    except ValueError as e:
        raise ValueError(f"Invalid item count `{name}` in {area}.") from e

    if count <= 0:
        return _always
    if len(names) == 1:
        return lambda state: state.has(name, player, count)
    return lambda state: sum(state.count(n, player) for n in names) >= count


def _compile_expression(world: "SMOWorld", player: int, text: str, area) -> Rule:
    """Compile a `requires` string whose functions are already resolved.

    AND and OR have the same precedence and group from the left, so
    `A OR B AND C` means `(A OR B) AND C`.
    """
    atoms = _ITEM_ATOM.findall(text)
    # Hide the items first: their names may contain operator words.
    text = _ITEM_ATOM.sub("\0", text)
    text = re.sub(r'\bAND\b', '&', text, flags=re.IGNORECASE)
    text = re.sub(r'\bOR\b', '|', text, flags=re.IGNORECASE)

    next_atom = iter(atoms)
    operands: list[Rule] = []
    operators: list[str] = []

    def apply_operator():
        op = operators.pop()
        if op == "!":
            operands.append(_negate(operands.pop()))
            return
        right, left = operands.pop(), operands.pop()
        operands.append(_both(left, right) if op == "&" else _either(left, right))

    try:
        for c in text:
            if c == "\0":
                operands.append(_compile_item(world, player, next(next_atom), area))
            elif c in "01":
                operands.append(_always if c == "1" else _never)
            elif c in "(!":
                operators.append(c)
            elif c in "&|":
                while operators and operators[-1] != "(":
                    apply_operator()
                operators.append(c)
            elif c == ")":
                while operators[-1] != "(":
                    apply_operator()
                operators.pop()
        while operators:
            apply_operator()
    except IndexError as e:
        raise KeyError(f"Invalid logic format for location/region {area}.") from e
    if len(operands) != 1:
        raise KeyError(f"Invalid logic format for location/region {area}.")
    return operands[0]


def set_rules(world: "SMOWorld", multiworld: MultiWorld, player: int):
    compiled: dict[str, Rule] = {}

    def call_function(state: CollectionState, name: str, args: str, area: dict) -> str:
        func = globals().get(name) or getattr(Rules, name, None)
        if not callable(func):
            raise ValueError(f"Invalid function `{name}` in {area}.")
        result = func(world, multiworld, state, player, *(args.split(",") if args else []))
        if isinstance(result, bool):
            return "1" if result else "0"
        return str(result)

    def compile_expression(text: str, area: dict) -> Rule:
        if text not in compiled:
            compiled[text] = _compile_expression(world, player, text, area) if text else _always
        return compiled[text]

    def compile_requires(requires: str, area: dict) -> Rule:
        """Most functions only read options and the item pool, so they are
        resolved here once. The few that read the state run on every check."""
        needs_state = []
        text = requires
        for name, args in _FUNCTION_CALL.findall(requires):
            call = "{" + name + "(" + args + ")}"
            try:
                text = text.replace(call, call_function(_NoState(), name, args, area))
            except _StateNeeded:
                needs_state.append((call, name, args))
        if not needs_state:
            return compile_expression(text, area)

        def check(state: CollectionState) -> bool:
            resolved = text
            for call, name, args in needs_state:
                resolved = resolved.replace(call, call_function(state, name, args, area))
            return compile_expression(resolved, area)(state)
        return check

    # this is only called when the area (think, location or region) has a "requires" field that is a string
    def checkRequireStringForArea(state: CollectionState, area: dict):
        # Compiled on first use: the item pool isn't final when set_rules runs.
        requires = area["requires"]
        rule = compiled.get(requires)
        if rule is None:
            rule = compiled[requires] = compile_requires(requires, area)
        return rule(state)

    # this is only called when the area (think, location or region) has a "requires" field that is a dict
    def checkRequireDictForArea(state: CollectionState, area: dict):
        canAccess = True

        for item in area["requires"]:
            # if the require entry is an object with "or" or a list of items, treat it as a standalone require of its own
            if (isinstance(item, dict) and "or" in item and isinstance(item["or"], list)) or (isinstance(item, list)):
                canAccessOr = True
                or_items = item

                if isinstance(item, dict):
                    or_items = item["or"]

                for or_item in or_items:
                    or_item_parts = or_item.split(":")
                    or_item_name = or_item
                    or_item_count = 1

                    if len(or_item_parts) > 1:
                        or_item_name = or_item_parts[0]
                        or_item_count = int(or_item_parts[1])

                    if not state.has(or_item_name, player, or_item_count):
                        canAccessOr = False

                if canAccessOr:
                    canAccess = True
                    break
            else:
                item_parts = item.split(":")
                item_name = item
                item_count = 1

                if len(item_parts) > 1:
                    item_name = item_parts[0]
                    item_count = int(item_parts[1])

                if not state.has(item_name, player, item_count):
                    canAccess = False

        return canAccess

    # handle any type of checking needed, then ferry the check off to a dedicated method for that check
    def fullLocationOrRegionCheck(state: CollectionState, area: dict):
        # if it's not a usable object of some sort, default to true
        if not area:
            return True

        # don't require the "requires" key for locations and regions if they don't need to use it
        if "requires" not in area.keys():
            return True

        if isinstance(area["requires"], str):
            return checkRequireStringForArea(state, area)
        else:  # item access is in dict form
            return checkRequireDictForArea(state, area)

    used_location_names = []
    # Region access rules
    for region in regionMap.keys():
        used_location_names.extend([l.name for l in multiworld.get_region(region, player).locations])
        if region != "Menu":
            for exitRegion in multiworld.get_region(region, player).exits:
                def fullRegionCheck(state: CollectionState, region=regionMap[region]):
                    return fullLocationOrRegionCheck(state, region)

                set_rule(multiworld.get_entrance(exitRegion.name, player), fullRegionCheck)

    # Location access rules
    for location in world.location_table:
        if location["name"] not in used_location_names:
            continue

        locFromWorld = multiworld.get_location(location["name"], player)

        locationRegion = regionMap[location["region"]] if "region" in location else None

        if "requires" in location: # Location has requires, check them alongside the region requires
            def checkBothLocationAndRegion(state: CollectionState, location=location, region=locationRegion):
                locationCheck = fullLocationOrRegionCheck(state, location)
                regionCheck = True # default to true unless there's a region with requires

                if region:
                    regionCheck = fullLocationOrRegionCheck(state, region)

                return locationCheck and regionCheck

            set_rule(locFromWorld, checkBothLocationAndRegion)
        elif "region" in location: # Only region access required, check the location's region's requires
            def fullRegionCheck(state, region=locationRegion):
                return fullLocationOrRegionCheck(state, region)

            set_rule(locFromWorld, fullRegionCheck)
        else: # No location region and no location requires? It's accessible.
            def allRegionsAccessible(state):
                return True

            set_rule(locFromWorld, allRegionsAccessible)

    # Victory requirement
    multiworld.completion_condition[player] = lambda state: state.has("__Victory__", player)

def YamlEnabled(world: "SMOWorld", multiworld: MultiWorld, state: CollectionState, player: int, param: str) -> bool:
    """Is a yaml option enabled?"""
    return is_option_enabled(multiworld, player, param)

def YamlDisabled(world: "SMOWorld", multiworld: MultiWorld, state: CollectionState, player: int, param: str) -> bool:
    """Is a yaml option disabled?"""
    return not is_option_enabled(multiworld, player, param)
