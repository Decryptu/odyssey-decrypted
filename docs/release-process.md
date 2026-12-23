# Release process

## Prepare the release

Use a patch bump for fixes and dependency updates, a minor bump for new features, and a major bump for wire-protocol breaks. Keep the versions in these files in sync with the tag.

- `world_version` in `apworld/smo_archipelago/archipelago.json`
- `__version__` in `apworld/smo_archipelago/client/__init__.py`
- `SMO_AP_MOD_VERSION` in `switch-mod/CMakeLists.txt`
- `site/yaml-schema.json`, regenerated with `python tools/build_yaml_schema.py`

Run the tests relevant to the changes and verify the release commit on `main`. Follow the publication checks in [DEVELOPMENT.md](../DEVELOPMENT.md), including checking the exact tag and release text and keeping the repository hooks enabled.

## Build and publish

Push an annotated `vMAJOR.MINOR.PATCH` tag on the verified `main` commit. A tag containing a hyphen, such as `v1.0.0-rc1`, is marked as a pre-release.

```bash
git tag -a vX.Y.Z -m vX.Y.Z
git push origin vX.Y.Z
```

The Release workflow verifies the tag against the source versions, cross-compiles the mod for Super Mario Odyssey v1.4.0 and v1.4.1, and packages the downloads. Publication requires the test workflow and bundle checks to pass. Wait for the workflow to finish and check that all three downloads and their SHA-256 files are attached.

| Download | Contents |
|---|---|
| `odyssey_decrypted.apworld` | Archipelago world, PC client, setup scripts, mod sources, and the prebuilt Switch mod |
| `odyssey-decrypted-switch-mod-vX.Y.Z.zip` | Prebuilt mod with the Atmosphère directory structure |
| `smo-poptracker-vX.Y.Z.zip` | PopTracker pack generated from the apworld data |

To build and inspect the same artifacts before tagging, run the Release workflow with `workflow_dispatch` on the intended ref. Download `odyssey-decrypted-release` from the run. The publish job only runs on tag pushes.

Keep game files, extracted strings, and keys out of the release. CI builds with generated stub tables and audits the apworld for leaked maps and prohibited files. Users generate the runtime maps from their own game files during setup.

## Update the PopTracker release index

After the release is published, download `smo-poptracker.sha256` and verify it against the published pack in a temporary directory. From the project root, add the index entry using that checksum and a reviewed, player-facing changelog.

```bash
python scripts/update_poptracker_versions.py \
  --version X.Y.Z \
  --download-url https://github.com/Decryptu/odyssey-decrypted/releases/download/vX.Y.Z/smo-poptracker-vX.Y.Z.zip \
  --sha256-file /path/to/smo-poptracker.sha256 \
  --asset-name smo-poptracker-vX.Y.Z.zip \
  --changelog 'Describe the release changes.'
```

Review and commit `poptracker/versions.json` under your own Git identity, then push it to `main`. PopTracker uses this file to detect available updates. Remove the temporary release files after verification.
