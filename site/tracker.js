// Live tracking for the moon map: a read-only Archipelago room connection, or a spoiler log.

export const GAME = "Odyssey Decrypted";
const DEFAULT_PORT = 38281;
const RETRY_DELAYS = [2, 5, 10, 20, 30];
const MIN_VERSION = { major: 0, minor: 5, build: 0, class: "Version" };

function isLocalHost(host) {
  return /^(localhost|127\.\d+\.\d+\.\d+|\[::1\])$/i.test(host);
}

/** WebSocket URLs to try for what a player typed, such as `archipelago.gg:38281` or `/connect localhost`. */
export function roomUrls(address, securePage) {
  const text = address.trim().replace(/^\/connect\s+/i, "").replace(/\/+$/, "");
  if (!text) throw new Error("Enter the room address, such as archipelago.gg:38281.");
  if (/^wss?:\/\//i.test(text)) {
    const url = new URL(text);
    if (url.username || url.password) throw new Error("Enter the room password in the Password field.");
    return [url.href];
  }
  if (/^[a-z][a-z0-9+.-]*:\/\//i.test(text)) {
    throw new Error("Enter the room address shown on the room page, such as archipelago.gg:38281.");
  }
  const url = new URL(`ws://${text}`);
  if (!url.hostname || url.username || url.password || url.pathname !== "/" || url.search || url.hash) {
    throw new Error("Enter the room address shown on the room page, such as archipelago.gg:38281.");
  }
  const port = url.port || (/:0*80$/.test(text) ? 80 : DEFAULT_PORT);
  const host = `${url.hostname}:${port}`;
  // An https page may only open secure sockets, except to this computer.
  if (securePage && !isLocalHost(url.hostname)) return [`wss://${host}/`];
  return [`wss://${host}/`, `ws://${host}/`];
}

function newestVersion(a, b) {
  for (const key of ["major", "minor", "build"]) {
    if ((a[key] ?? 0) !== (b[key] ?? 0)) return (a[key] ?? 0) > (b[key] ?? 0) ? a : b;
  }
  return a;
}

function uuid() {
  if (globalThis.crypto?.randomUUID) return crypto.randomUUID();
  return Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16)).join("");
}

const refusals = {
  InvalidSlot: "No player with that slot name is in this room. Slot names are case-sensitive.",
  InvalidGame: `That slot is not an ${GAME} slot.`,
  IncompatibleVersion: "This room runs an Archipelago version the map cannot follow.",
  InvalidPassword: "The room password is wrong.",
  InvalidItemsHandling: "The room refused the tracker connection.",
};

/**
 * A read-only connection to one slot. It never sends checks or items; it only listens.
 * Everything is keyed by location name. `onChange(state)` gets
 * { slotName, checked: Set<name>, missing: Set<name>, items: Map<name, text>, recent: name[] }.
 * `onStatus(kind, message)` reports "connecting", "connected", "retrying", "error" or "closed".
 */
export class RoomTracker {
  constructor({ onChange, onStatus }) {
    this.onChange = onChange;
    this.onStatus = onStatus;
    this.socket = null;
    this.stopped = true;
  }

  connect(address, slot, password, securePage) {
    this.disconnect(false);
    this.urls = roomUrls(address, securePage);
    this.secureOnly = securePage && !isLocalHost(new URL(this.urls[0]).hostname);
    this.slot = slot.trim();
    if (!this.slot) throw new Error("Enter your slot name.");
    this.password = password;
    this.stopped = false;
    this.attempt = 0;
    this.everConnected = false;
    this.open(0);
  }

  disconnect(report = true) {
    this.stopped = true;
    clearTimeout(this.retryTimer);
    const socket = this.socket;
    this.socket = null;
    if (socket) {
      socket.onclose = socket.onerror = socket.onmessage = socket.onopen = null;
      socket.close();
    }
    if (report) this.onStatus("closed", "Disconnected from the room.");
  }

