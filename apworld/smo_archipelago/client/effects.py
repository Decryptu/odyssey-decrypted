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
import uuid
from collections import deque
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from .energy_store import EnergyStore, PendingEnergy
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

# The game's coin counter stops here.
MAX_COINS = 9999

OnDone = Callable[[int], Awaitable[None]]


class EffectManager:
    def __init__(self, ctx: "SMOContext"):
        self._ctx = ctx
        self.ring_link = False
        self.energy_link = False
        # Unique per client run, so we can ignore our own RingLink bounces.
        self.ring_source = time.time_ns() & 0x7FFFFFFF
        self._seq = int(time.time()) & 0x3FFFFFFF
        # Set by main(). Without it, unsettled energy is only kept in memory.
        self.energy_store: EnergyStore | None = None
        self.reset()

    def reset(self) -> None:
        """Forget all per-slot state. Called when the seed or slot changes."""
        # Received items before this index have been applied. None until the
        # server tells us, and nothing is applied before then.
        self.applied_index: int | None = None
        self._in_flight: tuple[EffectMsg, int | None, OnDone | None] | None = None
        self._extras: deque[tuple[str, int, OnDone | None]] = deque()
        self._pending_ring = 0
        self._energy = PendingEnergy()
        self._energy_slot: str | None = None
        # False from a (re)connect until the server's marker has been read.
        self._energy_synced = False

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
        keys = [self._storage_key]
        if self.energy_link:
            self._load_energy()
            self._energy_synced = False
            ctx.set_notify(self.energy_key)
            keys.append(self._marker_key)
        await ctx.send_msgs([{"cmd": "Get", "keys": keys}])

    async def on_package(self, cmd: str, args: dict[str, Any]) -> None:
        if cmd == "Retrieved":
            keys = args.get("keys") or {}
            if self.energy_link and not self._energy_synced and self._marker_key in keys:
                await self._sync_energy(keys[self._marker_key] or {})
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
        elif cmd != "SetReply":
            return
        elif self._energy.batch_id and args.get("smo_deposit") == self._energy.batch_id:
            await self._batch_arrived()
        elif self._energy.withdraw_id and args.get("smo_withdraw") == self._energy.withdraw_id:
            taken = int(args.get("original_value") or 0) - int(args.get("value") or 0)
            coins, rest = divmod(max(0, taken), ENERGY_PER_COIN)
            self._finish_withdrawal(coins)
            if rest:
                await self._add_energy(rest)
            if not coins:
                self._ctx.output("EnergyLink: not enough energy for a coin.")
            await self.pump()

    # Energy the server may or may not have. The server runs the commands of one
    # message together, so every change to the pool travels with a marker holding
    # its id. After a reconnect the marker says whether the change arrived.

    @property
    def _marker_key(self) -> str:
        return f"smo_energy_{self._ctx.team}_{self._ctx.slot}"

    def _load_energy(self) -> None:
        key = f"{self._ctx.state.seed}::{self._ctx.team}::{self._ctx.slot}"
        if self.energy_store is None or key == self._energy_slot:
            return
        self._energy_slot = key
        self._energy = self.energy_store.load(key)
        # The client closed before Mario got these coins. Put them back.
        self._energy.owed += self._energy.undelivered * ENERGY_PER_COIN
        self._energy.undelivered = 0
        self._save_energy()

    def _save_energy(self) -> None:
        if self.energy_store is not None and self._energy_slot is not None:
            self.energy_store.save(self._energy_slot, self._energy)

    async def _add_energy(self, joules: int) -> None:
        self._energy.owed += joules
        self._save_energy()
        await self._flush_energy()

    async def _flush_energy(self) -> None:
        """Send owed energy, one batch at a time."""
        energy = self._energy
        if (not energy.owed or energy.batch_id or not self._energy_synced
                or not self._ctx.can_send_to_ap()):
            return
        energy.batch, energy.owed = energy.owed, 0
        energy.batch_id = uuid.uuid4().hex
        self._save_energy()
        await self._send_batch()

    async def _send_batch(self) -> None:
        await self._ctx.send_msgs([{
            "cmd": "Set", "key": self.energy_key, "default": 0, "want_reply": False,
            "operations": [{"operation": "add", "value": self._energy.batch}],
        }, {
            "cmd": "Set", "key": self._marker_key, "default": {}, "want_reply": True,
            "smo_deposit": self._energy.batch_id,
            "operations": [{"operation": "update",
                            "value": {"deposit": self._energy.batch_id}}],
        }])

    async def _batch_arrived(self) -> None:
        self._energy.batch, self._energy.batch_id = 0, ""
        self._save_energy()
        await self._flush_energy()

    async def _sync_energy(self, marker: dict[str, str]) -> None:
        """Settle what the last connection left open."""
        self._energy_synced = True
        energy = self._energy
        if energy.batch_id and marker.get("deposit") != energy.batch_id:
            await self._send_batch()
        elif energy.batch_id:
            await self._batch_arrived()
        else:
            await self._flush_energy()
        if energy.withdraw_id:
            if marker.get("withdraw") == energy.withdraw_id:
                # Only the reply was lost, so go by what the pool last held.
                self._finish_withdrawal(energy.withdraw_coins)
            else:
                self._finish_withdrawal(0)
                self._ctx.output("EnergyLink: the withdrawal did not reach the "
                                 "server. Nothing was taken, so try again.")

    def _finish_withdrawal(self, coins: int) -> None:
        self._energy.withdraw_id, self._energy.withdraw_coins = "", 0
        self._energy.undelivered += coins
        self._save_energy()
        if coins:
            self._queue_withdrawn(coins)

    async def _save_progress(self) -> None:
        await self._ctx.send_msgs([{
            "cmd": "Set", "key": self._storage_key, "default": 0, "want_reply": False,
            "operations": [{"operation": "max", "value": self.applied_index}],
        }])

    def _queue_withdrawn(self, coins: int) -> None:
        async def done(applied: int) -> None:
            # Put back what didn't fit in the coin counter.
            self._energy.undelivered = max(0, self._energy.undelivered - coins)
            await self._add_energy(max(0, coins - applied) * ENERGY_PER_COIN)
            self._ctx.output(f"EnergyLink: withdrew {applied} coins.")
        self._extras.append(("coins", coins, done))

    # ---- commands ----

    async def deposit(self, coins: int) -> None:
        async def done(applied: int) -> None:
            taken = max(0, -applied)
            if taken:
                await self._add_energy(taken * ENERGY_PER_COIN)
            later = "" if self._ctx.can_send_to_ap() else (
                " They reach the pool once Archipelago is connected again.")
            self._ctx.output(f"EnergyLink: deposited {taken} coins.{later}")
        self._extras.append(("coins", -coins, done))
        await self.pump()

    async def withdraw(self, coins: int) -> None:
        if self._energy.withdraw_id or not self._energy_synced:
            self._ctx.output("EnergyLink: still waiting for the server. Try again "
                             "in a moment, or reconnect if this keeps happening.")
            return
        # Unique across clients: every client watching the pool sees the reply.
        self._energy.withdraw_id = uuid.uuid4().hex
        self._energy.withdraw_coins = min(coins, max(0, self.stored_coins()))
        self._save_energy()
        await self._ctx.send_msgs([{
            "cmd": "Set", "key": self.energy_key, "default": 0, "want_reply": True,
            "smo_withdraw": self._energy.withdraw_id,
            "operations": [
                {"operation": "add", "value": -coins * ENERGY_PER_COIN},
                {"operation": "max", "value": 0},
            ],
        }, {
            "cmd": "Set", "key": self._marker_key, "default": {}, "want_reply": False,
            "operations": [{"operation": "update",
                            "value": {"withdraw": self._energy.withdraw_id}}],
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
