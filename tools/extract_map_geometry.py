"""Build the player hub's kingdom maps from a local SMO 1.4.0 / 1.4.1 RomFS.

Reads terrain collision (KCL) of each kingdom's home stage and the moon
positions from SystemData/ShineInfo.szs, and writes site/data/map.json:
a coarse top-down height grid per kingdom (numbers only, no models, textures
or game text) and the map position of every Archipelago moon location.
Moons inside sub-areas are pinned at the door, pipe or warp that leads to them.

Run with the extraction venv (oead + numpy), after extract_shine_map.py has
written shine_map.json:

    scripts/.extract-venv/Scripts/python tools/extract_map_geometry.py --romfs C:/t/smo

--romfs must hold StageData/ and ObjectData/ (nstool -x /1/StageData and
/1/ObjectData from the patched 1.4.0 RomFS). SystemData defaults to .romfs-cache.
"""

from __future__ import annotations

import argparse
import base64
import json
import math
import struct
import zlib
from pathlib import Path

import numpy as np
import oead

REPO = Path(__file__).resolve().parent.parent
LOCATIONS = REPO / "apworld/smo_archipelago/data/locations.json"
SHINE_MAP = REPO / "apworld/smo_archipelago/client/data/shine_map.json"
OUT = REPO / "site/data/map.json"
GRID = 224  # cells along the longer side

# Kingdom label (AP location prefix) -> home stage, in story order.
KINGDOMS = [
    ("Cap", "Cap Kingdom", "CapWorldHomeStage"),
    ("Cascade", "Cascade Kingdom", "WaterfallWorldHomeStage"),
    ("Sand", "Sand Kingdom", "SandWorldHomeStage"),
    ("Lake", "Lake Kingdom", "LakeWorldHomeStage"),
    ("Wooded", "Wooded Kingdom", "ForestWorldHomeStage"),
    ("Cloud", "Cloud Kingdom", "CloudWorldHomeStage"),
    ("Lost", "Lost Kingdom", "ClashWorldHomeStage"),
    ("Metro", "Metro Kingdom", "CityWorldHomeStage"),
    ("Snow", "Snow Kingdom", "SnowWorldHomeStage"),
    ("Seaside", "Seaside Kingdom", "SeaWorldHomeStage"),
    ("Luncheon", "Luncheon Kingdom", "LavaWorldHomeStage"),
    ("Ruined", "Ruined Kingdom", "BossRaidWorldHomeStage"),
    ("Bowser's", "Bowser's Kingdom", "SkyWorldHomeStage"),
    ("Moon", "Moon Kingdom", "MoonWorldHomeStage"),
    ("Mushroom", "Mushroom Kingdom", "PeachWorldHomeStage"),
]

# Terrain parts that are scenery far outside the playable area.
SKIP_PARTS = ("MiddleView", "DistantView", "FarView", "Rsv")


def sarc(path: Path) -> oead.Sarc:
    return oead.Sarc(oead.yaz0.decompress(path.read_bytes()))


def plain(v):
    if isinstance(v, oead.byml.Hash):
        return {k: plain(x) for k, x in v.items()}
    if isinstance(v, oead.byml.Array):
        return [plain(x) for x in v]
    return getattr(v, "v", v)


def stage_objects(stagedata: Path, stage: str) -> list[dict]:
    """Every placement of every scenario of a stage (all lists merged)."""
    path = stagedata / f"{stage}Map.szs"
    if not path.exists():
        return []
    archive = sarc(path)
    data = plain(oead.byml.from_binary(bytes(archive.get_file(f"{stage}Map.byml").data)))
    out = []
    for scenario in data:
        for lst in scenario.values():
            out.extend(lst)
    return out