  open(index) {
    const url = this.urls[index];
    this.onStatus("connecting", `Connecting to ${new URL(url).host}…`);
    let opened = false;
    let socket;
    try {
      socket = new WebSocket(url);
    } catch {
      this.failed(index, false);
      return;
    }
    this.socket = socket;
    socket.onopen = () => { opened = true; };
    socket.onmessage = event => {
      let packets;
      try { packets = JSON.parse(event.data); } catch { return; }
      if (!Array.isArray(packets)) return;
      for (const packet of packets) {
        if (this.socket !== socket) return;
        this.receive(packet);
      }
    };
    socket.onerror = () => {};
    socket.onclose = () => {
      if (this.socket !== socket) return;
      this.socket = null;
      this.failed(index, opened);
    };
  }

  failed(index, opened) {
    if (this.stopped) return;
    // A secure socket that never opened may just mean a plain-socket room: try the next form.
    if (!opened && !this.everConnected && index + 1 < this.urls.length) {
      this.open(index + 1);
      return;
    }
    if (!this.everConnected) {
      this.stopped = true;
      this.onStatus("error", opened
        ? "The room closed the connection."
        : "Could not reach the room. Check the address and port, and that the room is still running."
          + (this.secureOnly ? " From this page the room must also accept secure connections, as archipelago.gg does." : ""));
      return;
    }
    const delay = RETRY_DELAYS[Math.min(this.attempt++, RETRY_DELAYS.length - 1)];
    this.onStatus("retrying", `Connection lost. Reconnecting in ${delay} s…`);
    this.retryTimer = setTimeout(() => {
      if (!this.stopped) this.open(Math.max(0, this.urls.indexOf(this.liveUrl)));
    }, delay * 1000);
  }

  send(packet) {
    if (this.socket?.readyState === WebSocket.OPEN) this.socket.send(JSON.stringify([packet]));
  }

  receive(packet) {
    switch (packet?.cmd) {
      case "RoomInfo": return this.roomInfo(packet);
      case "Connected": return this.connected(packet);
      case "ConnectionRefused": return this.stop((packet.errors ?? []).map(e => refusals[e] ?? `The room refused the connection (${e}).`).join(" ") || "The room refused the connection.");
      case "DataPackage": return this.dataPackage(packet);
      case "LocationInfo": return this.locationInfo(packet);
      case "RoomUpdate": return this.roomUpdate(packet);
      default: return undefined;
    }
  }

  roomInfo(packet) {
    if (packet.password && !this.password) {
      this.stop("This room needs a password.");
      return;
    }
    this.serverVersion = packet.version ?? MIN_VERSION;
    this.send({
      cmd: "Connect",
      game: GAME,
      name: this.slot,
      password: this.password || null,
      uuid: uuid(),
      version: newestVersion(MIN_VERSION, this.serverVersion),
      items_handling: 0,
      tags: ["Tracker"],
      slot_data: false,
    });
  }

  stop(message) {
    this.disconnect(false);
    this.onStatus("error", message);
  }

  connected(packet) {
    const own = packet.slot_info?.[packet.slot];
    if (own?.game && own.game !== GAME) {
      this.stop(`That slot plays ${own.game}, not ${GAME}.`);
      return;
    }
    this.ownSlot = packet.slot;
    this.liveUrl = this.socket.url;
    this.everConnected = true;
    this.attempt = 0;
    this.players = new Map((packet.players ?? [])
      .filter(p => p.team === packet.team)
      .map(p => [p.slot, p.alias || p.name]));
    this.slotGames = new Map(Object.entries(packet.slot_info ?? {}).map(([s, info]) => [Number(s), info.game]));
    this.checkedIds = new Set(packet.checked_locations ?? []);
    this.missingIds = new Set(packet.missing_locations ?? []);
    this.itemsById = new Map();
    this.itemNames = new Map();
    this.locationNames = null;
    this.onStatus("connected", `Following ${this.players.get(this.ownSlot) ?? this.slot} live.`);
    this.send({ cmd: "GetDataPackage", games: [...new Set(this.slotGames.values())] });
  }

  dataPackage(packet) {
    for (const [game, data] of Object.entries(packet.data?.games ?? {})) {
      this.itemNames.set(game, new Map(Object.entries(data.item_name_to_id ?? {}).map(([n, id]) => [id, n])));
      if (game === GAME) {
        this.locationNames = new Map(Object.entries(data.location_name_to_id ?? {}).map(([n, id]) => [id, n]));
      }
    }
    if (!this.locationNames) {
      this.stop("The room did not send this world's location names.");
      return;
    }
    // Scout every location of the slot so hovering a moon shows what it holds.
    this.send({ cmd: "LocationScouts", locations: [...this.checkedIds, ...this.missingIds], create_as_hint: 0 });
    this.changed([]);
  }

