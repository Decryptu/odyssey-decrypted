# Odyssey Decrypted (Super Mario Odyssey Archipelago)

An Archipelago multiworld randomizer and client for **Super Mario Odyssey (v1.4.0 / v1.4.1)** on emulators (Eden, Ryujinx) and modded Nintendo Switch hardware.

Forked from [mdietz94/smo_archipelago](https://github.com/mdietz94/smo_archipelago) (*Spicy Meatball Overdrive*) and enhanced for **SMO v1.4.0 / v1.4.1** compatibility, Eden emulator support, and a self-hosted player hub.

- **Player Hub & Setup Guide**: [decryptu.github.io/odyssey-decrypted](https://decryptu.github.io/odyssey-decrypted/)
- **YAML Generator**: [decryptu.github.io/odyssey-decrypted/yaml.html](https://decryptu.github.io/odyssey-decrypted/yaml.html)
- **Moon Map**: [decryptu.github.io/odyssey-decrypted/map.html](https://decryptu.github.io/odyssey-decrypted/map.html): every moon on terrain generated from the game's data. Enter your room address and slot to follow your run live, or open a spoiler log.
- **Roadmap**: [ROADMAP.md](ROADMAP.md)

This project provides an in-game module that:

- Detects moons / captures / scenario events on Switch and reports them as AP location checks.
- Receives AP items (moons, captures, kingdoms) and applies them to the live game.
- Enforces capture locks (cannot possess Frog / Yoshi / T-Rex / etc. until the AP item is received).
- Surfaces progress through a tracker tab in SMO Client and an in-game HUD overlay.

> ⚠️ **Status: pre-alpha.** Core gameplay loop works end-to-end (Ryujinx and real Switch), but rough edges remain — see [the open issues](../../issues) before joining a serious multiworld.

**Community:** join the [Discord](https://discord.gg/DQDzYjJdn3) for setup help, multiworld matchmaking, and bug reports.

## Requirements

- **Super Mario Odyssey 1.4.0 or 1.4.1** (both ship byte-identical executables; see [ROADMAP.md](ROADMAP.md))
- **Eden or Ryujinx emulator**, or a **modded Switch (Atmosphere CFW)**
- **Windows or Linux PC** on the same LAN as the Switch
- **Archipelago, Python 3.12, hactool, prod.keys** (for one-time local moon/capture name extraction from your SMO dump; releases bundle prebuilt `subsdk9` + `main.npdm` so no local C++ compiler is required)

See [`docs/first-time-setup.md`](docs/first-time-setup.md) for the full prereq table with install links. Contributors building `switch-mod` from source also need LLVM 19, CMake, Ninja, and MSYS2 mingw64 g++ (or the Nix flake on Linux — [`docs/build-linux.md`](docs/build-linux.md)).

## Installation

1. **Download `odyssey_decrypted.apworld`** from the [Releases page](../../releases).
2. **Drop it into your Archipelago install's `custom_worlds/`** directory.
3. **Open the Archipelago Launcher and click "Odyssey Decrypted Client"** in the Clients list.
4. **Run `/setup`** in the SMO Client command bar. The setup wizard walks you through prereq checks → SMO Base + Update NSP pick → local moon/capture extraction → deploying the prebuilt Switch mod to Eden, Ryujinx, or your Switch SD card. You only need to do this **once per machine** (or again after upgrading to a new Odyssey Decrypted release). Runtime UDP discovery locates your PC automatically on loopback and LAN.
5. **Boot SMO.** The mod loads on game start and dials your PC every couple seconds until SMO Client is listening.
6. **Join a multiworld.** Type the host/port and your slot name into the Connect bar in SMO Client and click *Connect* — exactly like any other Archipelago client.

> ⚠️ **Start a new save for each multiworld seed.** SMO Client binds each save to its `(seed, slot)` and automatically pauses check reporting (including live checks, goals, kingdom exits, and pay snapshots) if a non-fresh save with uncredited progress or a save from a different seed loads. If a wrong save auto-loads, back out to the title screen and start **New Game** (or load the right save) to resume automatically — or use `/confirm_snapshot` to bind and apply it, `/reject_snapshot` to discard it, or `/unbind_save` to clear a stored binding.

Detailed walkthrough: [`docs/first-time-setup.md`](docs/first-time-setup.md).

After setup, joining additional multiworlds is the same as any other Archipelago client — open SMO Client from the Archipelago Launcher and connect to the AP server. No rebuild required when changing host, slot, password, or apworld version.

## How the game plays differently from vanilla SMO

A few behaviors only make sense once you know what the mod is doing. The
short version: **moons and captures aren't yours until AP gives them to
you**, and the in-game UI is your honest indicator of what AP has sent.

### Goal: arrive in the Mushroom Kingdom

The win condition is the same as vanilla SMO's main-story ending —
**defeat Bowser on the Moon Kingdom, complete the spark-pylon escape
sequence, and watch the post-wedding cutscene drop Mario in the
Mushroom Kingdom**. There's no completion Power Moon to collect; the
moment Mario touches down outside Peach's Castle your slot is marked
complete.

The `goal` option offers four other endings:

| Goal | You win when you |
| --- | --- |
| `festival` | finish the New Donk City festival (a shorter game) |
| `dark_side` | beat the boss rush on the Dark Side and get "Arrival at Rabbit Ridge!" |
| `darker_side` | finish the long course on the Darker Side |
| `moon_hunt` | have **received** `moon_hunt_moons` moons, wherever you are |

For `dark_side` and `darker_side`, the moon opens after the total set by
`dark_side_moons` / `darker_side_moons`. As in the normal game, that total
counts moons you have **put into the Odyssey**, so revisit kingdoms and hand
over the moons waiting there. Reaching the credits does not end these runs.

### How do I know it is working?

The earliest in-game signal is **Cappy himself**. Shortly after you
acquire him in the Cap Kingdom intro, Cappy should pop a speech bubble
that reads *"Connected to Archipelago"* — that's the mod confirming the
Switch ↔ SMO Client ↔ AP-server chain is live. From that point on Cappy
will narrate item arrivals from other players (e.g. *"Got Frog from
P3!"*), and will also announce *"Disconnected from Archipelago"* if
SMO Client drops, replaying anything you collected during the gap once
it reconnects.

If you never see the "Connected" bubble after Cappy joins you, check
SMO Client's Tracker tab and the AP-server log — SMO Client isn't
reaching the Switch.

### Your Capture List is the source of truth for what you can capture

Cappy's in-game Capture List (the menu showing every hat-throw target
you've ever met) doubles as your **AP unlock list**. If a creature
appears there, AP has sent you its capture item and you can use it
freely. If it isn't there yet, you haven't been granted it.

You can still *try* to capture anything — see below.

### Captures you don't own snap back after ~4 seconds

Hat-toss onto a capture you have not unlocked and you'll briefly play
as the creature (Frog, Bullet Bill, T-Rex, ...) — then Mario gets yanked
back out and the enemy may despawn.

### Linear kingdom order is enforced at the two world-map forks

The apworld ships a linear kingdom chain, and the Switch mod backs it up
at SMO's two world-map fork points:

| Fork | You must collect first | Before you can go to |
| --- | --- | --- |
| After Sand Kingdom | 8 Lake Kingdom moons (AP credit) | Wooded Kingdom |
| After Metro Kingdom | 10 Snow Kingdom moons (AP credit) | Seaside Kingdom |

While a fork is gated, **both slots on the cutscene world-select will
show the prereq kingdom** (e.g. both "Lake") — pick either and you fly
to Lake. Once you have the required moons, the fork shows its real
options.

This is the default. The `kingdom_order` option changes it:

- **`open_forks`**: pick either branch first at both forks. Once you are in
  one branch, the other one opens too. You still need both to move on.
- **`kingdom_passes`**: the forks are open, and Lake, Wooded, Metro, Snow,
  Seaside, Luncheon, Bowser's and Moon each need their Kingdom Pass item.
  Fly to one without its pass and the Odyssey takes you back to Cascade,
  where Cappy tells you which pass is missing.

### Filler, traps and shared coins

- Filler items give 50 or 100 coins, or a Life-Up Heart. With `filler_traps`,
  part of the filler becomes traps: one damage (never your last health), no
  cap throws for 15 seconds, or a trip back to the last checkpoint.
- The default settings leave almost no filler. Turn on `shop_checks` or lower
  some moon counts to make room for it.
- `ring_link` shares every coin you gain or lose with other RingLink players.
- `energy_link` connects you to the team's energy pool. In the client,
  `/deposit 100` stores coins, `/withdraw 100` takes them out and `/energy`
  shows what is there.

### Kaizo mode

`kaizo_mode` is for players who find the game too easy. It works with every
goal and every other option. Your health drops to one hit, a death puts you back
at the last checkpoint in about two seconds instead of four, and the challenge
rooms behind doors, pipes and paintings are cursed. Each seed deals its own curses, and a
room keeps its curse on every attempt:

| Curse | What it does |
| --- | --- |
| The Shadow | a dark twin of Cappy walks the path you walked a few seconds ago; touching it is a hit. Glowing eyes at the edge of the screen mean it is close but out of view |
| Lights Out | you only see a small circle around Mario |
| Blackout | the lights fade out for a few seconds, then come back |
| Tired Cappy | Cappy needs 2.5 seconds of rest after each throw |

The curses never make a room impossible, so logic stays the same.

| Level | Health | Curses | Shadow |
| --- | --- | --- | --- |
| `light` | normal, one hit in challenge rooms | about half of the rooms | 4 s behind |
| `kaizo` | one hit everywhere | one per room | 3 s behind |
| `grand` | one hit everywhere | two per room | three in a row, the first 2.25 s behind |

- A few races and puzzle rooms are never cursed.
- A Damage Trap becomes a **Shadow Trap**: the Shadow hunts you for 30 seconds,
  wherever you are.
- A Life-Up Heart becomes a **shield** that takes one extra hit.
- With DeathLink on, your group only gets one death for every
  `kaizo_deaths_per_death_link` of yours (10 by default).

### Crazy Cap checks

With `shop_checks`, 80 Crazy Cap purchases are checks: every regional-coin
hat, outfit, souvenir and sticker, plus the yellow-coin outfits sold during
the main game. You also keep what you buy. A check counts for purchases made
while the client was closed.

### Moons appear in the kingdom they're for

SMO's in-game moon counter (the HUD number and the Odyssey ship's fuel
gauge) only ever shows the **AP-credit balance for the kingdom you're
currently in**. Moons AP has sent you for other kingdoms are waiting
silently — fly to that kingdom and the counter will reflect them.

Practical consequences:

- Pre-existing moons from before you connected to AP won't show in the
  HUD counter. They still exist in the shine list, but they don't fund
  travel — only AP-granted moons do.
- The Odyssey ship will refuse to launch if your current-kingdom
  AP-credit balance is below the cost.
- The tracker tab in SMO Client (and the PopTracker pack, if you're
  using it) is the canonical view of what you have everywhere.

### Collecting a moon for a different kingdom: HUD blips down, then back up

When you pick up a local moon and AP routes it to another kingdom (or
to another player), you may see the HUD counter briefly tick down and
then bounce back. This is the AP-credit-only counter recomputing
around the deposit cycle, and it's **working correctly** — the
underlying balance is unchanged. Watch the moon-get cutscene's label:
it shows you exactly where the moon went (e.g. "Sent Snow Kingdom Power
Moon -> P3").

### Changing AP server or slot after setup

**Doesn't require a rebuild.** Open SMO Client from the Archipelago
Launcher and connect like any other AP client. Works for any multiworld
you join, as long as the SMO mod on your Switch matches the SMO
Archipelago version the seed was generated against.
See [`docs/changing-servers.md`](docs/changing-servers.md) for the full
rebuild-vs-no-rebuild matrix.

### Changing your PC's LAN IP

**Usually handled automatically.** The Switch mod probes for SMO Client
over UDP on every boot (loopback → LAN broadcast → baked-in fallback), so
a new DHCP lease or moving between LANs typically Just Works. Only re-run
`/setup` if UDP discovery is blocked on your new network (firewall,
corporate LAN) AND the baked-in fallback IP is no longer reachable.

## Credits

- [empathy-mp3](https://github.com/empathy-mp3/SMO-manual-AP) — upstream apworld this fork descends from.
- [fruityloops1](https://github.com/fruityloops1/LibHakkun) — LibHakkun subsdk runtime.
- [MonsterDruide1](https://github.com/MonsterDruide1/OdysseyHeaders) — OdysseyHeaders SMO type layouts.
- [Amethyst-szs](https://github.com/Amethyst-szs/smo-lunakit) — LunaKit (referenced for SMO modding context).
- [ArchipelagoMW](https://github.com/ArchipelagoMW/Archipelago) — Archipelago.

## License

See [LICENSE](LICENSE).

---

**For contributors:** project layout, build/test workflows, Nintendo IP boundaries, and v1.4.0 porting notes live in [`DEVELOPMENT.md`](DEVELOPMENT.md), [`ROADMAP.md`](ROADMAP.md), [`docs/architecture.md`](docs/architecture.md), [`docs/wire-protocol.md`](docs/wire-protocol.md), and [`docs/milestones.md`](docs/milestones.md). Linux development uses the Nix flake — [`docs/build-linux.md`](docs/build-linux.md).
