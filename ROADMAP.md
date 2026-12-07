# Roadmap

What is in progress and planned. Finished work is not listed: git history has it. Add a row when work starts, delete it when the item is done ([DEVELOPMENT.md](DEVELOPMENT.md#conventions)).

## Goal
A reliable Super Mario Odyssey **v1.4.0 / v1.4.1** Archipelago multiworld experience: generation in Archipelago, a self-hosted YAML generator and interactive setup hub on GitHub Pages, a Switch/emulator `subsdk9` mod built for v1.4.0 / v1.4.1, and a client that sends and receives moons, captures, and goals smoothly on Eden, Ryujinx, and modded Switch hardware.

## In progress

| Item | Notes |
|---|---|
| Full multiworld playtest on v1.4.0 / v1.4.1 | Run an end-to-end multiworld session on Eden / Ryujinx (v1.4.0 / v1.4.1) verifying moon sync, capturesanity locking, kingdom order gates, sweep-on-exit, Talkatoo mode, death link, and Mushroom Kingdom / Festival goals. |

## Planned

| Item | Notes |
|---|---|
| Seed-to-save binding / stale-save guard | Detect mismatched or non-fresh saves on connect/load and gate check reporting until confirmed so prior save progress cannot flood AP with stale checks. |
| Talkatoo Mode Phase 2 (pre-mark non-AP moons) | Complete `premarkNonApMoonsIfTalkatooMode()` in `SaveLoadHook.cpp` to call `setGotShine` for non-AP moons instead of only counting them. |
| Fix first-death inbound DeathLink | Cache `PlayerHitPointData*` from an earlier frame/init/damage hook so inbound DeathLinks arriving before Mario's first organic death (or after a stage reload) are applied instead of dropped. |
| Locked-capture error SFX | Wire `playSE_NG` in `CaptureGate.cpp` to play an in-game error sound when a locked capture snaps Mario back out. |
| Real Switch (Atmosphere CFW) v1.4.0 / v1.4.1 validation | Verify SD deployment, LAN UDP discovery, and ImGui HUD overlay stability on real modded Switch hardware. |
| World-map fork duplicate-slot polish | Hook the world-map slot-count query in `WorldMapSelectHook.cpp` so gated post-Sand / post-Metro forks do not display duplicate Lake / Snow entries. |
| Additional victory goals | Add Dark Side, Darker Side, and configurable Moon Hunt goal options alongside `mushroom_kingdom` and `festival`. |
| Non-linear / open kingdom forks or Kingdom Pass items | Allow choosing either branch at the Sand/Metro forks or shuffling kingdom access via AP items as an alternative to the strict linear chain. |
| Active filler items, optional traps, and RingLink / EnergyLink | Give filler items real in-game effects (coins, Life-Up Hearts), add opt-in traps (damage, temporary Cappy disable, checkpoint warp), and support coin sharing via RingLink / EnergyLink. |
| Optional Crazy Cap shop / outfit checks | Add a shop-purchase hook and opt-in YAML toggle to restore Crazy Cap outfit/hat/souvenir checks to the randomization pool. |
