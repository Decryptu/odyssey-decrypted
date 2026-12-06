# Roadmap

What is in progress and planned. Finished work is not listed: git history has it. Add a row when work starts, delete it when the item is done ([DEVELOPMENT.md](DEVELOPMENT.md#conventions)).

## Goal
A reliable Super Mario Odyssey **v1.4.0** Archipelago multiworld experience: generation in Archipelago, a self-hosted YAML generator and interactive setup hub on GitHub Pages, a Switch/emulator `subsdk9` mod built for v1.4.0, and a client that sends and receives moons, captures, and goals smoothly on Eden, Ryujinx, and modded Switch hardware.

## In progress

| Item | Notes |
|---|---|
| SMO v1.4.0 port | Port `switch-mod` from SMO 1.0.0 to **1.4.0**: add the 1.4.0 build-id to `switch-mod/config/VersionList.sym`, resolve all ~47 stripped symbols in `switch-mod/syms/game/SmoApSymbols.sym` (and `CreditsStartHook.cpp` inline hook offset inside `StaffRollScene::init`), verify `OdysseyHeaders` struct layouts against 1.4.0, and update NSP extraction (`scripts/extract_shine_map.py` and `_setup/`) to handle Base + Update NSPs. |
| Eden emulator support | Add first-class Eden (`eden.exe` / `eden-cli.exe`) detection, mod deployment (`sdmc/atmosphere/contents/0100000000010000/`), and automated loopback/boot verification alongside Ryujinx and real Switch. |

## Planned

| Item | Notes |
|---|---|
| Upstream issue & PR tracking | Continuously track `mdietz94/smo_archipelago` issues, PRs, and releases via `UPSTREAM_TRACKER.md` and `tools/check_upstream.py`, porting bugfixes and improvements into `odyssey-decrypted`. |
| Automated v1.4.0 mod build & release packaging | Update GitHub Actions workflows to build and package `meatballs.apworld`, the PopTracker pack, and v1.4.0 release artifacts cleanly for `Decryptu/odyssey-decrypted`. |
| Full multiworld playtest on v1.4.0 | Run an end-to-end multiworld session on Eden (v1.4.0) verifying moon sync, capturesanity locking, kingdom order gates, sweep-on-exit, Talkatoo mode, death link, and Mushroom Kingdom / Festival goals. |

## Decisions
- Keep the Archipelago game name `Spicy Meatball Overdrive`, zip stem `meatballs.apworld`, and `apworld/smo_archipelago/` layout so upstream fixes from `mdietz94/smo_archipelago` remain cleanly mergeable via `tools/sync-upstream.ps1`.
- Target **Super Mario Odyssey v1.4.0** instead of v1.0.0. Because 1.4.0 strips `main.nso` symbols, maintain explicit versioned `sail` symbol mappings and verify struct layouts against 1.4.0 binaries (using `super-odyssey-pc-recomp` as an external reference where helpful).
- Never commit Nintendo IP, game dumps, encryption keys, or bulk-extracted strings (`shine_map.json`, `capture_map.json`, `shine_table.h`, `capture_table.h`). All game strings are extracted locally from the player's own dump.
- Host the player hub (interactive setup decision tree + first-party YAML generator) on GitHub Pages via `.github/workflows/pages.yml`, generated from the shipped `apworld/smo_archipelago/hooks/Options.py`.
