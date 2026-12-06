# Roadmap

What is in progress and planned. Finished work is not listed: git history has it. Add a row when work starts, delete it when the item is done ([DEVELOPMENT.md](DEVELOPMENT.md#conventions)).

## Goal
A reliable Super Mario Odyssey **v1.4.0** Archipelago multiworld experience: generation in Archipelago, a self-hosted YAML generator and interactive setup hub on GitHub Pages, a Switch/emulator `subsdk9` mod built for v1.4.0, and a client that sends and receives moons, captures, and goals smoothly on Eden, Ryujinx, and modded Switch hardware.

## In progress

| Item | Notes |
|---|---|
| Eden & 1.4.0 wizard GUI polish | Core SMO v1.4.0 port (`subsdk9` + all 51 symbols + inline hooks + struct offsets), `--update-nsp` `nstool` extraction, and `_setup/deploy.py` Eden deployment are working and boot-verified on Eden. Next: wire Eden target and Base+Update NSP pickers into the setup wizard UI (`wizard.py`). |
| Full multiworld playtest on v1.4.0 | Run an end-to-end multiworld session on Eden (v1.4.0) verifying moon sync, capturesanity locking, kingdom order gates, sweep-on-exit, Talkatoo mode, death link, and Mushroom Kingdom / Festival goals. |

## Planned

| Item | Notes |
|---|---|
| Upstream issue & PR tracking | Continuously track `mdietz94/smo_archipelago` issues, PRs, and releases via `UPSTREAM_TRACKER.md` and `tools/check_upstream.py`, selectively pulling useful fixes and improvements into `odyssey-decrypted`. |
| Automated v1.4.0 mod build & release packaging | Update GitHub Actions workflows to build and package `meatballs.apworld`, the PopTracker pack, and v1.4.0 release artifacts cleanly for `Decryptu/odyssey-decrypted`. |

## Decisions
- Keep the Archipelago game name `Spicy Meatball Overdrive`, zip stem `meatballs.apworld`, and `apworld/smo_archipelago/` layout so upstream fixes from `mdietz94/smo_archipelago` remain cleanly mergeable via `tools/sync-upstream.ps1`.
- Target **Super Mario Odyssey v1.4.0** instead of v1.0.0. Because 1.4.0 strips `main.nso` symbols, maintain explicit versioned `sail` symbol mappings and verify struct layouts against 1.4.0 binaries (using `super-odyssey-pc-recomp` as an external reference where helpful).
- Never commit Nintendo IP, game dumps, encryption keys, or bulk-extracted strings (`shine_map.json`, `capture_map.json`, `shine_table.h`, `capture_table.h`). All game strings are extracted locally from the player's own dump.
- Host the player hub (interactive setup decision tree + first-party YAML generator) on GitHub Pages via `.github/workflows/pages.yml`, generated from the shipped `apworld/smo_archipelago/hooks/Options.py`.
