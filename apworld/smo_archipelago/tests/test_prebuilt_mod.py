"""Tests for prebuilt switch-mod distribution and runtime table delivery."""

from __future__ import annotations

import asyncio
import json
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

from _setup import build as setup_build
from _setup import prereqs as setup_prereqs
from _setup import wizard_cli
from client import protocol
from client.datapackage import DataPackage
from client.maps import CaptureMap, ShineMap
from client.state import BridgeState
from client.switch_server import (
    SwitchServer,
    _SHINE_TABLE_CHUNK_SIZE,
    _SwitchConn,
)


def test_capture_table_msg_roundtrip():
    msg = protocol.CaptureTableMsg(
        entries=[{"bit": 0, "hack": "Kuribo"}, {"bit": 1, "hack": "TRex"}],
        aliases=[{"bit": 12, "hack": "GotogotonLake"}],
    )
    raw = protocol.encode(msg)
    assert raw.endswith(b"\n")
    assert len(raw) <= protocol.MAX_LINE_BYTES
    decoded = protocol.decode(raw)
    assert decoded["t"] == "capture_table"
    assert decoded["entries"] == [{"bit": 0, "hack": "Kuribo"}, {"bit": 1, "hack": "TRex"}]
    assert decoded["aliases"] == [{"bit": 12, "hack": "GotogotonLake"}]


def test_shine_table_msg_roundtrip():
    rows = [
        {
            "stage": "WaterfallWorldHomeStage",
            "obj": f"obj{i}",
            "uid": 100 + i,
            "kingdom": "Cascade",
            "shine_id": f"Synthetic Moon {i}",
            "progression": (i == 0),
        }
        for i in range(_SHINE_TABLE_CHUNK_SIZE)
    ]
    msg = protocol.ShineTableMsg(reset=True, rows=rows)
    raw = protocol.encode(msg)
    assert raw.endswith(b"\n")
    assert len(raw) <= protocol.MAX_LINE_BYTES
    decoded = protocol.decode(raw)
    assert decoded["t"] == "shine_table"
    assert decoded["reset"] is True
    assert len(decoded["rows"]) == _SHINE_TABLE_CHUNK_SIZE
    assert decoded["rows"][0]["progression"] is True


def test_maps_runtime_helpers(tmp_path: Path):
    shine_json = tmp_path / "shine_map.json"
    shine_json.write_text(
        json.dumps([
            {
                "stage_name": "CapWorldHomeStage",
                "object_id": "obj1",
                "shine_uid": 42,
                "kingdom": "Cap",
                "shine_id": "Test Moon",
            }
        ]),
        encoding="utf-8",
    )
    sm = ShineMap(shine_json)
    assert sm.resolve_entry_by_location("Cap", "Test Moon") == (
        "CapWorldHomeStage",
        "obj1",
        42,
    )
    assert sm.resolve_entry_by_location("Cap", "Missing") is None

    cap_json = tmp_path / "capture_map.json"
    cap_json.write_text(
        json.dumps([
            {"hack_name": "GotogotonCity", "cap": "Puzzle Part"},
            {"hack_name": "GotogotonLake", "cap": "Puzzle Part"},
            {"hack_name": "TRex", "cap": "T-Rex"},
        ]),
        encoding="utf-8",
    )
    cm = CaptureMap(cap_json)
    assert cm.cap_to_hacks("Puzzle Part") == ["GotogotonCity", "GotogotonLake"]
    assert cm.cap_to_hacks("T-Rex") == ["TRex"]
    assert cm.cap_to_hacks("UnknownCap") == ["UnknownCap"]


