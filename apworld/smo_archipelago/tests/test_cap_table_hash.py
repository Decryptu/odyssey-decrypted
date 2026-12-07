"""Tests for HELLO `cap_table_hash` generation and drift detection."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import re
from pathlib import Path

import pytest

from client import protocol
from client.datapackage import (
    DataPackage,
    compute_capture_table_hash,
)
from client.protocol import HelloMsg
from client.state import BridgeState
from client.switch_server import SwitchServer

REPO_ROOT = Path(__file__).resolve().parents[3]
SYNC_SCRIPT = REPO_ROOT / "scripts" / "sync_capture_table.py"
ITEMS_JSON = REPO_ROOT / "apworld" / "smo_archipelago" / "data" / "items.json"


def _load_sync_module():
    spec = importlib.util.spec_from_file_location("sync_capture_table", SYNC_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _drain_messages(
    reader: asyncio.StreamReader, n: int, timeout: float = 2.0
) -> list[dict]:
    buf = bytearray()
    out: list[dict] = []
    async with asyncio.timeout(timeout):
        while len(out) < n:
            chunk = await reader.read(4096)
            if not chunk:
                break
            buf.extend(chunk)
            for line in protocol.iter_lines(buf):
                out.append(protocol.decode(line))
    return out


# ---------------------------------------------------------------------------
# Hash computation & generator parity
# ---------------------------------------------------------------------------

def test_compute_capture_table_hash_format_and_sensitivity():
    h1 = compute_capture_table_hash(["Paragoomba", "T-Rex", "Yoshi"])
    assert re.fullmatch(r"sha1:[0-9a-f]{40}", h1)
    # Order matters (indices map to captures_unlocked bits).
    h_reordered = compute_capture_table_hash(["T-Rex", "Paragoomba", "Yoshi"])
    assert h_reordered != h1
    # Additions / removals / renames change the hash.
    assert compute_capture_table_hash(["Paragoomba", "T-Rex"]) != h1
    assert compute_capture_table_hash(["Paragoomba", "T-Rex", "Yoshi", "Pokio"]) != h1
    assert compute_capture_table_hash(["Paragoomba", "TRex", "Yoshi"]) != h1


def test_datapackage_and_sync_capture_table_hash_parity(tmp_path, monkeypatch):
    """DataPackage (dir + package) and sync_capture_table.py must agree byte-for-byte."""
    dp_dir = DataPackage(apworld_data_dir=ITEMS_JSON.parent)
    assert re.fullmatch(r"sha1:[0-9a-f]{40}", dp_dir.cap_table_hash)

    # Exercise `_load_apworld_from_package` via a minimal importable package
    # (importing the real `smo_archipelago` package requires Archipelago's BaseClasses).
    pkg_root = tmp_path / "pkg_root"
    pkg_data = pkg_root / "fake_odyssey_pkg" / "data"
    pkg_data.mkdir(parents=True)
    (pkg_root / "fake_odyssey_pkg" / "__init__.py").write_text("", encoding="utf-8")
    (pkg_data / "items.json").write_text(ITEMS_JSON.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.syspath_prepend(str(pkg_root))
    dp_pkg = DataPackage(apworld_package="fake_odyssey_pkg")
    assert dp_pkg.cap_table_hash == dp_dir.cap_table_hash

    out_header = tmp_path / "capture_table.h"
    sync_mod = _load_sync_module()
    rc = sync_mod.main([
        "--items", str(ITEMS_JSON),
        "--capture-map", str(tmp_path / "absent_capture_map.json"),
        "--out", str(out_header),
    ])
    assert rc == 0
    header_text = out_header.read_text(encoding="utf-8")
    m = re.search(
        r'inline constexpr std::string_view kCaptureTableHash = "(sha1:[0-9a-f]{40})";',
        header_text,
    )
    assert m is not None, f"kCaptureTableHash missing from generated header:\n{header_text}"
    assert m.group(1) == dp_dir.cap_table_hash


def test_datapackage_without_source_has_empty_cap_table_hash():
    assert DataPackage().cap_table_hash == ""


# ---------------------------------------------------------------------------
# SwitchServer HELLO drift detection
# ---------------------------------------------------------------------------

def test_hello_accepts_matching_cap_table_hash():
    async def _run():
        expected = compute_capture_table_hash(["Paragoomba", "T-Rex"])
        state = BridgeState()
        state.slot = "Mario"
        state.seed = "TEST"

        async def on_check(_): return None
        async def on_goal(): ...

        sw = SwitchServer(
            "127.0.0.1", 0, state, on_check, on_goal,
            cap_table_hash=expected,
        )
        server = await asyncio.start_server(sw._handle_client, "127.0.0.1", 0)
        sw._server = server
        port = server.sockets[0].getsockname()[1]

        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        try:
            writer.write(protocol.encode(HelloMsg(
                mod_ver="0.1.0", smo_ver="1.4.0", cap_table_hash=expected,
            )))
            await writer.drain()
            msgs = await _drain_messages(reader, n=3, timeout=2.0)
            ack = msgs[0]
            assert ack["t"] == "hello_ack"
            assert ack["ok"] is True
            assert ack["cap_table_hash"] == expected
            assert state.switch_conn == "ready"
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            await sw.stop()

    asyncio.run(_run())


def test_hello_refuses_mismatched_cap_table_hash():
    async def _run():
        bridge_hash = compute_capture_table_hash(["Paragoomba", "T-Rex"])
        mod_hash = compute_capture_table_hash(["Paragoomba", "T-Rex", "Pokio"])
        state = BridgeState()

        async def on_check(_): return None
        async def on_goal(): ...

        sw = SwitchServer(
            "127.0.0.1", 0, state, on_check, on_goal,
            cap_table_hash=bridge_hash,
        )
        server = await asyncio.start_server(sw._handle_client, "127.0.0.1", 0)
        sw._server = server
        port = server.sockets[0].getsockname()[1]

        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        try:
            writer.write(protocol.encode(HelloMsg(
                mod_ver="0.1.0", smo_ver="1.4.0", cap_table_hash=mod_hash,
            )))
            await writer.drain()
            msgs = await _drain_messages(reader, n=1, timeout=2.0)
            ack = msgs[0]
            assert ack["t"] == "hello_ack"
            assert ack["ok"] is False
            assert ack["cap_table_hash"] == bridge_hash
            assert bridge_hash in ack["err"]
            assert mod_hash in ack["err"]
            # Fits inside Switch mod's kLongFieldCap (256) without truncation.
            assert len(ack["err"].encode("utf-8")) < 256
            # Bridge closes the socket immediately on refusal.
            async with asyncio.timeout(2.0):
                leftover = await reader.read(4096)
            assert leftover == b""
            assert state.switch_conn == "disconnected"
            assert any(
                "cap_table mismatch" in line.lower() for line in state.last_messages
            ), f"no cap_table mismatch line; got {list(state.last_messages)}"
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            await sw.stop()

    asyncio.run(_run())


def test_hello_allows_empty_mod_cap_table_hash_for_back_compat(caplog):
    async def _run():
        bridge_hash = compute_capture_table_hash(["Paragoomba", "T-Rex"])
        state = BridgeState()

        async def on_check(_): return None
        async def on_goal(): ...

        sw = SwitchServer(
            "127.0.0.1", 0, state, on_check, on_goal,
            cap_table_hash=bridge_hash,
        )
        server = await asyncio.start_server(sw._handle_client, "127.0.0.1", 0)
        sw._server = server
        port = server.sockets[0].getsockname()[1]

        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        try:
            with caplog.at_level("WARNING"):
                writer.write(protocol.encode(HelloMsg(
                    mod_ver="0.1.0", smo_ver="1.4.0", cap_table_hash="",
                )))
                await writer.drain()
                msgs = await _drain_messages(reader, n=3, timeout=2.0)
            ack = msgs[0]
            assert ack["ok"] is True
            assert ack["cap_table_hash"] == bridge_hash
            assert state.switch_conn == "ready"
            assert any("omitted cap_table_hash" in rec.message for rec in caplog.records)
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            await sw.stop()

    asyncio.run(_run())


def test_push_deathlink_helloack_carries_cap_table_hash():
    async def _run():
        bridge_hash = compute_capture_table_hash(["Paragoomba", "T-Rex"])
        state = BridgeState()

        async def on_check(_): return None
        async def on_goal(): ...

        sw = SwitchServer(
            "127.0.0.1", 0, state, on_check, on_goal,
            cap_table_hash=bridge_hash,
        )
        server = await asyncio.start_server(sw._handle_client, "127.0.0.1", 0)
        sw._server = server
        port = server.sockets[0].getsockname()[1]

        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        try:
            writer.write(protocol.encode(HelloMsg(
                mod_ver="0.1.0", smo_ver="1.4.0", cap_table_hash=bridge_hash,
            )))
            await writer.drain()
            await _drain_messages(reader, n=3, timeout=2.0)

            sw.set_deathlink_enabled(True)
            await sw.push_deathlink_helloack()
            pushed = await _drain_messages(reader, n=1, timeout=2.0)
            assert pushed[0]["t"] == "hello_ack"
            assert pushed[0]["deathlink_enabled"] is True
            assert pushed[0]["cap_table_hash"] == bridge_hash
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            await sw.stop()

    asyncio.run(_run())
