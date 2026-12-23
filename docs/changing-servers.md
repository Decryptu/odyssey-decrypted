# Changing servers, slots, and your PC

There are two categories of "I want to change something" — they have very
different costs. Knowing which is which saves time.

## TL;DR

| What you want to change | Rebuild required? | How |
|---|---|---|
| AP server address (host:port) | **No.** | Connect SMO Client like any other AP client. |
| AP slot name | **No.** | Same as above. |
| AP password | **No.** | Same as above. |
| Switch listen port (PC side) | **No.** | Edit `host.yaml` or pass `--switch-port`. |
| Your PC's LAN IP | **No** — runtime UDP discovery probes loopback, the Switch's local `/24` subnet, and common home subnets automatically. | Ensure your firewall allows inbound UDP 17776 and TCP 17777. |
| Switching to a different PC | **Yes.** Set up on the new PC. | Run the wizard on the new PC. |

## Per-session: server, slot, password

These all live in SMO Client's runtime configuration — connect like any
other Archipelago client. The Switch mod doesn't know or care about them,
so changing them never requires a rebuild.

## Per-machine: your PC's LAN IP

**This does not require a rebuild.** On boot the mod probes
`127.0.0.1:17776` (for same-PC emulators) and then sweeps the Switch's
local `/24` subnet (plus the build-time `BRIDGE_HOST` subnet if configured
and five common home subnets) over UDP port 17776. SMO Client replies with
its current LAN IP and TCP port. As long as your firewall lets inbound UDP
17776 and TCP 17777 through, the Switch finds your PC regardless of which
DHCP lease or `/24` LAN it's on.

### When you *do* still need to re-run setup

- You switched to a different PC to run SMO Client (so the new PC needs
  its own local moon/capture extraction).
- You upgraded to a new Odyssey Decrypted release and need to deploy the
  updated `subsdk9` + `main.npdm`.
- You are building from source and want `BRIDGE_HOST` to seed a specific
  `/24` subnet on a non-standard network.

### Quickest path

1. Open SMO Client from the Archipelago Launcher (click "Odyssey Decrypted Client" in
   the Clients list).
2. Type `/setup` in the command bar.
3. The wizard opens in a fresh window. Walk forward — you can usually
   skip-by-rechecking the prereqs and extraction pages (their outputs are
   cached at `%APPDATA%/SMOArchipelago/data/`). The wizard auto-detects
   your current LAN IP silently and bakes it as the new fallback.
4. Restart your Switch / Ryujinx so it picks up the new module.

### What the wizard does behind the scenes

`cmake` reconfigures with the detected IP, recompiles, and re-deploys the
resulting `subsdk9` to the same destination you picked originally (SD card
or Ryujinx). Build takes about a minute.

## Per-machine: deploy target (SD ↔ Ryujinx)

If you developed against Ryujinx and now want to play on a real Switch (or
vice versa), re-run setup and pick the other deploy target. **No rebuild
needed** — the build artifacts (`subsdk9`, `main.npdm`, `ap_config.json`)
are the same bytes for both targets. The wizard remembers your last choice
in `%APPDATA%/SMOArchipelago/setup_state.json`, so subsequent re-runs
default to that target.

## What never needs a rebuild

Nothing else does. Items, locations, regions, options, the apworld's
internal logic — those all live in the apworld zip, which is loaded fresh
every time SMO Client or AP-server starts. Update the apworld by replacing
the file in `custom_worlds/` and restarting.

A Switch-mod **wire-protocol** change (rare; new message types added
between SMO Archipelago releases) does require both an updated SMO Client
AND a re-deployed Switch module. The wizard's `/setup` flow handles both
in one shot.
