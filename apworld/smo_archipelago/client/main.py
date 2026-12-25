"""SMOClient entry point.

Invoked by the Archipelago Launcher's "Odyssey Decrypted Client" button via
the Component registration in `apworld/smo_archipelago/__init__.py`. Also
runnable standalone from inside the Archipelago checkout:

    python vendor/Archipelago/Launcher.py "Odyssey Decrypted Client" \\
        --connect localhost:38281 --name Mario

Three pieces share the event loop:
  - `server_loop(ctx)` — AP websocket (inherited from CommonClient).
  - The Switch TCP listener (started by `SwitchServer.start()` on port 17777;
    asyncio dispatches `_handle_client` per inbound connection).
  - `ctx.ui.async_run()` — Kivy main loop (when gui_enabled).

All three terminate when `ctx.exit_event` fires (Kivy close, /exit, Ctrl-C).
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

import Utils
from CommonClient import gui_enabled, get_base_parser, handle_url_arg, server_loop

from . import __version__, logging_setup
from .config import Config
from .context import SMOContext
from .datapackage import DataPackage
from .discovery import DEFAULT_DISCOVERY_PORT, DiscoveryResponder
from .energy_store import EnergyStore
from .maps import CaptureMap, ShineMap
from .protocol import KillMsg
from .save_binding import SaveBindingStore
from .state import BridgeState
from .switch_server import SwitchServer

log = logging.getLogger("SMO")
client_log = logging.getLogger("Client")  # Shown in the client window.


def _resolve_apworld_data() -> Path:
    """apworld data dir holds items.json / locations.json — used by
    DataPackage's classifier. Lives next to client/, which is one up
    from this file."""
    return Path(__file__).resolve().parent.parent / "data"


# Map-resolution helper lives in client/setup_state.py so it can be
# unit-tested without importing CommonClient / Utils (which the test
# fixture intentionally excludes — see conftest.py).
from .setup_state import _resolve_map_path


def _load_settings():
    """Read the SMOSettings group from `~/.archipelago/host.yaml`.

    Falls back to dataclass defaults when the apworld isn't importable
    (offline dev, missing custom_worlds install — neither expected in
    normal Launcher flow but the fallback keeps headless smoke tests
    happy)."""
    try:
        from .. import SMOWorld  # type: ignore[attr-defined]
        return SMOWorld.settings
    except Exception:
        log.warning("could not load SMOSettings; using built-in defaults")

        class _Defaults:
            switch_listen_host = "0.0.0.0"
            switch_listen_port = 17777
            shine_map_path = ""
            capture_map_path = ""
            deathlink_default = False

        return _Defaults()


def _settings_str(smo_settings, attr: str) -> str:
    """Read a settings attribute as a string, tolerating validation errors.

    Reading a `settings.UserFilePath` attribute triggers the host's path
    validation. On some Archipelago forks (notably MultiworldGG) an empty
    or relative path is resolved against the install root and the access
    raises FileNotFoundError when that root doesn't exist on disk (e.g.
    `C:\\Program Files\\MultiworldGG\\`). `getattr`'s default only catches
    AttributeError, so such an error would otherwise crash the whole client
    bootstrap. Treat any failure as "unset" — the bundled client/data/
    default then wins."""
    try:
        return str(getattr(smo_settings, attr, "")) or ""
    except Exception as exc:  # noqa: BLE001 — host validation can raise anything
        log.warning("could not read SMOSettings.%s (%s); using default", attr, exc)
        return ""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = get_base_parser(description="Odyssey Decrypted — SMO Archipelago Client")
    p.prog = "SMOClient"
    p.add_argument("url", nargs="?", help="Archipelago room link")
    p.add_argument("--name", default=None, help="AP slot name to connect as")
    p.add_argument("--config", type=Path, default=None,
                   help="Optional TOML config (legacy bridge format)")
    p.add_argument("--switch-host", default=None,
                   help="Bind address for the Switch TCP server (default 0.0.0.0)")
    p.add_argument("--switch-port", type=int, default=None,
                   help="Port for the Switch TCP server (default 17777)")
    p.add_argument("--shine-map", default=None,
                   help="Path to shine_map.json (default: client/data/shine_map.json)")
    p.add_argument("--capture-map", default=None,
                   help="Path to capture_map.json (default: client/data/capture_map.json)")
    p.add_argument("--deathlink", action="store_true", default=False,
                   help="Enable DeathLink")
    p.add_argument("--log-level", default=None, help="DEBUG|INFO|WARNING|ERROR")
    p.add_argument("--version", action="version", version=__version__)
    args = handle_url_arg(p.parse_args(argv), p)
    if args.url:
        # CommonClient returns the full authority, including credentials.
        args.connect = args.url.netloc.rsplit("@", 1)[-1]
    return args


async def _listen_for_switch(
    server: SwitchServer, discovery: DiscoveryResponder, port: int,
) -> None:
    """Open the Switch server, then answer discovery probes.

    While the port is taken, usually by a second client window, keep trying so
    that closing the other program is enough.
    """
    attempts = 0
    while True:
        try:
            await server.start()
            break
        except OSError as e:
            attempts += 1
            log.warning("cannot listen on port %d (attempt %d): %s", port, attempts, e)
            # The first failure can be a client that is still closing.
            if attempts == 2:
                client_log.error(
                    "Cannot open port %d, so the game cannot connect: %s. If another "
                    "Odyssey Decrypted Client is open, close it and this one takes over.",
                    port, e.strerror or e)
            await asyncio.sleep(3)
    if attempts >= 2:
        client_log.info("Port %d is open now. The game can connect.", port)
    await discovery.start()


async def main(args: argparse.Namespace) -> None:
    # Layered configuration: defaults < host.yaml SMOSettings < legacy
    # TOML config (--config, kept for backward compat) < CLI args.
    smo_settings = _load_settings()
    cfg = Config.load(args.config)
    # host.yaml settings overlay onto the defaults BEFORE TOML/CLI so
    # the user-set switch port / deathlink default are honored unless
    # explicitly overridden later in the chain.
    cfg.switch.listen_host = str(smo_settings.switch_listen_host)
    cfg.switch.listen_port = int(smo_settings.switch_listen_port)
    # UserFilePath stringifies to cwd when unset — treat anything pointing
    # at a directory or the AP root as unset so the client/data/ default
    # wins instead of trying to read a json file out of a directory.
    for attr, cfg_field in (("shine_map_path", "shine_map_path"),
                            ("capture_map_path", "capture_map_path")):
        raw = _settings_str(smo_settings, attr)
        if raw and Path(raw).is_file():
            setattr(cfg.bridge, cfg_field, raw)
    if bool(smo_settings.deathlink_default):
        cfg.deathlink.enabled = True

    cfg.apply_overrides(
        ap_addr=args.connect,
        slot=args.name,
        log_level=args.log_level,
    )
    if args.switch_host:
        cfg.switch.listen_host = args.switch_host
    if args.switch_port:
        cfg.switch.listen_port = args.switch_port
    if args.shine_map:
        cfg.bridge.shine_map_path = args.shine_map
    if args.capture_map:
        cfg.bridge.capture_map_path = args.capture_map
    if args.deathlink:
        cfg.deathlink.enabled = True
    # CLI --password beats env beats config.
    if args.password:
        cfg.ap.password = args.password

    logging_setup.setup(cfg.bridge.log_level)
    log.info("SMOClient %s starting", __version__)
    log.info(
        "AP target: %s:%d slot=%r",
        cfg.ap.host, cfg.ap.port, cfg.ap.slot,
    )
    log.info(
        "Switch listen: %s:%d",
        cfg.switch.listen_host, cfg.switch.listen_port,
    )
    log.info("DeathLink: %s", "ENABLED" if cfg.deathlink.enabled else "disabled")

    # ----- Shared services
    state = BridgeState()
    state.slot = cfg.ap.slot

    # DataPackage loads items.json + locations.json category metadata so
    # `classify_item("Cascade Kingdom Power Moon")` returns MOON instead of
    # OTHER. Filesystem path works for loose-source dev; for the Launcher
    # case the apworld is loaded from a .apworld zip whose internal paths
    # don't resolve via Path.exists(), so we fall back to package-based
    # loading via importlib.resources.
    apworld_data = _resolve_apworld_data()
    if apworld_data.exists():
        dp = DataPackage(apworld_data_dir=apworld_data)
    else:
        # __package__ is "worlds.odyssey_decrypted.client" (zip — Archipelago imports
        # the apworld as `worlds.<zip_stem>`, and our zip is
        # `odyssey_decrypted.apworld`) or "smo_archipelago.client" (loose source on
        # sys.path — the in-repo folder kept its historical name). Either way
        # the parent is the apworld root that holds data/items.json +
        # data/locations.json.
        apworld_pkg = (__package__ or "client").rsplit(".", 1)[0] or "odyssey_decrypted"
        log.info(
            "apworld data dir %s not on filesystem; loading from package %r",
            apworld_data, apworld_pkg,
        )
        dp = DataPackage(apworld_package=apworld_pkg)

    # Shine + Capture maps: same loose/zip split as DataPackage above.
    # The zip-shipped versions are loaded via importlib.resources; the
    # filesystem path takes precedence when present (and honors any
    # host.yaml override via cfg.bridge.shine_map_path).
    apworld_pkg = (__package__ or "client").rsplit(".", 1)[0] or "smo"
    shine_fs = _resolve_map_path(cfg.bridge.shine_map_path, "shine_map.json")
    if shine_fs is not None:
        shine_map = ShineMap(shine_fs)
    else:
        shine_map = ShineMap.from_package(apworld_pkg, "shine_map.json")
    capture_fs = _resolve_map_path(cfg.bridge.capture_map_path, "capture_map.json")
    if capture_fs is not None:
        capture_map = CaptureMap(capture_fs)
    else:
        capture_map = CaptureMap.from_package(apworld_pkg, "capture_map.json")

    # ----- Context
    # `server_addr` is the prefill for the GUI's Connect bar (via
    # CommonContext.suggested_address → kvui's connect_layout). When
    # cfg.ap.host is empty (no TOML, no --connect), we pass None so
    # suggested_address falls through to CommonClient's persistent
    # `last_server_address` — i.e. the bar pre-fills with the last server
    # the user successfully connected to, matching every other AP client.
    # We do NOT use it to auto-dial on launch — that's gated below on an
    # explicit `--connect`. Without that gate, every launch would hammer
    # whatever default the user has configured before they've touched
    # anything, which surfaces as "Connection refused" against any server
    # that isn't actually up.
    server_addr = f"{cfg.ap.host}:{cfg.ap.port}" if cfg.ap.host else None
    ctx = SMOContext(
        server_addr,
        cfg.ap.password or None,
        state=state,
        datapackage=dp,
        shine_map=shine_map,
        capture_map=capture_map,
        deathlink_enabled=cfg.deathlink.enabled,
        hud_overlay_enabled=cfg.bridge.hud_overlay,
        # M-color: thread the ColorsConfig in so LocationInfo handling can
        # derive per-shine palette indices and push them to the Switch.
        colors_config=cfg.colors,
        # Threaded through so SMOContext.reload_maps can re-run the same
        # `_resolve_map_path` precedence on AP-Connect (sentinel-driven)
        # or on the first missed shine lookup (force=True). Without these,
        # a user who runs the setup wizard while SMOClient is open keeps
        # the empty maps loaded at startup and can receive items but never
        # send moon checks — see CLAUDE.md "Status" and the 2026-05-23
        # bridge logs that prompted this fix.
        shine_map_path=cfg.bridge.shine_map_path,
        capture_map_path=cfg.bridge.capture_map_path,
    )
    ctx.auth = cfg.ap.slot or None

    ctx.save_bindings = SaveBindingStore()

    # ----- SwitchServer
    sw = SwitchServer(
        host=cfg.switch.listen_host,
        port=cfg.switch.listen_port,
        state=state,
        on_check=lambda msg: ctx.report_check(
            kind=msg.get("kind", "moon"),
            kingdom=msg.get("kingdom"),
            shine_id=msg.get("shine_id"),
            cap=msg.get("cap"),
            stage_name=msg.get("stage_name"),
            object_id=msg.get("object_id"),
            shine_uid=msg.get("shine_uid"),
            hack_name=msg.get("hack_name"),
        ),
        on_goal=ctx.report_credits,
        on_ready=ctx.effects.on_switch_ready,
        on_effect_done=ctx.effects.on_effect_done,
        on_coin_delta=ctx.effects.on_coin_delta,
        on_death=ctx.report_death,
        # `sweep_kingdom_on_exit` slot option: Odyssey departures arrive as
        # `kingdom_exit` wire messages; ctx sends the departed kingdom's
        # remaining AP locations when the option is on (no-op otherwise).
        on_kingdom_exit=ctx.sweep_kingdom_on_exit,
        deathlink_enabled=cfg.deathlink.enabled,
        hud_overlay_enabled=cfg.bridge.hud_overlay,
        compose_moon_label=ctx.compose_moon_label_for_location,
        # M6 phase D: route incoming PaySnapshotMsg through ctx. The
        # handler folds per-kingdom PayShineNum into BridgeState and
        # re-derives outstanding via compute_outstanding(); ctx pushes
        # the resulting OutstandingMsg back to the Switch. The HELLO
        # handler also snapshots current outstanding via
        # get_outstanding_entries, BUT defers when compute_outstanding
        # returns None (no PaySnapshotMsg has arrived yet).
        on_pay_snapshot=ctx.apply_pay_snapshot_from_switch,
        get_outstanding_entries=ctx._outstanding_entries_for_switch,
        # Capturesanity replay: when slot_data.capturesanity == 0 the AP
        # server never sends Capture items, so SwitchServer synthesizes
        # one per known cap at HELLO time to unlock the bitset. Default
        # capturesanity_enabled=True keeps current behavior until
        # SMOContext flips it via set_capturesanity_enabled() on Connected.
        get_all_captures=capture_map.iter_all,
        # M6 phase C reconcile — gate snapshot dispatch on AP datapackage
        # availability so a Switch HELLO that races the AP handshake doesn't
        # drop every snapshot entry as "no AP id for location".
        is_ap_ready=ctx.is_ap_ready,
        # M6 phase C reconcile — synthesize a Cappy bubble for each moon
        # collected during the bridge-offline window so the player learns
        # what AP credited them with (normal cutscene-label substitution
        # missed its window while disconnected).
        build_reconcile_cappy_item=ctx.build_reconcile_cappy_item,
        # M6 phase C reconcile + /confirm_snapshot gate — snapshot of
        # currently-checked AP loc_ids, captured once before each drain.
        # See SMOContext.already_checked_loc_ids for the union semantics
        # (server state ∪ local-session state) and the bug history.
        get_already_checked_loc_ids=ctx.already_checked_loc_ids,
        # /confirm_snapshot gate — pure resolution of a single snapshot
        # entry into its AP loc_id without I/O / state mutation. Lets the
        # gate count how many entries would credit a NEW AP location and
        # therefore should be held for operator confirmation. Without this
        # the gate falls back to legacy auto-confirm (pre-2026-05-23
        # behavior — every snapshot forwarded immediately).
        resolve_entry_to_loc_id=ctx.resolve_entry_to_loc_id,
        # /confirm_snapshot gate — combined with the snapshot's
        # `goal_reached` meta to decide whether a goal-reaching snapshot is
        # a fresh goal (hold) or a redundant reconfirmation of one we
        # already shipped (auto-confirm).
        is_goal_finished=lambda: ctx.goal_already_reported() or not ctx.credits_are_goal(),
        # Version policing: compared against the Switch mod's HELLO mod_ver.
        # Mismatch refuses the connection with a clear hello_ack(ok=false)
        # + an [version mismatch] log line surfaced in the Kivy UI naming
        # both versions, so the user knows which side to update.
        client_ver=__version__,
        # Capture-table drift policing: compared against the Switch mod's HELLO
        # cap_table_hash (baked into capture_table.h by sync_capture_table.py).
        cap_table_hash=dp.cap_table_hash,
        # Runtime lookup tables pushed after HELLO so prebuilt Switch binaries
        # (compiled in CI without local NSP maps) work with zero local compile.
        get_capture_table=ctx.build_capture_table_for_switch,
        get_shine_table_rows=ctx.build_shine_table_for_switch,
        # Persisted seed-to-save binding store under %APPDATA%/SMOArchipelago/.
        save_bindings=ctx.save_bindings,
    )
    ctx.switch = sw
    ctx.effects.energy_store = EnergyStore()
    # M-color: ApClient → SwitchServer palette callback. Wired post-
    # construction so SMOContext doesn't need a reference at __init__.
    ctx.send_shine_scouts = sw.send_shine_scouts

    # ----- Async tasks
    # start() returns once the listening socket is bound; asyncio drives
    # _handle_client in the background per-connection. No separate
    # serve_forever task needed (and having one creates a shutdown race:
    # cancelling it triggers Server.__aexit__ -> wait_closed(), which on
    # Python 3.12+ blocks until every active client connection drops).
    #
    # UDP discovery responder. Switches probe 127.0.0.1:17776 (Ryujinx-
    # on-same-host), then broadcast 255.255.255.255:17776 (normal LAN),
    # then any baked-in fallback IP. Replies advertise our TCP port +
    # the LAN IP a peer should connect to. Bind failure (port in use)
    # is non-fatal — Switches with a baked-in IP still TCP-connect.
    # Started after the Switch server, so it never advertises a dead port.
    discovery = DiscoveryResponder(
        tcp_port=cfg.switch.listen_port,
        get_seed=lambda: state.seed,
        port=DEFAULT_DISCOVERY_PORT,
    )
    listen_task = asyncio.create_task(
        _listen_for_switch(sw, discovery, cfg.switch.listen_port), name="switch-listen")
    # AP connection is opt-in. A Launcher click (which passes no args)
    # leaves AP disconnected — the user clicks Connect / types /connect
    # when ready. The Connect bar is prefilled from server_addr via
    # CommonContext.suggested_address so the user just has to confirm.
    if args.connect:
        asyncio.create_task(ctx.connect(), name="initial-connect")
    update_task = asyncio.create_task(_check_for_updates(), name="update-check")

    if gui_enabled:
        ctx.run_gui()
    ctx.run_cli()

    try:
        await ctx.exit_event.wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        log.info("shutdown requested")
    finally:
        # sw.stop() closes every Switch writer first (so wait_closed can
        # return) and then closes the listener. Order matters: do this
        # before ctx.shutdown() so any tasks still in flight on the asyncio
        # loop have a chance to wind down cleanly.
        update_task.cancel()
        listen_task.cancel()
        await sw.stop()
        discovery.stop()
        await ctx.shutdown()


_RELEASES_API = "https://api.github.com/repos/Decryptu/odyssey-decrypted/releases/latest"


def _parse_semver(raw: str) -> tuple[int, int, int] | None:
    if not raw:
        return None
    core = raw.strip().lstrip("vV").split("-", 1)[0].split("+", 1)[0]
    parts = core.split(".")
    if len(parts) < 2:
        return None
    try:
        return (int(parts[0]), int(parts[1]), int(parts[2]) if len(parts) >= 3 else 0)
    except ValueError:
        return None


def _fetch_latest_release(current: str) -> tuple[str, str] | None:
    import json as _json
    import urllib.request as _req

    request = _req.Request(
        _RELEASES_API,
        headers={
            "User-Agent": f"OdysseyDecrypted/{current}",
            "Accept": "application/vnd.github+json",
        },
    )
    with _req.urlopen(request, timeout=8) as resp:
        data = _json.loads(resp.read().decode("utf-8"))
    if data.get("draft") or data.get("prerelease"):
        return None
    tag = str(data.get("tag_name") or "").strip().lstrip("vV")
    url = str(data.get("html_url") or "").strip()
    cand = _parse_semver(tag)
    curr = _parse_semver(current)
    if cand and curr and cand > curr:
        return (tag, url)
    return None


async def _check_for_updates() -> None:
    from . import __version__ as _ver

    try:
        result = await asyncio.to_thread(_fetch_latest_release, _ver)
    except Exception as exc:
        log.debug("update check skipped: %s", exc)
        return
    if not result:
        return
    latest, url = result
    msg = f"Update available: Odyssey Decrypted v{latest} (you have v{_ver}) — {url}"
    log.info(msg)
    logging.getLogger("Client").info(msg)


def launch(*launch_args: str) -> None:
    """Launcher entry point. Called from the Component's `launch_client`."""
    # Always pass the explicit list — never fall through to sys.argv. When
    # the Launcher invokes us via a `.odysseyap` file association, AP's
    # outer argv still holds the file path; falling through would feed it
    # to our argparse, which doesn't know about that positional and bails
    # with SystemExit(2). `parse_args([])` is the safe no-args case.
    args = parse_args(list(launch_args))
    # Utils.init_logging is the standard hook other in-AP clients call so
    # log files land in the standard place under Archipelago/logs/.
    Utils.init_logging("SMOClient", exception_logger="Client")
    try:
        asyncio.run(main(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":  # pragma: no cover
    launch(*sys.argv[1:])
