"""Guards patch 10 in scripts/patch_hakkun.py — the LibHakkun stdlib URL.

LibHakkun moved its releases from GitHub to Codeberg and deleted the
GitHub ones (reported 2026-08-11), so the download URL baked into the
pinned submodule's `sys/tools/setup_libcxx_prepackaged.py` 404s. That
script is the only way `switch-mod/lib/std/*.a` (musl libc + LLVM libc++
+ libunwind + compiler-rt for aarch64) lands on disk, so an unpatched
tree cannot build at all — dev checkout, setup wizard, and release CI
alike.

These tests are network-free: they run patch_hakkun against a synthetic
submodule tree holding an upstream-verbatim copy of the script, then
exercise the patched download function with `subprocess.run` stubbed.
"""

from __future__ import annotations

import importlib.util
import io
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest


_REPO_ROOT = Path(__file__).resolve().parents[3]
_SCRIPT = _REPO_ROOT / "scripts" / "patch_hakkun.py"

# Upstream sys/tools/setup_libcxx_prepackaged.py verbatim at pin 9892726b.
# Kept inline rather than read from the submodule because patch_hakkun
# rewrites the submodule copy in place — after one build there is no
# pristine copy left on disk to diff against.
_UPSTREAM = '''#!/usr/bin/env python3

import os
import subprocess
import tarfile
import sys

is_aarch32 = len(sys.argv) > 1 and sys.argv[1] == 'aarch32'

prepackaged_source_tar_name = "stdlib-aarch32-19.1.0_clang_19.1.7.tar.xz" if is_aarch32 else "stdlib-19.1.0_clang_19.1.7.tar.xz"
prepackaged_source = "https://github.com/fruityloops1/LibHakkun/releases/download/stdlib-19.1.0-3/" + prepackaged_source_tar_name

root_dir = os.getcwd()

def downloadAndExtractPrepackaged():
    print(f"Downloading pre-packaged stdlib")

    subprocess.run(['curl', '-O', '-L', prepackaged_source])

    print(f"Extracting")

    src_tar = tarfile.open(prepackaged_source_tar_name)
    src_tar.extractall('.')
    src_tar.close()

    os.remove(prepackaged_source_tar_name)

downloadAndExtractPrepackaged()
'''

_CODEBERG = "https://codeberg.org/fruityloops1/LibHakkun/releases/download/stdlib-19.1.0/"


def _fake_hakkun(tmp_path: Path, source: str = _UPSTREAM) -> Path:
    """Build a minimal `switch-mod/` tree holding just the one file
    patch 10 targets. The other patch targets are absent — patch_file
    reports them 'missing' and main() still returns 0."""
    script = tmp_path / "switch-mod" / "sys" / "tools" / "setup_libcxx_prepackaged.py"
    script.parent.mkdir(parents=True)
    script.write_text(source, encoding="utf-8")
    return script


