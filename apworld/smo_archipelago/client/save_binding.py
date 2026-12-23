"""Seed-to-save binding persistence and save fingerprinting.

Tracks which (seed, slot) each Switch device + save slot was last bound to,
persisted under ``%APPDATA%/SMOArchipelago/save_bindings.json`` (or
``~/.local/share/SMOArchipelago/save_bindings.json`` on non-Windows).

Used by ``SwitchServer``'s stale-save guard to detect when a non-fresh save
from a different multiworld seed or slot is loaded, even if its collected
moons happen to overlap with the current slot's checked locations.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .setup_state import _user_data_dir

log = logging.getLogger(__name__)

SAVE_BINDINGS_FILENAME = "save_bindings.json"


def default_save_bindings_path() -> Path:
    """Default on-disk path for persisted seed-to-save bindings."""
    return _user_data_dir().parent / SAVE_BINDINGS_FILENAME


def compute_save_fingerprint(
    entries: list[dict[str, Any]],
    goal_reached: bool = False,
) -> tuple[str, int]:
    """Compute a stable fingerprint and moon count for a Switch state snapshot.

    Snapshot-derived captures are excluded because the Switch's hack
    dictionary is not a reliable manual-capture signal (and is dropped
    before check dispatch). Only moon entries and ``goal_reached`` define
    the save's progression identity.

    Returns ``(fingerprint_hex_16, moon_count)``.
    """
    moons: list[str] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if entry.get("kind") == "capture":
            continue
        stage = str(entry.get("stage_name") or "")
        obj = str(entry.get("object_id") or "")
        uid = entry.get("shine_uid")
        if stage or obj or uid is not None:
            uid_s = "" if uid is None else str(uid)
            moons.append(f"{stage}|{obj}|{uid_s}")
        else:
            kingdom = str(entry.get("kingdom") or "")
            shine_id = str(entry.get("shine_id") or "")
            if kingdom or shine_id:
                moons.append(f"{kingdom}:{shine_id}")
    unique_moons = sorted(set(moons))
    h = hashlib.sha256()
    h.update(f"goal={1 if goal_reached else 0}\n".encode("utf-8"))
    for m in unique_moons:
        h.update(m.encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()[:16], len(unique_moons)


def is_fresh_save(moon_count: int, goal_reached: bool) -> bool:
    """True when a save has zero moons and has not reached the goal."""
    return moon_count == 0 and not goal_reached


def _normalize_save_slot(save_slot: int | None) -> int:
    if save_slot is None:
        return -1
    try:
        v = int(save_slot)
    except (TypeError, ValueError):
        return -1
    return v if v >= 0 else -1


def _binding_key(device_id: str, save_slot: int | None) -> str:
    dev = (device_id or "").strip() or "default"
    slot = _normalize_save_slot(save_slot)
    slot_part = str(slot) if slot >= 0 else "default"
    return f"{dev}::{slot_part}"


@dataclass
class SaveBinding:
    """Persisted association between a Switch save and an AP (seed, slot)."""

    device_id: str
    save_slot: int
    seed: str
    slot: str
    fingerprint: str
    moon_count: int
    updated_at: float


@dataclass
class BindingCheckResult:
    """Outcome of comparing a Switch snapshot against persisted bindings.

    ``status`` is one of:
      * ``"fresh"``    — empty save (0 moons, no goal); safe to auto-bind.
      * ``"matched"``  — no conflicting binding (either unbound or same
                         seed/slot).
      * ``"mismatch"`` — non-fresh save whose persisted binding belongs to
                         a different seed or slot.
    """

    status: str
    fingerprint: str
    moon_count: int
    existing: SaveBinding | None = None


class SaveBindingStore:
    """Thread-safe, JSON-backed store of ``(device_id, save_slot) -> SaveBinding``."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = Path(path) if path is not None else default_save_bindings_path()
        self._lock = threading.RLock()
        self._bindings: dict[str, SaveBinding] = {}
        # (seed, slot) pairs whose goal has been reported to AP.
        self._goals: set[tuple[str, str]] = set()
        self.load()

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> None:
        with self._lock:
            self._bindings = {}
            self._goals = set()
            if not self._path.exists():
                return
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
            except Exception:
                log.warning("save_bindings: failed to read %s; starting fresh", self._path)
                return
            if not isinstance(raw, dict):
                return
            goals = raw.get("goals")
            for goal in goals if isinstance(goals, list) else []:
                if isinstance(goal, list) and len(goal) == 2:
                    self._goals.add((str(goal[0]), str(goal[1])))
            entries = raw.get("bindings", raw)
            if not isinstance(entries, dict):
                return
            for key, rec in entries.items():
                if not isinstance(rec, dict):
                    continue
                try:
                    self._bindings[str(key)] = SaveBinding(
                        device_id=str(rec.get("device_id") or ""),
                        save_slot=_normalize_save_slot(rec.get("save_slot")),
                        seed=str(rec.get("seed") or ""),
                        slot=str(rec.get("slot") or ""),
                        fingerprint=str(rec.get("fingerprint") or ""),
                        moon_count=max(0, int(rec.get("moon_count") or 0)),
                        updated_at=float(rec.get("updated_at") or 0.0),
                    )
                except Exception:
                    continue

    def _persist_locked(self) -> None:
        payload = {
            "version": 1,
            "bindings": {k: asdict(v) for k, v in sorted(self._bindings.items())},
            "goals": [list(goal) for goal in sorted(self._goals)],
        }
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(self._path.suffix + ".tmp")
            tmp.write_text(
                json.dumps(payload, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            os.replace(tmp, self._path)
        except Exception:
            log.warning("save_bindings: failed to persist to %s", self._path, exc_info=True)

    def get(self, device_id: str, save_slot: int | None = None) -> SaveBinding | None:
        key = _binding_key(device_id, save_slot)
        with self._lock:
            b = self._bindings.get(key)
            return SaveBinding(**asdict(b)) if b is not None else None

    def bind(
        self,
        device_id: str,
        save_slot: int | None,
        seed: str,
        slot: str,
        fingerprint: str,
        moon_count: int,
    ) -> SaveBinding | None:
        """Record or update the binding for ``(device_id, save_slot)``.

        Returns None without writing when both ``seed`` and ``slot`` are empty
        (e.g. AP hasn't reported RoomInfo/Connected yet).
        """
        seed_s = (seed or "").strip()
        slot_s = (slot or "").strip()
        if not seed_s and not slot_s:
            return None
        dev = (device_id or "").strip() or "default"
        norm_slot = _normalize_save_slot(save_slot)
        key = _binding_key(dev, norm_slot)
        rec = SaveBinding(
            device_id=dev,
            save_slot=norm_slot,
            seed=seed_s,
            slot=slot_s,
            fingerprint=fingerprint,
            moon_count=max(0, int(moon_count)),
            updated_at=time.time(),
        )
        with self._lock:
            self._bindings[key] = rec
            self._persist_locked()
        return rec

    def unbind(self, device_id: str, save_slot: int | None = None) -> bool:
        """Remove persisted binding(s) for ``device_id``.

        When ``save_slot`` is None, removes every binding for ``device_id``
        (across all slots). Returns True if at least one binding was removed.
        """
        dev = (device_id or "").strip() or "default"
        with self._lock:
            if save_slot is not None:
                key = _binding_key(dev, save_slot)
                removed = self._bindings.pop(key, None) is not None
            else:
                prefix = f"{dev}::"
                keys = [k for k in self._bindings if k.startswith(prefix)]
                for k in keys:
                    del self._bindings[k]
                removed = bool(keys)
            if removed:
                self._persist_locked()
            return removed

    def mark_goal_reported(self, seed: str, slot: str) -> None:
        """Remember that this slot's goal was reported, so a finished save is
        not held as new progress after SMOClient restarts."""
        goal = ((seed or "").strip(), (slot or "").strip())
        with self._lock:
            if all(goal) and goal not in self._goals:
                self._goals.add(goal)
                self._persist_locked()

    def is_goal_reported(self, seed: str, slot: str) -> bool:
        with self._lock:
            return ((seed or "").strip(), (slot or "").strip()) in self._goals

    def check_binding(
        self,
        device_id: str,
        save_slot: int | None,
        current_seed: str,
        current_slot: str,
        entries: list[dict[str, Any]],
        goal_reached: bool,
    ) -> BindingCheckResult:
        """Evaluate whether a snapshot matches the persisted binding."""
        fp, moon_count = compute_save_fingerprint(entries, goal_reached)
        existing = self.get(device_id, save_slot)
        if is_fresh_save(moon_count, goal_reached):
            return BindingCheckResult(
                status="fresh",
                fingerprint=fp,
                moon_count=moon_count,
                existing=existing,
            )

        if existing is not None:
            cur_seed = (current_seed or "").strip()
            cur_slot = (current_slot or "").strip()
            seed_conflict = bool(cur_seed and existing.seed and cur_seed != existing.seed)
            slot_conflict = bool(cur_slot and existing.slot and cur_slot != existing.slot)
            if seed_conflict or slot_conflict:
                return BindingCheckResult(
                    status="mismatch",
                    fingerprint=fp,
                    moon_count=moon_count,
                    existing=existing,
                )

        return BindingCheckResult(
            status="matched",
            fingerprint=fp,
            moon_count=moon_count,
            existing=existing,
        )