  locationInfo(packet) {
    for (const item of packet.locations ?? []) {
      const game = this.slotGames.get(item.player);
      const name = this.itemNames.get(game)?.get(item.item) ?? `Item ${item.item}`;
      const owner = item.player === this.ownSlot ? "" : this.players.get(item.player) ?? `Player ${item.player}`;
      this.itemsById.set(item.location, owner ? `${name} (${owner})` : name);
    }
    this.changed([]);
  }

  roomUpdate(packet) {
    const fresh = (packet.checked_locations ?? []).filter(id => !this.checkedIds.has(id));
    if (!fresh.length) return;
    for (const id of fresh) {
      this.checkedIds.add(id);
      this.missingIds.delete(id);
    }
    this.changed(fresh);
  }

  changed(recentIds) {
    if (!this.locationNames) return;
    const name = id => this.locationNames.get(id);
    const items = new Map();
    for (const [id, text] of this.itemsById) if (name(id)) items.set(name(id), text);
    this.onChange({
      slotName: this.players.get(this.ownSlot) ?? this.slot,
      checked: new Set([...this.checkedIds].map(name).filter(Boolean)),
      missing: new Set([...this.missingIds].map(name).filter(Boolean)),
      items,
      recent: recentIds.map(name).filter(Boolean),
    });
  }
}

/**
 * Reads an Archipelago spoiler log. Returns [{ name, items: Map(locationName -> item) }]
 * for every player of this world, keeping only locations in `known`.
 */
export function parseSpoiler(text, known) {
  const lines = text.replace(/\r\n?/g, "\n").split("\n");
  const players = [];
  let current = null;
  let index = 0;
  for (; index < lines.length; index++) {
    const line = lines[index];
    if (/^Locations:\s*$/.test(line)) break;
    const player = line.match(/^Player \d+: (.+)$/);
    if (player) current = { name: player[1].trim(), game: "" };
    const game = line.match(/^Game:\s+(.+)$/);
    if (game) {
      current ??= { name: "", game: "" };
      current.game = game[1].trim();
      players.push(current);
      current = null;
    }
  }
  if (index >= lines.length) throw new Error("This file has no Locations section. Open the Spoiler.txt from the seed's output.");
  const ours = players.filter(p => p.game === GAME);
  if (!ours.length) throw new Error(`No ${GAME} player is in this spoiler log.`);
  const multi = players.length > 1;
  const byName = new Map(ours.map(p => [p.name, { name: p.name, items: new Map() }]));
  const playersBySuffix = ours.map(({ name }) => [name, ` (${name})`])
    .sort((a, b) => b[1].length - a[1].length);
  for (index++; index < lines.length; index++) {
    const line = lines[index];
    if (!line.trim()) continue;
    if (/^[A-Z][A-Za-z ]*:\s*$/.test(line)) break;
    const entry = splitEntry(line, multi, playersBySuffix, known);
    if (entry) byName.get(entry.player).items.set(entry.location, entry.item);
  }
  const result = [...byName.values()].filter(p => p.items.size);
  if (!result.length) throw new Error("None of this log's locations are on the map. Is it from a different world version?");
  return result;
}

// "Location (Player): Item (Player)" in a multiworld, "Location: Item" alone. Names contain ": ".
function splitEntry(line, multi, playersBySuffix, known) {
  let at = line.indexOf(": ");
  while (at !== -1) {
    const left = line.slice(0, at);
    const item = line.slice(at + 2).trim();
    if (multi) {
      for (const [player, suffix] of playersBySuffix) {
        if (!left.endsWith(suffix)) continue;
        const location = left.slice(0, -suffix.length);
        if (known.has(location)) {
          return { player, location, item: item.endsWith(suffix) ? item.slice(0, -suffix.length) : item };
        }
      }
    } else if (known.has(left)) {
      return { player: playersBySuffix[0][0], location: left, item };
    }
    at = line.indexOf(": ", at + 2);
  }
  return null;
}