def _run_patcher(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> int:
    """Import patch_hakkun fresh against the synthetic tree and run main().

    The module resolves HAKKUN at import time from SMOAP_SWITCH_MOD_DIR,
    so the env var must be set before exec_module — and the module must
    be re-imported per call rather than cached."""
    monkeypatch.setenv("SMOAP_SWITCH_MOD_DIR", str(tmp_path / "switch-mod"))
    spec = importlib.util.spec_from_file_location("patch_hakkun_under_test", _SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.main()


def test_url_repointed_at_codeberg(tmp_path, monkeypatch):
    script = _fake_hakkun(tmp_path)
    assert _run_patcher(tmp_path, monkeypatch) == 0

    patched = script.read_text(encoding="utf-8")
    assert _CODEBERG in patched
    # The dead GitHub host must be gone from the live URL. It may only
    # survive inside our explanatory comment, never in an assignment.
    assert "github.com/fruityloops1/LibHakkun/releases" not in patched
    assert f'prepackaged_source = "{_CODEBERG}" + prepackaged_source_tar_name' in patched
    # Both arch tarball names are served under the same Codeberg tag, so
    # the aarch32 branch must keep flowing into the same URL prefix.
    assert "stdlib-aarch32-19.1.0_clang_19.1.7.tar.xz" in patched
    compile(patched, str(script), "exec")


def test_curl_call_hardened(tmp_path, monkeypatch):
    script = _fake_hakkun(tmp_path)
    _run_patcher(tmp_path, monkeypatch)

    patched = script.read_text(encoding="utf-8")
    # -f is what turns an HTTP error into a non-zero curl exit instead of
    # an error page saved under the tarball's name.
    assert "'-f'" in patched
    assert "returncode" in patched
    assert "raise SystemExit" in patched


def test_patch_is_idempotent(tmp_path, monkeypatch):
    script = _fake_hakkun(tmp_path)
    _run_patcher(tmp_path, monkeypatch)
    once = script.read_text(encoding="utf-8")
    _run_patcher(tmp_path, monkeypatch)
    assert script.read_text(encoding="utf-8") == once
    # Distinct sentinels: "SMO_HAKKUN_PATCH_10" alone would substring-match
    # 10B and make 10A self-report already-applied when it hadn't run.
    assert once.count("SMO_HAKKUN_PATCH_10A") == 1
    assert once.count("SMO_HAKKUN_PATCH_10B") == 1
    assert once.count("SMO_HAKKUN_PATCH_10C") == 1


def test_already_codeberg_tree_is_left_alone(tmp_path, monkeypatch):
    """If upstream fixes the URL themselves, patch 10a reports
    upstream-shifted (a warning) and main() still succeeds — the build
    proceeds rather than hard-failing on a patch we no longer need."""
    upstream_fixed = _UPSTREAM.replace(
        "https://github.com/fruityloops1/LibHakkun/releases/download/stdlib-19.1.0-3/",
        _CODEBERG,
    )
    script = _fake_hakkun(tmp_path, upstream_fixed)
    assert _run_patcher(tmp_path, monkeypatch) == 0
    assert _CODEBERG in script.read_text(encoding="utf-8")


@pytest.mark.parametrize("returncode", [22, 0])
def test_patched_download_fails_loudly(tmp_path, monkeypatch, returncode):
    """A failed download must raise with the URL in the message.

    `returncode=22` is curl's 4xx/5xx exit under -f. `returncode=0` covers
    the subtler case where curl claims success but no tarball landed —
    both used to fall through to an opaque tarfile.ReadError.
    """
    script = _fake_hakkun(tmp_path)
    _run_patcher(tmp_path, monkeypatch)

    calls: list[list[str]] = []

    class _Result:
        def __init__(self, rc: int) -> None:
            self.returncode = rc

    def _fake_run(argv, *args, **kwargs):
        calls.append(list(argv))
        return _Result(returncode)

    monkeypatch.setattr(subprocess, "run", _fake_run)
    monkeypatch.chdir(tmp_path)  # no tarball here, so the exists() check fails

    source = script.read_text(encoding="utf-8")
    with pytest.raises(SystemExit) as excinfo:
        exec(compile(source, str(script), "exec"), {"__name__": "not_main"})

    message = str(excinfo.value)
    assert _CODEBERG in message
    assert "patch_hakkun.py" in message
    assert len(calls) == 1
    assert "-f" in calls[0]
    assert "--ssl-no-revoke" not in calls[0]
    assert calls[0][-1].startswith(_CODEBERG)


def _write_minimal_tarball(dest: Path) -> None:
    """Create a minimal valid .tar.xz containing a marker file."""
    with tarfile.open(dest, "w:xz") as tf:
        data = b"ok\n"
        info = tarfile.TarInfo(name="marker.txt")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))


def test_windows_primary_success_never_relaxes_revocation(tmp_path, monkeypatch):
    """Strict Schannel revocation checking stays active on the primary attempt;
    if that succeeds, --ssl-no-revoke is never passed."""
    script = _fake_hakkun(tmp_path)
    _run_patcher(tmp_path, monkeypatch)

    calls: list[list[str]] = []

    class _Result:
        def __init__(self, rc: int) -> None:
            self.returncode = rc

    def _fake_run(argv, *args, **kwargs):
        calls.append(list(argv))
        _write_minimal_tarball(tmp_path / "stdlib-19.1.0_clang_19.1.7.tar.xz")
        return _Result(0)

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "run", _fake_run)
    monkeypatch.chdir(tmp_path)

    source = script.read_text(encoding="utf-8")
    exec(compile(source, str(script), "exec"), {"__name__": "not_main"})

    assert len(calls) == 1
    assert "--ssl-no-revoke" not in calls[0]
    assert (tmp_path / "marker.txt").read_text(encoding="utf-8") == "ok\n"