def kcl_triangles(data: bytes) -> np.ndarray:
    version, _, model_offsets, model_count = struct.unpack_from("<4I", data, 0)
    if version != 0x202:
        return np.zeros((0, 3, 3), "f4")
    prism = np.dtype([("len", "<f4"), ("p", "<u2"), ("d", "<u2"), ("a", "<u2"),
                      ("b", "<u2"), ("c", "<u2"), ("attr", "<u2"), ("g", "<u4")])
    out = []
    for i in range(model_count):
        base = struct.unpack_from("<I", data, model_offsets + 4 * i)[0]
        po, no, to, oo = struct.unpack_from("<4I", data, base)
        pos = np.frombuffer(data, "<f4", (no - po) // 12 * 3, base + po).reshape(-1, 3)
        nrm = np.frombuffer(data, "<f4", (to - no) // 12 * 3, base + no).reshape(-1, 3)
        t = np.frombuffer(data, prism, (oo - to) // 0x14, base + to)
        if not len(t):
            continue
        p, d, na, nb, nc = pos[t["p"]], nrm[t["d"]], nrm[t["a"]], nrm[t["b"]], nrm[t["c"]]
        ca, cb = np.cross(na, d), np.cross(nb, d)
        length = t["len"][:, None]
        with np.errstate(all="ignore"):
            v2 = p + cb * (length / np.sum(cb * nc, 1, keepdims=True))
            v3 = p + ca * (length / np.sum(ca * nc, 1, keepdims=True))
        tri = np.stack([p, v2, v3], 1)
        ok = np.isfinite(tri).all((1, 2))
        out.append(tri[ok])
    return np.concatenate(out) if out else np.zeros((0, 3, 3), "f4")


def rotation(deg: dict) -> np.ndarray:
    x, y, z = (math.radians(float(deg.get(k, 0))) for k in ("X", "Y", "Z"))
    rx = np.array([[1, 0, 0], [0, math.cos(x), -math.sin(x)], [0, math.sin(x), math.cos(x)]])
    ry = np.array([[math.cos(y), 0, math.sin(y)], [0, 1, 0], [-math.sin(y), 0, math.cos(y)]])
    rz = np.array([[math.cos(z), -math.sin(z), 0], [math.sin(z), math.cos(z), 0], [0, 0, 1]])
    return rz @ ry @ rx


def vec(v: dict) -> np.ndarray:
    return np.array([float(v.get(k, 0)) for k in ("X", "Y", "Z")])


def terrain(objectdata: Path, objects: list[dict], cache: dict,
            parent: tuple[np.ndarray, np.ndarray] | None = None) -> np.ndarray:
    parts, seen = [], set()
    for obj in objects:
        kind = str(obj.get("UnitConfig", {}).get("ParameterConfigName", ""))
        if "MapParts" not in kind:
            continue
        model = obj.get("ModelName") or obj.get("UnitConfigName")
        if not model or any(s in model for s in SKIP_PARTS):
            continue
        key = (model, json.dumps(obj.get("Translate")), json.dumps(obj.get("Rotate")))
        if key in seen:
            continue
        seen.add(key)
        if model not in cache:
            path = objectdata / f"{model}.szs"
            tris = []
            if path.exists():
                for f in sarc(path).get_files():
                    if f.name == f"{model}.kcl":
                        tris.append(kcl_triangles(bytes(f.data)))
            cache[model] = np.concatenate(tris) if tris else np.zeros((0, 3, 3), "f4")
        tri = cache[model]
        if not len(tri):
            continue
        m = rotation(obj.get("Rotate", {})) * vec(obj.get("Scale", {"X": 1, "Y": 1, "Z": 1}))
        world = tri @ m.T + vec(obj.get("Translate", {}))
        if parent is not None:
            world = world @ parent[0].T + parent[1]
        parts.append(world)
    return np.concatenate(parts) if parts else np.zeros((0, 3, 3))


def floors(tri: np.ndarray) -> np.ndarray:
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    norm = np.linalg.norm(n, axis=1)
    keep = (norm > 0) & (np.abs(n[:, 1]) > 0.35 * norm)
    return tri[keep]


def height_grid(tri: np.ndarray, focus: np.ndarray) -> tuple[list[float], int, int, np.ndarray, float, float]:
    pts = tri.reshape(-1, 3)
    if not len(pts):
        pts = np.column_stack([focus[:, 0], np.zeros(len(focus)), focus[:, 1]]) if len(focus) else np.zeros((1, 3))
    # Frame the playable area: terrain near the moons and the bulk of the floor.
    lo = np.percentile(pts[:, [0, 2]], 1, axis=0)
    hi = np.percentile(pts[:, [0, 2]], 99, axis=0)
    if len(focus):
        lo = np.minimum(lo, focus.min(0))
        hi = np.maximum(hi, focus.max(0))
    pad = (hi - lo) * 0.04
    lo, hi = lo - pad, hi + pad
    span = hi - lo
    cell = max(span) / GRID
    w, h = int(math.ceil(span[0] / cell)), int(math.ceil(span[1] / cell))
    grid = np.full((h, w), -np.inf)
    # Sample each triangle densely enough to hit every cell it covers.
    edge = np.max(np.linalg.norm(tri - np.roll(tri, 1, axis=1), axis=2), axis=1)
    steps = np.clip(np.ceil(edge / cell * 1.5), 1, 64).astype(int)
    for n in np.unique(steps):
        sel = tri[steps == n]
        i, j = np.meshgrid(np.arange(n + 1), np.arange(n + 1))
        mask = i + j <= n
        a, b = i[mask] / n, j[mask] / n
        bary = np.stack([1 - a - b, a, b], 1)
        for chunk in range(0, len(sel), 4000):
            s = np.einsum("kv,tvc->tkc", bary, sel[chunk:chunk + 4000]).reshape(-1, 3)
            cx = ((s[:, 0] - lo[0]) / cell).astype(int)
            cz = ((s[:, 2] - lo[1]) / cell).astype(int)
            ok = (cx >= 0) & (cx < w) & (cz >= 0) & (cz < h)
            np.maximum.at(grid, (cz[ok], cx[ok]), s[ok, 1])
    filled = np.isfinite(grid)
    ys = grid[filled]
    y0, y1 = (float(np.percentile(ys, 1)), float(np.percentile(ys, 99))) if len(ys) else (0.0, 1.0)
    q = np.zeros((h, w), np.uint8)
    q[filled] = np.clip(1 + (grid[filled] - y0) / max(y1 - y0, 1) * 254, 1, 255).astype(np.uint8)
    return [float(lo[0]), float(lo[1]), float(cell)], w, h, q, y0, y1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--romfs", type=Path, required=True, help="dir with StageData/ and ObjectData/")
    ap.add_argument("--system-data", type=Path, default=REPO / ".romfs-cache/SystemData")
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()
    stagedata, objectdata = args.romfs / "StageData", args.romfs / "ObjectData"

    names = {l["name"] for l in json.loads(LOCATIONS.read_text(encoding="utf-8"))}
    by_obj = {}
    for s in json.loads(SHINE_MAP.read_text(encoding="utf-8")):
        loc = f"{s['kingdom']}: {s['shine_id']}"
        if loc in names:
            by_obj[(s["stage_name"], s["object_id"])] = loc

    info = sarc(args.system_data / "ShineInfo.szs")
    shines = []
    pin = {}
    for f in info.get_files():
        data = plain(oead.byml.from_binary(bytes(f.data)))
        if isinstance(data, dict):
            shines.extend(data.get("ShineList", []))
        elif f.name == "ShinePosList.byml":
            # The game's own map pin for each moon, per scenario, in home-stage space.
            for entry in data:
                spots = [tuple(vec(v)) for k, v in entry.items() if k != "UniqueId"]
                if spots:
                    pin[entry["UniqueId"]] = max(set(spots), key=spots.count)

    cache: dict = {}
    kingdoms, placed = [], set()
    for prefix, label, home in KINGDOMS:
        objects = stage_objects(stagedata, home)
        moons = []
        for s in shines:
            loc = by_obj.get((s["StageName"], s["ObjId"]))
            if not loc or not loc.startswith(prefix + ": ") or loc in placed:
                continue
            inside = s["StageName"] != home
            pos = pin.get(s["UniqueId"]) or tuple(vec(s["Trans"]))
            moons.append({"name": loc, "x": round(pos[0]), "z": round(pos[2]),
                          **({"inside": True} if inside else {})})
            placed.add(loc)
        pieces = [terrain(objectdata, objects, cache)]
        # Zones (Lake's town, Bowser's castle...) are stages placed inside the kingdom.
        for obj in objects:
            zone = str(obj.get("UnitConfigName", ""))
            if zone.endswith("Zone") and (stagedata / f"{zone}Map.szs").exists():
                place = (rotation(obj.get("Rotate", {})), vec(obj.get("Translate", {})))
                pieces.append(terrain(objectdata, stage_objects(stagedata, zone), cache, place))
        tri = floors(np.concatenate([p for p in pieces if len(p)]) if any(len(p) for p in pieces) else np.zeros((0, 3, 3)))
        focus = np.array([[m["x"], m["z"]] for m in moons], float).reshape(-1, 2)
        origin, w, h, q, y0, y1 = height_grid(tri, focus)
        kingdoms.append({
            "key": prefix, "name": label, "origin": origin, "w": w, "h": h,
            "heights": [round(y0), round(y1)],
            "grid": base64.b64encode(zlib.compress(q.tobytes(), 9)).decode(),
            "moons": sorted(moons, key=lambda m: m["name"]),
        })
        print(f"{label:18} {len(tri):7} floors  {w}x{h}  {len(moons)} moons")

    unplaced = sorted(n for n in names if n not in placed)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"kingdoms": kingdoms, "unplaced": unplaced},
                                   separators=(",", ":")), encoding="utf-8")
    print(f"unplaced locations: {len(unplaced)}  -> {args.out} ({args.out.stat().st_size // 1024} KiB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
