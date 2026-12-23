"""Tests for seed-to-save binding and the full stale-save check guard."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from client import protocol
from client.protocol import (
    CheckMsg,
    GoalMsg,
    HelloMsg,
    KingdomExitMsg,
    PaySnapshotEntry,
    PaySnapshotMsg,
    StateBeginMsg,
    StateChunkMsg,
    StateEndMsg,
)
from client.save_binding import (
    SaveBindingStore,
    compute_save_fingerprint,
    is_fresh_save,
)
from client.state import BridgeState
from client.switch_server import SwitchServer


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _moon(stage: str, obj: str, uid: int) -> dict:
    return {"kind": "moon", "stage_name": stage, "object_id": obj, "shine_uid": uid}


async def _start_local_server(sw: SwitchServer):
    server = await asyncio.start_server(sw._handle_client, "127.0.0.1", 0)
    sw._server = server
    return server, server.sockets[0].getsockname()[1]


async def _drain_messages(reader: asyncio.StreamReader, timeout: float = 0.25) -> list[dict]:
    buf = bytearray()
    out: list[dict] = []

    async def _pump():
        while True:
            chunk = await reader.read(4096)
            if not chunk:
                return
            buf.extend(chunk)
            while True:
                nl = buf.find(b"\n")
                if nl < 0:
                    break
                line = bytes(buf[:nl]).strip()
                del buf[: nl + 1]
                if line:
                    out.append(json.loads(line))

    try:
        await asyncio.wait_for(_pump(), timeout=timeout)
    except asyncio.TimeoutError:
        pass
    return out


def _make_resolver(table: dict):
    def resolve(entry: dict):
        return table.get((entry.get("stage_name"), entry.get("object_id")))
    return resolve


def _snapshot_msgs(shines: list[dict], *, goal: bool = False, save_slot: int = 0) -> list:
    msgs = [StateBeginMsg(mod_ver="0.1.0", save_slot=save_slot)]
    if shines:
        msgs.append(StateChunkMsg(stage_name="WaterfallWorldHomeStage", shines=shines))
    msgs.append(StateChunkMsg(stage_name="_meta", captures=[], goal_reached=goal))
    msgs.append(StateEndMsg())
    return msgs


# ---------------------------------------------------------------------------
# Pure SaveBindingStore unit tests
# ---------------------------------------------------------------------------


def test_fingerprint_deterministic_and_ignores_captures():
    e1 = [
        _moon("CapWorldHomeStage", "MoonA", 1),
        _moon("WaterfallWorldHomeStage", "MoonB", 2),
        {"kind": "capture", "hack_name": "Frog"},
    ]
    e2 = [
        _moon("WaterfallWorldHomeStage", "MoonB", 2),
        _moon("CapWorldHomeStage", "MoonA", 1),
        _moon("CapWorldHomeStage", "MoonA", 1),  # duplicate
    ]
    fp1, n1 = compute_save_fingerprint(e1, goal_reached=False)
    fp2, n2 = compute_save_fingerprint(e2, goal_reached=False)
    assert fp1 == fp2
    assert n1 == n2 == 2

    fp_goal, _ = compute_save_fingerprint(e1, goal_reached=True)
    assert fp_goal != fp1
    assert is_fresh_save(0, False) is True
    assert is_fresh_save(1, False) is False
    assert is_fresh_save(0, True) is False


def test_store_persists_reloads_and_unbinds(tmp_path: Path):
    path = tmp_path / "save_bindings.json"
    store = SaveBindingStore(path)
    rec = store.bind("Ryujinx", 0, "SEED_A", "Mario", "abc123", 4)
    assert rec is not None
    assert path.exists()

    # Reload in a fresh store instance.
    store2 = SaveBindingStore(path)
    loaded = store2.get("Ryujinx", 0)
    assert loaded is not None
    assert loaded.seed == "SEED_A"
    assert loaded.slot == "Mario"
    assert loaded.fingerprint == "abc123"
    assert loaded.moon_count == 4

    # Unbind removes persisted record.
    assert store2.unbind("Ryujinx") is True
    assert store2.get("Ryujinx", 0) is None
    assert SaveBindingStore(path).get("Ryujinx", 0) is None
    assert store2.unbind("Ryujinx") is False


def test_store_tolerates_corrupt_json(tmp_path: Path):
    path = tmp_path / "save_bindings.json"
    path.write_text("{not valid json", encoding="utf-8")
    store = SaveBindingStore(path)
    assert store.get("Ryujinx", 0) is None


def test_check_binding_fresh_matched_and_mismatch(tmp_path: Path):
    store = SaveBindingStore(tmp_path / "save_bindings.json")
    store.bind("Switch1", 0, "SEED_A", "Mario", "fp1", 3)

    # Fresh save (0 moons, no goal) is always safe to auto-bind to a new seed.
    res_fresh = store.check_binding("Switch1", 0, "SEED_B", "Mario", [], False)
    assert res_fresh.status == "fresh"

    # Non-fresh save on same seed & slot matches.
    moons = [_moon("WaterfallWorldHomeStage", "MoonA", 10)]
    res_same = store.check_binding("Switch1", 0, "SEED_A", "Mario", moons, False)
    assert res_same.status == "matched"

    # Non-fresh save on a DIFFERENT seed is a mismatch.
    res_seed_diff = store.check_binding("Switch1", 0, "SEED_B", "Mario", moons, False)
    assert res_seed_diff.status == "mismatch"
    assert res_seed_diff.existing is not None
    assert res_seed_diff.existing.seed == "SEED_A"

    # Non-fresh save on a DIFFERENT slot is also a mismatch.
    res_slot_diff = store.check_binding("Switch1", 0, "SEED_A", "Luigi", moons, False)
    assert res_slot_diff.status == "mismatch"


# ---------------------------------------------------------------------------
# End-to-end TCP save-guard tests
# ---------------------------------------------------------------------------


def test_seed_mismatch_holds_even_when_all_moons_already_checked(tmp_path: Path):
    """A non-fresh save bound to SEED_A loaded against SEED_B must be HELD
    even if SEED_B already has all those moons in locations_checked."""
    async def _run():
        bindings = SaveBindingStore(tmp_path / "bindings.json")
        bindings.bind("Ryujinx", 0, "SEED_A", "Mario", "oldfp", 2)

        state = BridgeState()
        state.seed = "SEED_B"
        state.slot = "Mario"
        forwarded: list[dict] = []

        async def on_check(msg):
            forwarded.append(msg)
            return 1001

        async def on_goal():
            pass

        sw = SwitchServer(
            "127.0.0.1", 0, state, on_check, on_goal,
            resolve_entry_to_loc_id=_make_resolver({
                ("WaterfallWorldHomeStage", "MoonA"): 1001,
            }),
            get_already_checked_loc_ids=lambda: {1001},  # 0 new moons!
            is_goal_finished=lambda: False,
            save_bindings=bindings,
        )
        _, port = await _start_local_server(sw)

        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        try:
            writer.write(protocol.encode(HelloMsg(mod_ver="0.1.0", smo_ver="1.4.0", device_id="Ryujinx")))
            await writer.drain()
            await _drain_messages(reader, timeout=0.2)

            for m in _snapshot_msgs([{"object_id": "MoonA", "shine_uid": 100}], save_slot=0):
                writer.write(protocol.encode(m))
            await writer.drain()
            reply = await _drain_messages(reader, timeout=0.25)

            assert forwarded == []
            sg = sw.save_guard_status()
            assert sg["state"] == "held"
            assert sg["reason"] == "seed_mismatch"
            # Switch receives a Cappy warning bubble.
            cappy_msgs = [m for m in reply if m.get("t") == "cappy"]
            assert any("Wrong seed save" in m.get("text", "") for m in cappy_msgs)

            # Confirming rebinds the save to SEED_B and releases checks.
            assert await sw.confirm_pending_snapshot() is True
            assert sw.save_guard_status()["state"] == "ok"
            assert len(forwarded) == 1
            updated = bindings.get("Ryujinx", 0)
            assert updated is not None and updated.seed == "SEED_B"
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            await sw.stop()

    asyncio.run(_run())


def test_live_checks_goal_exit_and_pay_gated_while_held_then_flushed_on_confirm(
    tmp_path: Path,
):
    """While a snapshot is held, live checks, goals, kingdom exits, and pay
    snapshots must NOT reach AP; confirming flushes all of them in order."""
    async def _run():
        bindings = SaveBindingStore(tmp_path / "bindings.json")
        state = BridgeState()
        state.seed = "SEED_1"
        state.slot = "Mario"

        forwarded_checks: list[dict] = []
        goals: list[bool] = []
        exits: list[tuple[str, str]] = []
        pays: list[dict[str, int]] = []

        async def on_check(msg):
            forwarded_checks.append(msg)
            return 1001 if msg.get("object_id") == "MoonA" else 1002

        async def on_goal():
            goals.append(True)

        async def on_exit(kingdom, dest):
            exits.append((kingdom, dest))

        async def on_pay(totals):
            pays.append(totals)

        sw = SwitchServer(
            "127.0.0.1", 0, state, on_check, on_goal,
            on_kingdom_exit=on_exit,
            on_pay_snapshot=on_pay,
            resolve_entry_to_loc_id=_make_resolver({
                ("WaterfallWorldHomeStage", "MoonA"): 1001,
            }),
            get_already_checked_loc_ids=lambda: set(),
            is_goal_finished=lambda: False,
            save_bindings=bindings,
        )
        _, port = await _start_local_server(sw)

        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        try:
            writer.write(protocol.encode(HelloMsg(mod_ver="0.1.0", smo_ver="1.4.0", device_id="SwitchA")))
            await writer.drain()
            await _drain_messages(reader, timeout=0.2)

            # Send a non-fresh snapshot with 1 uncredited moon -> HELD.
            for m in _snapshot_msgs([{"object_id": "MoonA", "shine_uid": 100}], save_slot=0):
                writer.write(protocol.encode(m))
            # Immediately follow with live telemetry while still held.
            writer.write(protocol.encode(CheckMsg(
                kind="moon", stage_name="WaterfallWorldHomeStage",
                object_id="MoonLive", shine_uid=101,
            )))
            writer.write(protocol.encode(GoalMsg()))
            writer.write(protocol.encode(KingdomExitMsg(kingdom="Cascade", dest_stage="SandWorldHomeStage")))
            writer.write(protocol.encode(PaySnapshotMsg(entries=[
                PaySnapshotEntry(kingdom="Cascade", pay=5),
            ])))
            await writer.drain()
            await asyncio.sleep(0.25)

            # Nothing reached AP yet!
            assert forwarded_checks == []
            assert goals == []
            assert exits == []
            assert pays == []
            assert sw.save_guard_status()["state"] == "held"
            assert sw.save_guard_status()["held_live_checks"] == 1

            # Confirm -> snapshot + buffered live telemetry all flush.
            assert await sw.confirm_pending_snapshot() is True
            assert sw.save_guard_status()["state"] == "ok"
            assert len(forwarded_checks) == 2
            assert goals == [True]
            assert exits == [("Cascade", "SandWorldHomeStage")]
            assert pays == [{"Cascade": 5}]
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            await sw.stop()

    asyncio.run(_run())


def test_rejected_save_blocks_live_checks_until_fresh_save_loads(tmp_path: Path):
    """After /reject_snapshot, live checks from the wrong save stay blocked
    until the player backs out and loads a fresh (New Game) save."""
    async def _run():
        bindings = SaveBindingStore(tmp_path / "bindings.json")
        state = BridgeState()
        state.seed = "SEED_NEW"
        state.slot = "Mario"

        forwarded_checks: list[dict] = []
        goals: list[bool] = []
        exits: list[tuple[str, str]] = []
        pays: list[dict[str, int]] = []

        async def on_check(msg):
            forwarded_checks.append(msg)
            return 2001

        async def on_goal():
            goals.append(True)

        async def on_exit(kingdom, dest):
            exits.append((kingdom, dest))

        async def on_pay(totals):
            pays.append(totals)

        sw = SwitchServer(
            "127.0.0.1", 0, state, on_check, on_goal,
            on_kingdom_exit=on_exit,
            on_pay_snapshot=on_pay,
            resolve_entry_to_loc_id=_make_resolver({
                ("WaterfallWorldHomeStage", "MoonA"): 1001,
            }),
            get_already_checked_loc_ids=lambda: set(),
            is_goal_finished=lambda: False,
            save_bindings=bindings,
        )
        _, port = await _start_local_server(sw)

        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        try:
            writer.write(protocol.encode(HelloMsg(mod_ver="0.1.0", smo_ver="1.4.0", device_id="SwitchB")))
            await writer.drain()
            await _drain_messages(reader, timeout=0.2)

            # Wrong save loads -> HELD.
            for m in _snapshot_msgs([{"object_id": "MoonA", "shine_uid": 100}], save_slot=0):
                writer.write(protocol.encode(m))
            await writer.drain()
            await _drain_messages(reader, timeout=0.2)
            assert sw.save_guard_status()["state"] == "held"

            # Operator rejects the save -> REJECTED.
            assert sw.reject_pending_snapshot() is True
            assert sw.save_guard_status()["state"] == "rejected"

            # Live telemetry from the rejected save is dropped.
            writer.write(protocol.encode(CheckMsg(
                kind="moon", stage_name="CapWorldHomeStage",
                object_id="MoonAccidental", shine_uid=55,
            )))
            writer.write(protocol.encode(GoalMsg()))
            writer.write(protocol.encode(KingdomExitMsg(kingdom="Cap", dest_stage="WaterfallWorldHomeStage")))
            writer.write(protocol.encode(PaySnapshotMsg(entries=[
                PaySnapshotEntry(kingdom="Cascade", pay=3),
            ])))
            await writer.drain()
            await asyncio.sleep(0.2)
            assert forwarded_checks == []
            assert goals == []
            assert exits == []
            assert pays == []

            # Player clicks New Game -> empty snapshot auto-confirms, binds to
            # SEED_NEW, and re-enables live check reporting.
            for m in _snapshot_msgs([], save_slot=0):
                writer.write(protocol.encode(m))
            await writer.drain()
            reply = await _drain_messages(reader, timeout=0.25)

            assert sw.save_guard_status()["state"] == "ok"
            cappy_msgs = [m for m in reply if m.get("t") == "cappy"]
            assert any("Save verified" in m.get("text", "") for m in cappy_msgs)
            bound = bindings.get("SwitchB", 0)
            assert bound is not None and bound.seed == "SEED_NEW"

            # Subsequent live check flows normally!
            writer.write(protocol.encode(CheckMsg(
                kind="moon", stage_name="CapWorldHomeStage",
                object_id="MoonFresh", shine_uid=56,
            )))
            await writer.drain()
            await asyncio.sleep(0.2)
            assert len(forwarded_checks) == 1
            assert forwarded_checks[0]["object_id"] == "MoonFresh"
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            await sw.stop()

    asyncio.run(_run())


def test_unbind_active_save_clears_binding(tmp_path: Path):
    async def _run():
        bindings = SaveBindingStore(tmp_path / "bindings.json")
        bindings.bind("SwitchC", 0, "SEED_OLD", "Mario", "fp", 5)

        state = BridgeState()
        state.seed = "SEED_NEW"
        state.slot = "Mario"

        async def on_check(msg):
            return None

        async def on_goal():
            pass

        sw = SwitchServer(
            "127.0.0.1", 0, state, on_check, on_goal,
            save_bindings=bindings,
        )
        _, port = await _start_local_server(sw)

        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        try:
            writer.write(protocol.encode(HelloMsg(mod_ver="0.1.0", smo_ver="1.4.0", device_id="SwitchC")))
            await writer.drain()
            await _drain_messages(reader, timeout=0.2)

            assert sw.unbind_active_save() is True
            assert bindings.get("SwitchC", 0) is None
            assert sw.unbind_active_save() is False
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            await sw.stop()

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# The guard decides before anything buffered or already loaded reaches AP
# ---------------------------------------------------------------------------


class _Rig:
    """A SwitchServer on a real socket, recording what it would send to AP."""

    LOC_IDS = {"MoonA": 1001, "MoonLive": 1002}

    def __init__(self, path: Path, seed: str, checked: set[int] = frozenset()) -> None:
        self.ap_ready = True
        self.sent: list = []
        self.checked = set(checked)
        self.bindings = SaveBindingStore(path / "bindings.json")
        self.state = BridgeState()
        self.state.seed, self.state.slot = seed, "Mario"
        self.sw = SwitchServer(
            "127.0.0.1", 0, self.state, self._on_check, self._on_goal,
            on_kingdom_exit=self._on_exit,
            on_pay_snapshot=self._on_pay,
            is_ap_ready=lambda: self.ap_ready,
            resolve_entry_to_loc_id=lambda e: self.LOC_IDS.get(e.get("object_id")),
            get_already_checked_loc_ids=lambda: set(self.checked),
            is_goal_finished=lambda: False,
            save_bindings=self.bindings,
        )

    async def _on_check(self, msg):
        self.sent.append(msg["object_id"])
        return self.LOC_IDS.get(msg["object_id"])

    async def _on_goal(self):
        self.sent.append("goal")

    async def _on_exit(self, kingdom, dest):
        self.sent.append(f"exit {kingdom}")

    async def _on_pay(self, totals):
        self.state.apply_pay_snapshot(totals)

    def guard(self) -> str:
        return self.sw.save_guard_status()["state"]

    @asynccontextmanager
    async def switch(self, device_id: str):
        """Connect a Switch. Yields a function that sends messages from it."""
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)

        async def send(*msgs):
            for m in msgs:
                writer.write(protocol.encode(m))
            await writer.drain()
            await _drain_messages(reader, timeout=0.1)

        try:
            await send(HelloMsg(mod_ver="0.1.0", smo_ver="1.4.0", device_id=device_id))
            yield send
        finally:
            writer.close()

    @asynccontextmanager
    async def running(self):
        _, self.port = await _start_local_server(self.sw)
        try:
            yield self
        finally:
            await self.sw.stop()


_SAVE = _snapshot_msgs([{"object_id": "MoonA", "shine_uid": 100}])
_LIVE_CHECK = CheckMsg(
    kind="moon", stage_name="WaterfallWorldHomeStage", object_id="MoonLive", shine_uid=101,
)
_EXIT = KingdomExitMsg(kingdom="Cascade", dest_stage="SandWorldHomeStage")


def _pay(amount: int) -> PaySnapshotMsg:
    return PaySnapshotMsg(entries=[PaySnapshotEntry(kingdom="Cascade", pay=amount)])


@pytest.mark.parametrize("bound_seed,state,sent", [
    ("SEED_A", "held", []),
    ("SEED_B", "ok", ["MoonA", "MoonLive", "goal", "exit Cascade"]),
])
def test_telemetry_from_before_ap_connects_waits_for_the_guard(
    tmp_path: Path, bound_seed, state, sent,
):
    async def _run():
        rig = _Rig(tmp_path, "SEED_B", checked={1001})
        rig.bindings.bind("SwitchA", 0, bound_seed, "Mario", "fp", 1)
        rig.ap_ready = False
        async with rig.running(), rig.switch("SwitchA") as send:
            await send(*_SAVE, _LIVE_CHECK, GoalMsg(), _EXIT)
            assert rig.sent == []

            rig.ap_ready = True
            await rig.sw.drain_pending_snapshot()
            assert rig.guard() == state
            assert rig.sent == sent
            if state == "held":
                assert await rig.sw.confirm_pending_snapshot() is True
                assert rig.sent == ["MoonA", "MoonLive", "goal", "exit Cascade"]

    asyncio.run(_run())


def test_buffered_checks_wait_for_a_late_snapshot(tmp_path: Path):
    """AP connects before the mod could send its first snapshot."""
    async def _run():
        rig = _Rig(tmp_path, "SEED_B", checked={1001})
        rig.bindings.bind("SwitchA", 0, "SEED_A", "Mario", "fp", 1)
        rig.ap_ready = False
        async with rig.running(), rig.switch("SwitchA") as send:
            await send(_LIVE_CHECK)
            rig.ap_ready = True
            await rig.sw.drain_pending_snapshot()
            assert rig.sent == []

            await send(*_SAVE)
            assert rig.guard() == "held"
            assert rig.sent == []
            assert rig.sw.save_guard_status()["held_live_checks"] == 1

    asyncio.run(_run())


def test_ready_ap_waits_for_the_first_snapshot(tmp_path: Path):
    async def _run():
        rig = _Rig(tmp_path, "SEED_B", checked={1001})
        rig.bindings.bind("SwitchA", 0, "SEED_A", "Mario", "fp", 1)
        async with rig.running(), rig.switch("SwitchA") as send:
            await send(_LIVE_CHECK, GoalMsg(), _EXIT, _pay(3))
            assert rig.sent == []
            assert rig.state.get_pay_shine_num() is None

            await send(*_SAVE)
            assert rig.guard() == "held"
            assert rig.sent == []
            assert await rig.sw.confirm_pending_snapshot() is True
            assert rig.sent == ["MoonA", "MoonLive", "goal", "exit Cascade"]
            assert rig.state.get_pay_shine_num() == {"Cascade": 3}

    asyncio.run(_run())


def test_switch_promoted_mid_snapshot_keeps_its_save_slot(tmp_path: Path):
    async def _run():
        rig = _Rig(tmp_path, "SEED_B", checked={1001})
        rig.bindings.bind("SwitchB", 0, "SEED_A", "Mario", "fp", 1)
        async with rig.running(), rig.switch("SwitchA") as send_a:
            await send_a(*_snapshot_msgs([]))
            async with rig.switch("SwitchB") as send_b:
                await send_b(*_SAVE[:-1])
                assert await rig.sw.set_active("SwitchB")
                await send_b(_LIVE_CHECK, _SAVE[-1])
                assert rig.sw.save_guard_status()["reason"] == "seed_mismatch"
                assert rig.sent == []

    asyncio.run(_run())


def test_checks_buffered_during_an_ap_outage_are_sent_after_it(tmp_path: Path):
    async def _run():
        rig = _Rig(tmp_path, "SEED_A", checked={1001})
        async with rig.running(), rig.switch("SwitchA") as send:
            await send(*_SAVE)
            rig.sent.clear()
            rig.ap_ready = False
            await send(_LIVE_CHECK)
            assert rig.sent == []
            rig.ap_ready = True
            await rig.sw.drain_pending_snapshot()
            assert rig.sent == ["MoonLive"]

    asyncio.run(_run())


def test_seed_change_checks_the_loaded_save_again(tmp_path: Path):
    """The mod sends its snapshot once, so the server has to remember it."""
    async def _run():
        rig = _Rig(tmp_path, "SEED_A", checked={1001})
        async with rig.running(), rig.switch("SwitchA") as send:
            await send(*_SAVE, _pay(3))
            assert rig.guard() == "ok"
            rig.sent.clear()

            # What the Connected handler does on a seed change.
            rig.state.clear_received()
            rig.state.seed = "SEED_B"
            rig.sw.reset_save_guard_for_seed_change()
            await send(_LIVE_CHECK)  # lands before the end of Connected
            assert rig.sent == []
            await rig.sw.drain_pending_snapshot()
            assert rig.sw.save_guard_status()["reason"] == "seed_mismatch"
            assert rig.sent == []
            assert rig.state.get_pay_shine_num() is None

            # Back on the right seed, the same save is accepted. The moon
            # collected in between belongs to it.
            rig.checked = {1001, 1002}
            rig.state.seed = "SEED_A"
            rig.sw.reset_save_guard_for_seed_change()
            await rig.sw.drain_pending_snapshot()
            assert rig.guard() == "ok"
            assert rig.sent == ["MoonA", "MoonLive"]
            assert rig.state.get_pay_shine_num() == {"Cascade": 3}

    asyncio.run(_run())


@pytest.mark.parametrize("bound_seed,state,pay", [
    ("SEED_OLD", "held", None),
    ("SEED_A", "ok", {"Cascade": 7}),
])
def test_promoted_switch_goes_through_the_guard(
    tmp_path: Path, bound_seed, state, pay,
):
    async def _run():
        rig = _Rig(tmp_path, "SEED_A", checked={1001, 1002})
        rig.bindings.bind("SwitchB", 0, bound_seed, "Mario", "fp", 1)
        async with rig.running(), rig.switch("SwitchA") as send_a:
            await send_a(*_snapshot_msgs([]), _pay(3))
            assert rig.guard() == "ok"
            async with rig.switch("SwitchB") as send_b:
                await send_b(*_SAVE, _pay(7))  # inactive: nothing is forwarded
                assert rig.sent == []
                assert rig.state.get_pay_shine_num() == {"Cascade": 3}

                assert await rig.sw.set_active("SwitchB") is True
                assert rig.guard() == state
                assert rig.state.get_pay_shine_num() == pay
                rig.sent.clear()
                await send_b(_LIVE_CHECK)
                assert rig.sent == ([] if state == "held" else ["MoonLive"])

                # A held save on B does not follow the user back to A.
                assert await rig.sw.set_active("SwitchA") is True
                assert rig.guard() == "ok"

    asyncio.run(_run())


def test_reported_goals_are_remembered_per_seed_and_slot(tmp_path: Path):
    path = tmp_path / "save_bindings.json"
    store = SaveBindingStore(path)
    store.bind("Ryujinx", 0, "SEED_A", "Mario", "fp", 1)
    store.mark_goal_reported("SEED_A", "Mario")
    store.mark_goal_reported("", "Mario")  # AP has not named the seed yet

    reloaded = SaveBindingStore(path)
    assert reloaded.is_goal_reported("SEED_A", "Mario") is True
    assert reloaded.is_goal_reported("SEED_A", "Luigi") is False
    assert reloaded.is_goal_reported("SEED_B", "Mario") is False
    assert reloaded.is_goal_reported("", "Mario") is False
    assert reloaded.get("Ryujinx", 0) is not None
