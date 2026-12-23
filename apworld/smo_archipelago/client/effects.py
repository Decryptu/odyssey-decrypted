"""Filler and trap effects, RingLink and EnergyLink.

Everything here ends as an EffectMsg to the Switch: give or take coins, a
Life-Up Heart, or a trap. The mod applies one effect at a time during live
gameplay and answers with EffectDoneMsg, so only one is in flight and it is
resent after a reconnect.

How far through the received items we are is kept in the AP server's data
storage. That makes it follow the seed and slot, so restarting the client or
moving to another PC doesn't pay out old coins or fire old traps again.
"""

from __future__ import annotations

import logging
import time
from collections import deque
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from .protocol import EffectMsg

if TYPE_CHECKING:  # pragma: no cover
    from .context import SMOContext

log = logging.getLogger(__name__)

# AP item name -> (effect kind, amount).
ITEM_EFFECTS: dict[str, tuple[str, int]] = {
    "Coin": ("coins", 1),
    "50 Coins": ("coins", 50),
    "100 Coins": ("coins", 100),
    "Life-Up Heart": ("life_up", 0),
    "Damage Trap": ("damage", 1),
    "Cappy Trap": ("cappy", 15),
    "Checkpoint Trap": ("checkpoint", 0),
}

# EnergyLink is counted in joules across every game that uses it.
ENERGY_PER_COIN = 10_000_000

OnDone = Callable[[int], Awaitable[None]]


