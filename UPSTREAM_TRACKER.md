# Upstream Tracker (`mdietz94/smo_archipelago`)

Tracks upstream releases, open issues, and open pull requests from [mdietz94/smo_archipelago](https://github.com/mdietz94/smo_archipelago) so we can triage, fix, or port relevant changes into `odyssey-decrypted`.

Run `python tools/check_upstream.py` to refresh this list from GitHub.

## Sync baseline

- **Upstream repo**: `https://github.com/mdietz94/smo_archipelago`
- **Last imported upstream `main` commit**: `8aefc91df3` (imported cleanly as `clean/upstream-main` `9c23495` on 2026-12-06)
- **Latest upstream release at import**: `v1.5.3` (2026-09-29)

## Open upstream issues

None open at baseline (2026-12-06).

## Open upstream pull requests

| # | Title | Type | Status in `odyssey-decrypted` |
|---|---|---|---|
| [#303](https://github.com/mdietz94/smo_archipelago/pull/303) | ci: bump `softprops/action-gh-release` from 3.0.3 to 3.0.5 | CI / Dependabot | Monitor; apply when adapting release workflow |
| [#301](https://github.com/mdietz94/smo_archipelago/pull/301) | ci: bump `actions/setup-python` from 7.0.0 to 7.1.0 | CI / Dependabot | Monitor |
| [#300](https://github.com/mdietz94/smo_archipelago/pull/300) | ci: bump `actions/download-artifact` from 8.0.1 to 8.0.2 | CI / Dependabot | Monitor |
| [#299](https://github.com/mdietz94/smo_archipelago/pull/299) | ci: bump `actions/upload-artifact` from 7.0.1 to 7.0.2 | CI / Dependabot | Monitor |

## Recently fixed upstream (already included in baseline)

- **#297**: Fix extract failing on padded `prod.keys` entries outside the known-key list.
- **#296**: Add `sweep_kingdom_on_exit` option (auto-send a kingdom's remaining moons on Odyssey departure).
- **#293 / #291**: Fix Windows switch-mod build for `cmd.exe` quoting and usernames containing spaces.
- **#287 / #281**: Drop Poison Piranha Plant capture from the pool.
- **#286**: Rename Launcher button to `Meatballs Client`.
- **#285**: Repoint LibHakkun stdlib download at Codeberg.
- **#278**: Replay post-HELLO state on same-id reconnect of the active Switch.

## Known upstream limitations we aim to address

1. **SMO v1.0.0 only**: Upstream only supports v1.0.0 (`3ca12dfaaf9c82da064d1698df79cda1`). Our primary goal is full **v1.4.0** support (stripped `main.nso` + Base/Update NSP extraction).
2. **Emulator support**: Upstream focuses on Ryujinx and real Switch. We will add first-class **Eden** support (`eden.exe` / `eden-cli.exe`).
3. **Player hub & YAML generation**: Upstream has no web YAML generator or interactive setup decision tree; we host both on GitHub Pages (`site/`).
4. **HELLO `cap_table_hash`**: Still empty upstream (drift detection between Switch mod and apworld capture table).
5. **Dedicated AP-credit HUD overlay**: Upstream relies on Cappy speech bubbles + the vanilla HUD counter; an optional ImGui credit summary overlay is deferred upstream.
