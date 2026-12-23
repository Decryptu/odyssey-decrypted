"""Client side of the filler effects, coin links, goals, passes and shop checks."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


def _find_archipelago() -> Path | None:
    for parent in Path(__file__).resolve().parents:
        cand = parent / "vendor" / "Archipelago"
        if (cand / "CommonClient.py").exists():
            return cand
        worktrees = parent.parent
        if worktrees.name == "worktrees":
            main_cand = worktrees.parent.parent / "vendor" / "Archipelago"
            if (main_cand / "CommonClient.py").exists():
                return main_cand
    return None


_AP = _find_archipelago()
if _AP is not None and str(_AP) not in sys.path:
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

from client.context import SMOClientCommandProcessor, SMOContext  # noqa: E402
from client.datapackage import DataPackage  # noqa: E402
from client.effects import ENERGY_PER_COIN  # noqa: E402
from client.maps import CaptureMap, ShineMap  # noqa: E402
from client.protocol import EffectMsg, ItemRef, SeedRulesMsg  # noqa: E402
from client.shop_checks import SHOP_ITEM_TO_LOCATION  # noqa: E402
from client.state import BridgeState, ItemEvent  # noqa: E402

DATA = Path(__file__).resolve().parents[1] / "data"


class FakeSwitch:
    """Records what the context sends. `guard` mimics the stale-save guard."""

    def __init__(self):
        self.effects: list[EffectMsg] = []
        self.rules: list[SeedRulesMsg] = []
        self.guard = "ok"

    def is_connected(self):
        return True

    def save_guard_status(self):
        return {"state": self.guard}

    async def send_effect(self, msg):
        self.effects.append(msg)

    async def push_seed_rules(self, msg):
        self.rules.append(msg)


def _ctx(*item_names: str):
    ctx = SMOContext(
        server_address=None, password=None, state=BridgeState(), datapackage=DataPackage(),
        shine_map=ShineMap(), capture_map=CaptureMap(), display_enabled=False,
    )
    sent: list[dict] = []

    async def send_msgs(msgs):
        sent.extend(msgs)

    ctx.send_msgs = send_msgs
    ctx.switch = FakeSwitch()
    ctx.team, ctx.slot = 0, 1
    ctx.server = SimpleNamespace(socket=SimpleNamespace(open=True, closed=False))
    ctx.state.set_ap_conn("ready")
    ctx.state.apply_pay_snapshot({"Cap": 0})
    _receive(ctx, *item_names)
    return ctx, sent


def _receive(ctx, *names: str) -> None:
    for name in names:
        ctx.state.add_received_item(ItemEvent(item=ItemRef(kind="other", name=name), sender="P"))


async def _retrieved(ctx, value):
    await ctx.effects.on_package("Retrieved", {"keys": {"smo_effects_0_1": value}})


def _sets(sent, key):
    return [m for m in sent if m["cmd"] == "Set" and m["key"] == key]


@pytest.mark.asyncio
async def test_effects_wait_for_stored_progress_and_run_one_at_a_time():
    ctx, sent = _ctx("50 Coins", "Sand Kingdom Power Moon", "Damage Trap")
    await ctx.effects.pump()
    assert ctx.switch.effects == []  # progress unknown: could be a repeat

    await _retrieved(ctx, None)
    assert [(e.kind, e.amount) for e in ctx.switch.effects] == [("coins", 50)]

    await ctx.effects.on_effect_done(ctx.switch.effects[0].seq, 50)
    assert [e.kind for e in ctx.switch.effects] == ["coins", "damage"]
    await ctx.effects.on_effect_done(ctx.switch.effects[1].seq, 1)
    assert len(ctx.switch.effects) == 2
    values = [m["operations"][0]["value"] for m in _sets(sent, "smo_effects_0_1")]
    assert values == [1, 3]


@pytest.mark.asyncio
async def test_applied_effects_are_not_repeated_after_a_client_restart():
    ctx, _ = _ctx("50 Coins", "Cappy Trap", "100 Coins")
    await _retrieved(ctx, 2)
    assert [(e.kind, e.amount) for e in ctx.switch.effects] == [("coins", 100)]


@pytest.mark.asyncio
async def test_unacknowledged_effect_is_resent_with_the_same_seq():
    ctx, _ = _ctx("50 Coins")
    await _retrieved(ctx, 0)
    await ctx.effects.on_switch_ready()
    first, second = ctx.switch.effects
    assert first == second


@pytest.mark.asyncio
@pytest.mark.parametrize("guard", ["held", "rejected"])
async def test_nothing_is_applied_to_an_unconfirmed_save(guard):
    ctx, _ = _ctx("50 Coins")
    ctx.switch.guard = guard
    await _retrieved(ctx, 0)
    assert ctx.switch.effects == []


@pytest.mark.asyncio
async def test_ring_link_shares_both_ways_and_ignores_its_own_bounce():
    ctx, sent = _ctx()
    await ctx.effects.on_connected({"ring_link": 1, "filler_traps": 0})
    assert "RingLink" in ctx.tags
    assert any(m["cmd"] == "ConnectUpdate" and "RingLink" in m["tags"] for m in sent)

    await ctx.effects.on_coin_delta(-10)
    bounce = next(m for m in sent if m["cmd"] == "Bounce")
    assert bounce["tags"] == ["RingLink"] and bounce["data"]["amount"] == -10

    await ctx.effects.on_package("Bounced", bounce)
    assert ctx.switch.effects == []
    other = {"tags": ["RingLink"], "data": {"source": 1, "amount": 25, "time": 0}}
    await ctx.effects.on_package("Bounced", other)
    # Two more arrive while the first is in flight and are merged.
    await ctx.effects.on_package("Bounced", other)
    await ctx.effects.on_package("Bounced", other)
    await ctx.effects.on_effect_done(ctx.switch.effects[0].seq, 25)
    assert [e.amount for e in ctx.switch.effects] == [25, 50]


@pytest.mark.asyncio
async def test_ring_link_off_sends_and_applies_nothing():
    ctx, sent = _ctx()
    await ctx.effects.on_connected({"filler_traps": 0})
    await ctx.effects.on_coin_delta(5)
    await ctx.effects.on_package(
        "Bounced", {"tags": ["RingLink"], "data": {"source": 1, "amount": 25}})
    assert ctx.switch.effects == []
    assert not [m for m in sent if m["cmd"] in ("Bounce", "ConnectUpdate")]


@pytest.mark.asyncio
async def test_energy_deposit_credits_only_the_coins_mario_had():
    ctx, sent = _ctx()
    ctx.effects.energy_link = True
    await ctx.effects.deposit(500)
    assert ctx.switch.effects[0].amount == -500
    assert not _sets(sent, "EnergyLink0")
    await ctx.effects.on_effect_done(ctx.switch.effects[0].seq, -120)
    assert _sets(sent, "EnergyLink0")[0]["operations"][0]["value"] == 120 * ENERGY_PER_COIN


@pytest.mark.asyncio
async def test_energy_withdraw_uses_what_the_pool_gave_and_refunds_the_rest():
    ctx, sent = _ctx()
    ctx.effects.energy_link = True
    await ctx.effects.withdraw(100)
    request = _sets(sent, "EnergyLink0")[0]
    # The pool only held 40.5 coins' worth.
    await ctx.effects.on_package("SetReply", {
        **request, "original_value": int(40.5 * ENERGY_PER_COIN), "value": 0})
    assert ctx.switch.effects[0].amount == 40
    # Mario's counter only had room for 30.
    await ctx.effects.on_effect_done(ctx.switch.effects[0].seq, 30)
    refunds = [m["operations"][0]["value"] for m in _sets(sent, "EnergyLink0")[1:]]
    assert refunds == [ENERGY_PER_COIN // 2, 10 * ENERGY_PER_COIN]
    # Another client's change to the pool is not ours.
    await ctx.effects.on_package("SetReply", {"original_value": 10**12, "value": 0})
    assert len(ctx.switch.effects) == 1


def _drop_connection(ctx, sent):
    """Lose the AP socket the way CommonClient does: the slot is cleared and
    send_msgs discards everything until the next Connected."""
    online = ctx.send_msgs

    async def send_msgs(msgs):
        if ctx.slot is not None:
            await online(msgs)

    ctx.send_msgs = send_msgs
    ctx.slot = None
    sent.clear()


@pytest.mark.asyncio
async def test_energy_deposited_during_an_outage_reaches_the_pool_on_reconnect():
    ctx, sent = _ctx()
    ctx.effects.energy_link = True
    await ctx.effects.deposit(100)
    _drop_connection(ctx, sent)
    await ctx.effects.on_effect_done(ctx.switch.effects[0].seq, -100)
    assert not _sets(sent, "EnergyLink0")

    ctx.slot = 1
    await ctx.effects.on_connected({"energy_link": 1, "filler_traps": 0})
    await ctx.effects.on_connected({"energy_link": 1, "filler_traps": 0})
    values = [m["operations"][0]["value"] for m in _sets(sent, "EnergyLink0")]
    assert values == [100 * ENERGY_PER_COIN]  # once, not once per reconnect


@pytest.mark.asyncio
async def test_energy_deposited_while_the_socket_is_closing_is_kept():
    ctx, sent = _ctx()
    ctx.effects.energy_link = True
    await ctx.effects.deposit(100)
    ctx.server.socket.open = False  # the slot is only cleared once it has closed
    await ctx.effects.on_effect_done(ctx.switch.effects[0].seq, -100)
    assert not _sets(sent, "EnergyLink0")

    ctx.server.socket.open = True
    await ctx.effects.on_connected({"energy_link": 1, "filler_traps": 0})
    values = [m["operations"][0]["value"] for m in _sets(sent, "EnergyLink0")]
    assert values == [100 * ENERGY_PER_COIN]


@pytest.mark.asyncio
async def test_progress_made_during_an_outage_is_saved_on_reconnect():
    ctx, sent = _ctx("Damage Trap")
    await _retrieved(ctx, 0)
    _drop_connection(ctx, sent)
    await ctx.effects.on_effect_done(ctx.switch.effects[0].seq, 1)
    assert sent == []

    ctx.slot = 1
    await _retrieved(ctx, 0)
    assert [m["operations"][0]["value"] for m in _sets(sent, "smo_effects_0_1")] == [1]
    assert len(ctx.switch.effects) == 1


@pytest.mark.asyncio
async def test_energy_commands_are_refused_while_disconnected():
    ctx, _ = _ctx()
    ctx.effects.energy_link = True
    commands = SMOClientCommandProcessor(ctx)
    lines: list[str] = []
    commands.output = lines.append
    assert commands._parse_coins("100") == 100
    ctx.slot = None
    assert commands._parse_coins("100") is None
    assert lines == ["(not connected to Archipelago)"]


@pytest.mark.asyncio
async def test_seed_rules_carry_owned_passes_and_goal_thresholds():
    ctx, _ = _ctx("Bowser's Kingdom Pass", "Lake Kingdom Pass", "50 Coins")
    ctx._slot_data = {"kingdom_order": 2, "dark_side_moons": 120, "darker_side_moons": 200,
                      "shop_checks": 1}
    ctx._goal_option = 2
    await ctx._push_seed_rules()
    rules = ctx.switch.rules[0]
    assert rules.passes == ["Bowser", "Lake"]
    assert (rules.kingdom_order, rules.dark_side_moons, rules.darker_side_moons) == (2, 120, 0)
    assert rules.shop_checks and not rules.coin_link

    ctx._goal_option = 0  # thresholds stay vanilla for the other goals
    await ctx._push_seed_rules()
    assert ctx.switch.rules[1].dark_side_moons == 0
    assert ctx.switch.rules[1].kaizo_mode == 0  # seed made before the option existed

    ctx._slot_data = {"kaizo_mode": 3, "kaizo_seed": 1234}
    await ctx._push_seed_rules()
    assert (ctx.switch.rules[2].kaizo_mode, ctx.switch.rules[2].kaizo_seed) == (3, 1234)


@pytest.mark.asyncio
@pytest.mark.parametrize("goal,reported", [(None, True), (0, True), (2, False), (3, False), (4, False)])
async def test_credits_only_finish_goals_that_end_there(goal, reported):
    ctx, _ = _ctx()
    ctx._goal_option = goal
    await ctx.report_credits()
    assert ctx._goal_reported is reported


@pytest.mark.asyncio
async def test_moon_hunt_is_won_by_received_moons():
    ctx, _ = _ctx()
    ctx._goal_option, ctx._moon_hunt_moons = 4, 4
    ctx._push_outstanding_to_switch = _noop
    names = {1: "Sand Kingdom Power Moon", 2: "Sand Kingdom Multi-Moon"}
    ctx.dp.item_id_to_name.update(names)
    ctx.dp.classify_item = lambda n: _Moon(n)

    async def give(index, item):
        await ctx._process_received_items(
            {"index": index, "items": [{"item": item, "player": 2, "location": 5, "flags": 1}]})
    ctx.switch.send_item = _noop
    await give(0, 2)
    assert not ctx._goal_reported
    await give(1, 1)
    assert ctx._goal_reported


class _Moon:
    def __init__(self, name):
        self.ref = ItemRef(kind="moon", kingdom="Sand", shine_id=name.split(" Kingdom ")[1], name=name)

    def to_ref(self):
        return self.ref


async def _noop(*_args, **_kwargs):
    return None


def test_shop_table_matches_the_apworld_locations():
    locations = json.loads((DATA / "locations.json").read_text(encoding="utf-8"))
    shop = {l["name"] for l in locations if "Shop" in l.get("category", [])}
    assert set(SHOP_ITEM_TO_LOCATION.values()) == shop
    assert len(SHOP_ITEM_TO_LOCATION) == len(shop) == 80


@pytest.mark.asyncio
async def test_shop_purchase_becomes_a_check_only_when_enabled():
    ctx, sent = _ctx()
    ctx.dp.location_name_to_id["Shop: Sombrero"] = 77

    async def buy(kind, name):
        return await ctx.report_check(kind="shop", stage_name=kind, object_id=name)
    assert await buy("cap", "MarioPoncho") is None
    ctx._slot_data = {"shop_checks": 1}
    assert await buy("cap", "Mario") is None  # default cap
    assert await buy("cap", "MarioPoncho") == 77
    assert [m["locations"] for m in sent if m["cmd"] == "LocationChecks"] == [[77]]
