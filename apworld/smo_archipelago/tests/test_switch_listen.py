"""The client keeps running while its Switch port is taken, and takes it over later."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import pytest

_AP = Path(__file__).resolve().parents[3] / "vendor" / "Archipelago"
if (_AP / "CommonClient.py").exists() and str(_AP) not in sys.path:
    sys.path.insert(0, str(_AP))
try:  # pragma: no cover
    import ModuleUpdate  # type: ignore[import-not-found]
    ModuleUpdate.update_ran = True
except ImportError:
    pass

pytest.importorskip(
    "CommonClient",
    reason="Archipelago checkout not present; init the vendor/Archipelago submodule.",
)

from client import main as client_main  # noqa: E402


@pytest.mark.asyncio
async def test_retries_until_the_port_is_free(monkeypatch, caplog):
    events: list[str] = []

    class Server:
        failures = 3

        async def start(self):
            if self.failures:
                self.failures -= 1
                raise OSError(98, "Address already in use")
            events.append("listening")

    class Discovery:
        async def start(self):
            events.append("discovery")

    async def no_wait(_seconds):
        pass

    monkeypatch.setattr(client_main.asyncio, "sleep", no_wait)
    with caplog.at_level(logging.INFO, logger="Client"):
        await client_main._listen_for_switch(Server(), Discovery(), 17777)
    assert events == ["listening", "discovery"]
    shown = [r.getMessage() for r in caplog.records if r.name == "Client"]
    assert len(shown) == 2
    assert "17777" in shown[0] and "Address already in use" in shown[0]
