"""Check that site/data/map.json matches the apworld's locations.

Every location must appear exactly once: as a pin in its own kingdom, or in
the "unplaced" list. Run after changing locations.json or regenerating the map
with tools/extract_map_geometry.py.
"""

from __future__ import annotations

import base64
import json
import sys
import zlib
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def main() -> int:
    names = [l["name"] for l in json.loads((REPO / "apworld/smo_archipelago/data/locations.json").read_text(encoding="utf-8"))]
    data = json.loads((REPO / "site/data/map.json").read_text(encoding="utf-8"))
    errors = []
    seen = Counter(data["unplaced"])
    for k in data["kingdoms"]:
        if len(zlib.decompress(base64.b64decode(k["grid"]))) != k["w"] * k["h"]:
            errors.append(f"{k['name']}: height grid size does not match {k['w']}x{k['h']}")
        for m in k["moons"]:
            seen[m["name"]] += 1
            if not m["name"].startswith(k["key"] + ": "):
                errors.append(f"{m['name']} is pinned in {k['name']}")
    for name in sorted(set(names) - set(seen)):
        errors.append(f"missing from the map data: {name}")
    for name in sorted(set(seen) - set(names)):
        errors.append(f"not an apworld location: {name}")
    for name, n in seen.items():
        if n > 1:
            errors.append(f"listed {n} times: {name}")
    placed = sum(len(k["moons"]) for k in data["kingdoms"])
    if errors:
        print("\n".join(errors), file=sys.stderr)
        print("Regenerate with tools/extract_map_geometry.py (see DEVELOPMENT.md).", file=sys.stderr)
        return 1
    print(f"map data OK: {placed} pinned, {len(data['unplaced'])} without a map spot")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
