# Roadmap

What is in progress and planned. Finished work is not listed: git history has it. Add a row when work starts, delete it when the item is done ([DEVELOPMENT.md](DEVELOPMENT.md#conventions)).

## Goal
A reliable Super Mario Odyssey **v1.4.0** Archipelago multiworld experience: generation in Archipelago, a self-hosted YAML generator and interactive setup hub on GitHub Pages, a Switch/emulator `subsdk9` mod built for v1.4.0, and a client that sends and receives moons, captures, and goals smoothly on Eden, Ryujinx, and modded Switch hardware.

## In progress

| Item | Notes |
|---|---|
| Full multiworld playtest on v1.4.0 | Run an end-to-end multiworld session on Eden (v1.4.0) verifying moon sync, capturesanity locking, kingdom order gates, sweep-on-exit, Talkatoo mode, death link, and Mushroom Kingdom / Festival goals. |

## Planned

| Item | Notes |
|---|---|
| Automated v1.4.0 mod build & release packaging | Update GitHub Actions workflows (including action version bumps) to build and package `meatballs.apworld`, the PopTracker pack, and v1.4.0 release artifacts cleanly for `Decryptu/odyssey-decrypted`. |
| Ruined boss Bowser unlock & frozen-camera fix | Fix Bowser unlock on Ruined boss defeat (frozen-camera issue), gate against `mUnlockWorldNum` overshoot (Moon-skip), and match only `BossRaidWorldHomeStage` in Ruined sweep. |
| Collapse seed-pot grow wait | Hook `rs::getGrowFlowerTime` in `switch-mod` to eliminate waiting on real-time seed-pot growth. |
| Windows stdlib download Schannel fallback | Relax Schannel certificate revocation check only as a fallback when Windows stdlib download fails during `switch-mod` setup. |
| HELLO `cap_table_hash` drift detection | Populate `cap_table_hash` in the HELLO handshake to detect capture-table drift between `switch-mod` and `apworld`. |
| Dedicated AP-credit HUD overlay | Optional ImGui credit summary overlay alongside Cappy speech bubbles and the vanilla HUD counter. |
| Seed pacing simulator | Monte Carlo seed simulator for analyzing SMO randomizer pacing across option sets. |

## Decisions
- Keep the Archipelago game name `Spicy Meatball Overdrive`, zip stem `meatballs.apworld`, and `apworld/smo_archipelago/` layout for Archipelago and PopTracker compatibility.
- Target **Super Mario Odyssey v1.4.0** instead of v1.0.0. Because 1.4.0 strips `main.nso` symbols, maintain explicit versioned `sail` symbol mappings and verify struct layouts against 1.4.0 binaries (using `super-odyssey-pc-recomp` as an external reference where helpful).
- Never commit Nintendo IP, game dumps, encryption keys, or bulk-extracted strings (`shine_map.json`, `capture_map.json`, `shine_table.h`, `capture_table.h`). All game strings are extracted locally from the player's own dump.
- Host the player hub (interactive setup decision tree + first-party YAML generator) on GitHub Pages via `.github/workflows/pages.yml`, generated from the shipped `apworld/smo_archipelago/hooks/Options.py`.
