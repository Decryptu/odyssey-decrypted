"""EnergyLink amounts that are not settled yet, kept on disk.

Mario's coins and the team's energy pool live in different places, so energy
can be between the two when the connection drops or the client closes. It is
written to ``%APPDATA%/SMOArchipelago/energy_link.json`` until it has arrived.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

from .setup_state import _user_data_dir

log = logging.getLogger(__name__)

ENERGY_FILENAME = "energy_link.json"


@dataclass
class PendingEnergy:
    # Joules for the pool that have not been sent.
    owed: int = 0
    # Joules sent to the pool that the server has not confirmed.
    batch: int = 0
    batch_id: str = ""
    # The withdrawal the server has not answered, and the coins it should give.
    withdraw_id: str = ""
    withdraw_coins: int = 0
    # Coins taken from the pool that Mario does not have yet.
    undelivered: int = 0


class EnergyStore:
    """JSON file of ``"<seed>::<team>::<slot>" -> PendingEnergy``."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or _user_data_dir().parent / ENERGY_FILENAME

    def _read(self) -> dict[str, Any]:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            log.warning("energy_link: failed to read %s; starting fresh", self._path)
            return {}
        return raw if isinstance(raw, dict) else {}

    def load(self, key: str) -> PendingEnergy:
        rec = self._read().get(key)
        pending = PendingEnergy()
        if isinstance(rec, dict):
            for f in fields(PendingEnergy):
                value = rec.get(f.name)
                if type(value) is type(f.default):
                    setattr(pending, f.name, value)
        return pending

    def save(self, key: str, pending: PendingEnergy) -> None:
        # Read again first: another client may have written for its own slot.
        data = self._read()
        if pending == PendingEnergy():
            if data.pop(key, None) is None:
                return
        else:
            data[key] = asdict(pending)
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError:
            log.warning("energy_link: failed to write %s", self._path, exc_info=True)