@pytest.mark.parametrize("tls_exit", [35, 60])
def test_windows_schannel_fallback_recovers_on_tls_error(tmp_path, monkeypatch, tls_exit):
    """On Windows, curl exit 35/60 retries once with --ssl-no-revoke and
    succeeds when the fallback downloads the tarball."""
    script = _fake_hakkun(tmp_path)
    _run_patcher(tmp_path, monkeypatch)

    calls: list[list[str]] = []

    class _Result:
        def __init__(self, rc: int) -> None:
            self.returncode = rc

    def _fake_run(argv, *args, **kwargs):
        calls.append(list(argv))
        if len(calls) == 1:
            return _Result(tls_exit)
        _write_minimal_tarball(tmp_path / "stdlib-19.1.0_clang_19.1.7.tar.xz")
        return _Result(0)

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "run", _fake_run)
    monkeypatch.chdir(tmp_path)

    source = script.read_text(encoding="utf-8")
    exec(compile(source, str(script), "exec"), {"__name__": "not_main"})

    assert len(calls) == 2
    assert "--ssl-no-revoke" not in calls[0]
    assert "--ssl-no-revoke" in calls[1]
    assert (tmp_path / "marker.txt").read_text(encoding="utf-8") == "ok\n"


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_non_windows_never_uses_ssl_no_revoke(tmp_path, monkeypatch, platform):
    """--ssl-no-revoke is Windows Schannel-only; POSIX platforms must not
    retry with it even on curl exit 35."""
    script = _fake_hakkun(tmp_path)
    _run_patcher(tmp_path, monkeypatch)

    calls: list[list[str]] = []

    class _Result:
        def __init__(self, rc: int) -> None:
            self.returncode = rc

    def _fake_run(argv, *args, **kwargs):
        calls.append(list(argv))
        return _Result(35)

    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(subprocess, "run", _fake_run)
    monkeypatch.chdir(tmp_path)

    source = script.read_text(encoding="utf-8")
    with pytest.raises(SystemExit) as excinfo:
        exec(compile(source, str(script), "exec"), {"__name__": "not_main"})

    assert len(calls) == 1
    assert "--ssl-no-revoke" not in calls[0]
    assert "curl exit 35" in str(excinfo.value)


def test_windows_fallback_preserves_original_exit_if_flag_unsupported(tmp_path, monkeypatch):
    """If a non-Schannel curl on Windows rejects --ssl-no-revoke (exit 2),
    the error reports the original TLS exit code rather than exit 2."""
    script = _fake_hakkun(tmp_path)
    _run_patcher(tmp_path, monkeypatch)

    calls: list[list[str]] = []

    class _Result:
        def __init__(self, rc: int) -> None:
            self.returncode = rc

    def _fake_run(argv, *args, **kwargs):
        calls.append(list(argv))
        return _Result(35 if len(calls) == 1 else 2)

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "run", _fake_run)
    monkeypatch.chdir(tmp_path)

    source = script.read_text(encoding="utf-8")
    with pytest.raises(SystemExit) as excinfo:
        exec(compile(source, str(script), "exec"), {"__name__": "not_main"})

    assert len(calls) == 2
    assert "--ssl-no-revoke" in calls[1]
    assert "curl exit 35" in str(excinfo.value)


def test_patch_10c_upgrades_existing_10b_tree(tmp_path, monkeypatch):
    """A working tree that already had 10A + 10B applied upgrades cleanly
    to 10C on the next patch_hakkun run without resetting the submodule."""
    pre_10c = (
        '#!/usr/bin/env python3\n'
        'import os, subprocess, tarfile, sys\n'
        'prepackaged_source_tar_name = "stdlib-19.1.0_clang_19.1.7.tar.xz"\n'
        '# SMO_HAKKUN_PATCH_10A\n'
        f'prepackaged_source = "{_CODEBERG}" + prepackaged_source_tar_name\n'
        'def downloadAndExtractPrepackaged():\n'
        '    # SMO_HAKKUN_PATCH_10B: fail loudly.\n'
        '    result = subprocess.run(\n'
        "        ['curl', '-f', '-S', '-O', '-L', '--retry', '3', prepackaged_source])\n"
        '    if result.returncode != 0 or not os.path.exists(prepackaged_source_tar_name):\n'
        '        raise SystemExit("fail")\n'
    )
    script = _fake_hakkun(tmp_path, pre_10c)
    assert _run_patcher(tmp_path, monkeypatch) == 0
    upgraded = script.read_text(encoding="utf-8")
    assert "SMO_HAKKUN_PATCH_10C" in upgraded
    assert "--ssl-no-revoke" in upgraded
    compile(upgraded, str(script), "exec")


def test_repo_submodule_copy_is_patched_when_present():
    """The checked-out submodule (if initialized) must not still carry the
    dead GitHub URL after a build. Skips on a shallow checkout where
    switch-mod/sys was never initialized."""
    live = _REPO_ROOT / "switch-mod" / "sys" / "tools" / "setup_libcxx_prepackaged.py"
    if not live.exists():
        pytest.skip("switch-mod/sys submodule not initialized")
    text = live.read_text(encoding="utf-8")
    if "SMO_HAKKUN_PATCH_10A" not in text:
        pytest.skip("patch_hakkun.py has not been run against this checkout")
    assert 'prepackaged_source = "https://github.com/' not in text
    assert "SMO_HAKKUN_PATCH_10C" in text


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
