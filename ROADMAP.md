# Roadmap

What is in progress and planned. Finished work is not listed: git history has it. Add a row when work starts, delete it when the item is done ([DEVELOPMENT.md](DEVELOPMENT.md#conventions)).

## Goal
A reliable Super Mario Odyssey **v1.4.0 / v1.4.1** Archipelago multiworld experience: generation in Archipelago, a self-hosted YAML generator and interactive setup hub on GitHub Pages, a Switch/emulator `subsdk9` mod built for v1.4.0 / v1.4.1, and a client that sends and receives moons, captures, and goals smoothly on Eden, Ryujinx, and modded Switch hardware.

## In progress

| Item | Notes |
|---|---|
| Full multiworld playtest on v1.4.0 / v1.4.1 | Run an end-to-end multiworld session on Eden / Ryujinx (v1.4.0 / v1.4.1) verifying moon sync, capturesanity locking, kingdom order gates, sweep-on-exit, Talkatoo mode, death link, and all five goals. Checked only with test commands in Eden, not in a real playthrough: open forks, Kingdom Passes, filler and traps, Crazy Cap checks. Not yet tried in the game: reaching Dark Side / Darker Side, and RingLink / EnergyLink with other players. |
| Kaizo mode playtest | Play cursed rooms with a controller and tune the numbers in `switch-mod/src/game/KaizoRules.hpp` (Shadow delay and size, light radius, Cappy's rest) and its list of rooms that skip a curse. |

## Planned

| Item | Notes |
|---|---|
| Real Switch (Atmosphere CFW) v1.4.0 / v1.4.1 validation | Verify SD deployment, LAN UDP discovery, and ImGui HUD overlay stability on real modded Switch hardware. |