class EffectManager:
    def __init__(self, ctx: "SMOContext"):
        self._ctx = ctx
        self.ring_link = False
        self.energy_link = False
        # Unique per client run, so we can ignore our own RingLink bounces.
        self.ring_source = time.time_ns() & 0x7FFFFFFF
        self._seq = int(time.time()) & 0x3FFFFFFF
        self._withdraw_id = 0
        self.reset()

    def reset(self) -> None:
        """Forget all per-slot state. Called when the seed or slot changes."""
        # Received items before this index have been applied. None until the
        # server tells us, and nothing is applied before then.
        self.applied_index: int | None = None
        self._in_flight: tuple[EffectMsg, int | None, OnDone | None] | None = None
        self._extras: deque[tuple[str, int, OnDone | None]] = deque()
        self._pending_ring = 0
        self._withdrawals: dict[int, int] = {}
        # Joules for the EnergyLink pool that the server doesn't have yet.
        self._owed_energy = 0

    # ---- AP side ----

    @property
    def _storage_key(self) -> str:
        return f"smo_effects_{self._ctx.team}_{self._ctx.slot}"

    @property
    def energy_key(self) -> str:
        return f"EnergyLink{self._ctx.team}"

    async def on_connected(self, slot_data: dict[str, Any]) -> None:
        ctx = self._ctx
        self.ring_link = bool(slot_data.get("ring_link", 0))
        self.energy_link = bool(slot_data.get("energy_link", 0))
        tags = set(ctx.tags) - {"RingLink"}
        if self.ring_link:
            tags.add("RingLink")
        if tags != ctx.tags:
            ctx.tags = tags
            await ctx.send_msgs([{"cmd": "ConnectUpdate", "tags": sorted(tags)}])
        if "filler_traps" not in slot_data:
            return  # Seed made before effects existed.
        await ctx.send_msgs([{"cmd": "Get", "keys": [self._storage_key]}])
        if self.energy_link:
            ctx.set_notify(self.energy_key)
            await self._flush_energy()

    async def on_package(self, cmd: str, args: dict[str, Any]) -> None:
        if cmd == "Retrieved":
            keys = args.get("keys") or {}
            if self._storage_key in keys:
                stored = int(keys[self._storage_key] or 0)
                self.applied_index = max(stored, self.applied_index or 0)
                if self.applied_index > stored:
                    # Effects finished while the server was unreachable.
                    await self._save_progress()
                await self.pump()
        elif cmd == "Bounced" and self.ring_link and "RingLink" in (args.get("tags") or []):
            data = args.get("data") or {}
            if data.get("source") == self.ring_source:
                return
            try:
                self._pending_ring += int(data.get("amount") or 0)
            except (TypeError, ValueError):
                log.warning("[ringlink] bad amount in %r", data)
                return
            await self.pump()
        elif cmd == "SetReply" and args.get("smo_withdraw") in self._withdrawals:
            del self._withdrawals[args["smo_withdraw"]]
            taken = int(args.get("original_value") or 0) - int(args.get("value") or 0)
            coins, rest = divmod(max(0, taken), ENERGY_PER_COIN)
            if rest:
                await self._add_energy(rest)
            if not coins:
                self._ctx.output("EnergyLink: not enough energy for a coin.")
                return
            self._queue_withdrawn(coins)
            await self.pump()

    async def _add_energy(self, joules: int) -> None:
        self._owed_energy += joules
        await self._flush_energy()

    async def _flush_energy(self) -> None:
        # send_msgs silently drops everything while disconnected, and Mario has
        # already paid for this energy, so hold it until it can be sent.
        if not self._owed_energy or not self._ctx.can_send_to_ap():
            return
        joules, self._owed_energy = self._owed_energy, 0
        await self._ctx.send_msgs([{
            "cmd": "Set", "key": self.energy_key, "default": 0, "want_reply": False,
            "operations": [{"operation": "add", "value": joules}],
        }])

    async def _save_progress(self) -> None:
        await self._ctx.send_msgs([{
            "cmd": "Set", "key": self._storage_key, "default": 0, "want_reply": False,
            "operations": [{"operation": "max", "value": self.applied_index}],
        }])

    def _queue_withdrawn(self, coins: int) -> None:
        async def done(applied: int) -> None:
            # The coin counter stops at 9999. Put back what didn't fit.
            if applied < coins:
                await self._add_energy((coins - applied) * ENERGY_PER_COIN)
            self._ctx.output(f"EnergyLink: withdrew {applied} coins.")
        self._extras.append(("coins", coins, done))

    # ---- commands ----

    async def deposit(self, coins: int) -> None:
        async def done(applied: int) -> None:
            taken = max(0, -applied)
            if taken:
                await self._add_energy(taken * ENERGY_PER_COIN)
            self._ctx.output(f"EnergyLink: deposited {taken} coins.")
        self._extras.append(("coins", -coins, done))
        await self.pump()

    async def withdraw(self, coins: int) -> None:
        self._withdraw_id += 1
        self._withdrawals[self._withdraw_id] = coins
        await self._ctx.send_msgs([{
            "cmd": "Set", "key": self.energy_key, "default": 0, "want_reply": True,
            "smo_withdraw": self._withdraw_id,
            "operations": [
                {"operation": "add", "value": -coins * ENERGY_PER_COIN},
                {"operation": "max", "value": 0},
            ],
        }])

    def stored_coins(self) -> int:
        return int(self._ctx.stored_data.get(self.energy_key) or 0) // ENERGY_PER_COIN

    # ---- Switch side ----

    def _next(self) -> tuple[str, int, int | None, OnDone | None] | None:
        if self._extras:
            kind, amount, done = self._extras.popleft()
            return kind, amount, None, done
        if self._pending_ring:
            amount, self._pending_ring = self._pending_ring, 0
            return "coins", amount, None, None
        if self.applied_index is None:
            return None
        items = self._ctx.state.all_received_items()
        for index in range(self.applied_index, len(items)):
            effect = ITEM_EFFECTS.get(items[index].item.name or "")
            if effect is not None:
                return effect[0], effect[1], index, None
        return None

    def _can_send(self) -> bool:
        switch = self._ctx.switch
        # No pay snapshot means no save is loaded. A held or rejected save may
        # belong to another seed, so it gets nothing either.
        return (
            switch is not None
            and switch.is_connected()
            and switch.save_guard_status().get("state") == "ok"
            and self._ctx.state.get_pay_shine_num() is not None
        )

    async def pump(self) -> None:
        """Send the next effect if none is in flight."""
        idle = self.applied_index is None and not self._extras and not self._pending_ring
        if self._in_flight is not None or idle or not self._can_send():
            return
        effect = self._next()
        if effect is None:
            return
        kind, amount, index, done = effect
        self._seq += 1
        msg = EffectMsg(seq=self._seq, kind=kind, amount=amount)
        self._in_flight = (msg, index, done)
        await self._ctx.switch.send_effect(msg)

    async def on_switch_ready(self) -> None:
        """A Switch finished its handshake: resend what it may have missed."""
        if self._in_flight is not None:
            await self._ctx.switch.send_effect(self._in_flight[0])
        else:
            await self.pump()

    async def on_effect_done(self, seq: int, amount: int) -> None:
        if self._in_flight is None or self._in_flight[0].seq != seq:
            return
        _, index, done = self._in_flight
        self._in_flight = None
        if index is not None:
            self.applied_index = index + 1
            await self._save_progress()
        if done is not None:
            await done(amount)
        await self.pump()

    async def on_coin_delta(self, delta: int) -> None:
        """Mario gained or lost coins in the game itself."""
        if not self.ring_link or not delta or not self._ctx.is_ap_ready():
            return
        await self._ctx.send_msgs([{
            "cmd": "Bounce", "tags": ["RingLink"],
            "data": {"time": time.time(), "source": self.ring_source, "amount": delta},
        }])
