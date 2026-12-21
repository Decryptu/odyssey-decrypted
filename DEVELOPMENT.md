# Working on Odyssey Decrypted

Everything a contributor needs, with no other context. Keep it current. [ROADMAP.md](ROADMAP.md) lists what is in progress and planned.

## What this is
- A fork and continuation of [mdietz94/smo_archipelago](https://github.com/mdietz94/smo_archipelago) (**Spicy Meatball Overdrive**), targeting **Super Mario Odyssey v1.4.0 / v1.4.1** on emulators (Eden, Ryujinx) and modded Switch hardware.
- Two-tier architecture:
  1. **Switch / emulator mod** (`switch-mod/`): a LibHakkun `subsdk9` C++ module that hooks SMO's moon, capture, scenario, and credits routines and communicates over local TCP/UDP JSON with the PC client.
  2. **Archipelago world & PC client** (`apworld/smo_archipelago/`): packages as `odyssey_decrypted.apworld`, registers **Odyssey Decrypted Client** in the Archipelago Launcher, and connects the Switch mod to the Archipelago server.
- **Player hub** (`site/`): GitHub Pages site with a first-party YAML generator (`site/yaml.html`), a moon map with live room tracking (`site/map.html`), and an interactive setup checklist (`site/index.html`) covering role (join / host / solo), platform (Eden / Ryujinx / Switch), and hosting mode.

## Repository layout

| Path | Contents |
|---|---|
| `apworld/smo_archipelago/` | Archipelago world (`Odyssey Decrypted`), options (`hooks/Options.py`), logic (`data/`), setup wizard (`_setup/`), Python client (`client/`), and pytest suite (`tests/`) |
| `switch-mod/` | LibHakkun `subsdk9` C++ module, `sail` symbol catalogs (`syms/`), version list (`config/VersionList.sym`), hooks (`src/hooks/`), and host-runnable C++ tests (`tests/`) |
| `scripts/` | Build, extraction, packaging, and test helpers (`build_switchmod.py`, `extract_shine_map.py`, `install_apworld.py`, `sync_capture_table.py`, `sync_shine_table.py`, `build_poptracker_pack.py`) |
| `poptracker/` | PopTracker auto-tracking pack sources |
| `site/` | GitHub Pages player hub (setup decision tree, YAML generator, moon map with live tracking) |
| `tools/` | Repo maintenance & analysis scripts: `check_public_metadata.py`, `build_yaml_schema.py`, `simulate_pacing.py` |
| `docs/` | Architecture, wire protocol, first-time setup, extraction, and milestone docs |
| `.githooks/` | Local Git hooks (`commit-msg`, `pre-push`) enforcing human-only public metadata |
| `.github/workflows/` | CI workflows (`pages.yml`, `public-metadata.yml`, build/test workflows) |

## Publication rules and hooks
Install the repository hooks once after cloning:

```sh
git config core.hooksPath .githooks
```

All public branch names, commit messages, author/committer identities, PR titles/bodies, releases, and tracked files must keep human attribution only. Before opening a PR or creating a release, verify the text:

```sh
python tools/check_public_metadata.py --text "Your title or body"
```

## Never commit Nintendo IP
Bulk-extracted Nintendo assets, binaries, and encryption keys must stay gitignored and local:
- `*.nsp`, `*.nca`, `*.nso`, `*.byml`, `*.szs`, `*.msbt`, `prod.keys`, `title.keys`, `dev.keys`
- `.romfs-cache/`
- `apworld/smo_archipelago/client/data/shine_map.json`, `capture_map.json`, `*_review.json`
- `switch-mod/src/ap/shine_table.h`, `switch-mod/src/ap/capture_table.h`

Functional identifiers and community-curated apworld names in `apworld/smo_archipelago/data/` are tracked; verbatim game string tables are always extracted locally from the user's own dump.

## Porting to Super Mario Odyssey v1.4.0 / v1.4.1
Upstream targets SMO v1.0.0 (`3ca12dfaaf9c82da064d1698df79cda1`), whose `main.nso` shipped unstripped. SMO v1.4.0 (`v327680`) and v1.4.1 (`v393216`) ship **byte-identical** `main`, `rtld`, `sdk`, and `subsdk0` executables (build-id `b424be150a8e7d78701cbe7a439d9ebf` for `main`, `fcf93a41b08c5193a1410d262602dc621617c56f` for `sdk`) and identical RomFS metadata (`SystemData` and `MessageData`); only `main.npdm`'s ACID signature was re-signed in v1.4.1. Consequently, a single `subsdk9` + `main.npdm` build supports both v1.4.0 and v1.4.1. Key areas for the 1.4.x port:
1. **Build ID**: Record the 1.4.0 `main.nso` build-id in `switch-mod/config/VersionList.sym` under `@smo` (e.g., `140 = <build-id>`).
2. **Symbol catalog**: Add `@smo:140` entries in `switch-mod/syms/game/SmoApSymbols.sym` with explicit 1.4.0 offsets or `sail` patterns for all ~47 hooked functions and vtables.
3. **Inline hooks**: Update the hardcoded `StaffRollScene::init` BL offset in `switch-mod/src/hooks/CreditsStartHook.cpp` (`0x4C54A4` on 1.0.0) to its 1.4.0 equivalent (gated by target version or symbol lookup).
4. **Struct layouts**: Audit `OdysseyHeaders` structs accessed by hooks (`GameDataFile`, `GameDataHolder`, `ShineInfo`, `PlayerHackKeeper`, `PlayerHitPointData`, `StageSceneStateGetShine*`, `Poetter`) against 1.4.0.
5. **Base + Update NSP extraction**: Update `scripts/extract_shine_map.py` and `apworld/smo_archipelago/_setup/` so `hactool` overlays the v1.4.0 update NCA on top of the base NCA (`--basenca`) when extracting RomFS.
6. **External reference**: [Simon3Sarkis/super-odyssey-pc-recomp](https://github.com/Simon3Sarkis/super-odyssey-pc-recomp) documents 1.0.0 and 1.4.1 static recompilation and symbol mappings, useful for cross-checking 1.4.x function boundaries.

## Build, test, and site generation
- **Python apworld tests**:
  ```sh
  pytest apworld/smo_archipelago/tests
  ```
- **Regenerate YAML generator schema** (after changing `apworld/smo_archipelago/hooks/Options.py`):
  ```sh
  python tools/build_yaml_schema.py
  ```
- **Moon map** (`site/map.html`): kingdom terrain and moon pins come from `site/data/map.json`, generated from the game's own data. The file holds only numbers and apworld location names: a coarse top-down height grid per kingdom, rasterized from the home stage's (and its zones') terrain collision, and each moon's map pin from `SystemData/ShineInfo.szs` (`ShinePosList`, the positions the in-game map uses; moons inside sub-areas sit at their entrance). Regenerate it when locations change. Extract `StageData` and `ObjectData` from the patched 1.4.0 RomFS into a short scratch folder, run `extract_shine_map.py` first (for `shine_map.json` and `.romfs-cache`), then:
  ```sh
  nstool -k prod.keys --basenca <base program NCA> --tik <update .tik> -x /1/StageData C:/t/smo/StageData <update program NCA>
  nstool -k prod.keys --basenca <base program NCA> --tik <update .tik> -x /1/ObjectData C:/t/smo/ObjectData <update program NCA>
  scripts/.extract-venv/Scripts/python -m pip install numpy
  scripts/.extract-venv/Scripts/python tools/extract_map_geometry.py --romfs C:/t/smo
  python tools/check_map_data.py
  ```
  Delete the scratch folder afterwards (ObjectData is about 3.6 GB). Live tracking on the page is a read-only `Tracker` connection (`site/tracker.js`); it never sends checks.
- **Monte Carlo seed pacing simulator** (analyze sphere depth, check utilization, and bottlenecks across option presets):
  ```sh
  python tools/simulate_pacing.py --preset default,capturesanity,festival_caps,lean --seeds 100 --verbose
  ```
- **Switch mod build** (requires submodules initialized + LLVM 19 / CMake / Ninja):
  ```sh
  python scripts/build_switchmod.py -DBRIDGE_HOST=<your-lan-ip>
  ```
- **Artifact retention**: Reuse local toolchains, dumps, and emulator installs. Place scratch/test runs in a temporary directory (e.g. `C:\t` on Windows to avoid long-path issues) and clean them up after each run.

## Conventions
- Branch naming: `feature/<task>` for new feature branches.
- Update `ROADMAP.md` only when an item's status changes; delete finished items and let Git history record completed work.
- Update `DEVELOPMENT.md` only when commands, interfaces, or behavior change.