def test_switch_server_pushes_runtime_tables_on_replay():
    sent: list[dict] = []

    class _FakeWriter:
        def is_closing(self) -> bool:
            return False

        def write(self, data: bytes) -> None:
            sent.append(protocol.decode(data))

        async def drain(self) -> None:
            return None

    rows = [
        {
            "stage": "WaterfallWorldHomeStage",
            "obj": f"obj{i}",
            "uid": i,
            "kingdom": "Cascade",
            "shine_id": f"Moon {i}",
            "progression": False,
        }
        for i in range(_SHINE_TABLE_CHUNK_SIZE + 5)
    ]

    async def _noop(*args, **kwargs):
        return None

    sw = SwitchServer(
        host="127.0.0.1",
        port=0,
        state=BridgeState(),
        on_check=_noop,
        on_goal=_noop,
        get_capture_table=lambda: (
            [{"bit": 0, "hack": "Kuribo"}],
            [{"bit": 1, "hack": "GotogotonLake"}],
        ),
        get_shine_table_rows=lambda: rows,
    )
    conn = _SwitchConn(
        device_id="test-sw",
        peer_ip="127.0.0.1",
        writer=_FakeWriter(),  # type: ignore[arg-type]
        writer_lock=asyncio.Lock(),
        hello={"t": "hello"},
    )
    asyncio.run(sw._run_post_hello_replay(conn))

    assert sent[0]["t"] == "capture_table"
    assert sent[0]["entries"] == [{"bit": 0, "hack": "Kuribo"}]
    assert sent[0]["aliases"] == [{"bit": 1, "hack": "GotogotonLake"}]

    shine_msgs = [m for m in sent if m["t"] == "shine_table"]
    assert len(shine_msgs) == 2
    assert shine_msgs[0]["reset"] is True
    assert len(shine_msgs[0]["rows"]) == _SHINE_TABLE_CHUNK_SIZE
    assert shine_msgs[1]["reset"] is False
    assert len(shine_msgs[1]["rows"]) == 5


def test_check_all_skips_build_tools_when_prebuilt_present(monkeypatch):
    called: list[str] = []

    def _ok(key: str):
        def _fn(*args, **kwargs):
            called.append(key)
            return setup_prereqs.PrereqResult(key=key, name=key, ok=True, detail="ok")
        return _fn

    for key, fn_name in (
        ("msvc_runtime", "check_msvc_runtime"),
        ("llvm19", "check_llvm19"),
        ("winlibs", "check_winlibs"),
        ("sail_python_deps", "check_sail_python_deps"),
        ("cmake", "check_cmake"),
        ("ninja", "check_ninja"),
        ("python312", "check_python312"),
        ("hactool", "check_hactool"),
        ("nstool", "check_nstool"),
        ("prodkeys", "check_prod_keys"),
    ):
        monkeypatch.setattr(setup_prereqs, fn_name, _ok(key))

    monkeypatch.setattr(setup_build, "prebuilt_exefs_dir", lambda: Path("C:/fake/exefs"))
    res = setup_prereqs.check_all()
    keys = [r.key for r in res]
    assert keys == ["msvc_runtime", "python312", "hactool", "nstool", "prodkeys"]
    assert "llvm19" not in called
    assert "cmake" not in called
    assert "ninja" not in called


def test_run_build_short_circuits_when_prebuilt_present(tmp_path: Path, monkeypatch):
    subsdk = tmp_path / "subsdk9"
    npdm = tmp_path / "main.npdm"
    subsdk.write_bytes(b"ELF")
    npdm.write_bytes(b"META")

    monkeypatch.setattr(
        setup_build,
        "collect_prebuilt_outputs",
        lambda: {"subsdk9": subsdk, "main.npdm": npdm},
    )
    events: list[dict] = []
    outcome = wizard_cli.run_build("127.0.0.1", callback=events.append)
    assert outcome.ok is True
    assert outcome.outputs == {"subsdk9": subsdk, "main.npdm": npdm}
    assert "prebuilt" in outcome.step_results
    assert any(e.get("event") == "build_outputs" for e in events)


def test_install_apworld_bundle_prebuilt(tmp_path: Path, monkeypatch):
    import scripts.install_apworld as install_mod

    prebuilt_dir = tmp_path / "exefs"
    prebuilt_dir.mkdir()
    (prebuilt_dir / "subsdk9").write_bytes(b"NSO0_PREBUILT")
    (prebuilt_dir / "main.npdm").write_bytes(b"META_PREBUILT")

    fake_dst_dir = tmp_path / "custom_worlds"
    fake_dst = fake_dst_dir / "odyssey_decrypted.apworld"
    monkeypatch.setattr(install_mod, "DST_DIR", fake_dst_dir)
    monkeypatch.setattr(install_mod, "DST", fake_dst)
    monkeypatch.setattr(install_mod, "LEGACY_DSTS", ())

    rc = install_mod.main(["--bundle-prebuilt", str(prebuilt_dir)])
    assert rc == 0
    assert fake_dst.is_file()
    with zipfile.ZipFile(fake_dst) as zf:
        names = set(zf.namelist())
        assert "odyssey_decrypted/_setup/prebuilt/exefs/subsdk9" in names
        assert "odyssey_decrypted/_setup/prebuilt/exefs/main.npdm" in names
        assert zf.read("odyssey_decrypted/_setup/prebuilt/exefs/subsdk9") == b"NSO0_PREBUILT"
