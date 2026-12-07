"""Tests for the optional ImGui AP-credit HUD overlay toggle across
protocol.py, config.py, and switch_server.py.
"""

from __future__ import annotations

import asyncio
import json

from client import protocol
from client.config import Config
from client.protocol import HelloAckMsg
from client.state import BridgeState
from client.switch_server import SwitchServer


def test_hello_ack_omits_hud_overlay_when_none():
    line = protocol.encode(HelloAckMsg(ok=True, seed="s", slot="Mario"))
    parsed = json.loads(line.decode("utf-8"))
    assert "hud_overlay_enabled" not in parsed


def test_hello_ack_encodes_hud_overlay_bools():
    on_line = protocol.encode(HelloAckMsg(ok=True, hud_overlay_enabled=True))
    off_line = protocol.encode(HelloAckMsg(ok=True, hud_overlay_enabled=False))
    assert json.loads(on_line.decode("utf-8"))["hud_overlay_enabled"] is True
    assert json.loads(off_line.decode("utf-8"))["hud_overlay_enabled"] is False


def test_config_loads_hud_overlay(tmp_path):
    cfg_file = tmp_path / "bridge.toml"
    cfg_file.write_text("[bridge]\nhud_overlay = true\n", encoding="utf-8")
    cfg = Config.load(cfg_file)
    assert cfg.bridge.hud_overlay is True

    default_cfg = Config.load(None)
    assert default_cfg.bridge.hud_overlay is False


def _run_hello_and_toggle(initial_enabled: bool, toggle_to: bool) -> tuple[dict, dict]:
    async def _run():
        state = BridgeState()
        state.seed = "seed-hud"
        state.slot = "Mario"
        srv = SwitchServer(
            host="127.0.0.1",
            port=0,
            state=state,
            on_check=lambda msg: None,
            on_goal=lambda: None,
            hud_overlay_enabled=initial_enabled,
        )
        await srv.start()
        port = srv._server.sockets[0].getsockname()[1]
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            hello = json.dumps({
                "t": "hello",
                "mod_ver": "0.1",
                "smo_ver": "1.4.0",
                "device_id": "test-sw",
            }) + "\n"
            writer.write(hello.encode())
            await writer.drain()

            first_ack = None
            for _ in range(10):
                raw = await asyncio.wait_for(reader.readline(), timeout=2.0)
                msg = json.loads(raw.decode())
                if msg.get("t") == "hello_ack":
                    first_ack = msg
                    break

            srv.set_hud_overlay_enabled(toggle_to)
            await srv.push_hud_overlay_helloack()

            second_ack = None
            for _ in range(10):
                raw = await asyncio.wait_for(reader.readline(), timeout=2.0)
                msg = json.loads(raw.decode())
                if msg.get("t") == "hello_ack":
                    second_ack = msg
                    break

            writer.close()
            await writer.wait_closed()
            return first_ack, second_ack
        finally:
            await srv.stop()

    return asyncio.run(_run())


def test_switch_server_hello_default_off_then_toggle_on():
    first_ack, second_ack = _run_hello_and_toggle(initial_enabled=False, toggle_to=True)
    assert first_ack is not None
    assert first_ack["ok"] is True
    assert "hud_overlay_enabled" not in first_ack

    assert second_ack is not None
    assert second_ack["ok"] is True
    assert second_ack["hud_overlay_enabled"] is True


def test_switch_server_hello_initial_on_then_toggle_off():
    first_ack, second_ack = _run_hello_and_toggle(initial_enabled=True, toggle_to=False)
    assert first_ack is not None
    assert first_ack["hud_overlay_enabled"] is True

    assert second_ack is not None
    assert second_ack["hud_overlay_enabled"] is False
