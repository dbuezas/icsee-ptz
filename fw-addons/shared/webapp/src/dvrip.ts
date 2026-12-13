// DVRIP (Sofia, TCP 34567) over the wsdvrip WebSocket bridge.
// Packet: 20-byte header (0xFF, version, 2 pad, session u32, sequence u32, 2 pad, msg id u16, length u32,
// all little endian) + body (JSON + "\n\0" for commands, binary for media, msg 1412).
import type { Frame } from "./codec";
import type { Json } from "./ui";
import { isObj, num, str } from "./json";

export const MSG = { login: 1000, keepalive: 1006, info: 1020, setConfig: 1040, getConfig: 1042, setTitle: 1046,
  getTitle: 1048, ability: 1360, ptz: 1400, monitorStart: 1410, monitorClaim: 1413, opMachine: 1450, timeQuery: 1452, forceIframe: 1562 } as const;
const OK = [100, 515, 603, 604];
const ERR: Record<number, string> = { 102: "Not supported", 103: "Illegal request", 105: "Not logged in", 106: "Wrong user or password",
  107: "No permission", 203: "Wrong password", 205: "User locked", 206: "Too many failed logins, try later" };

export type Stream = "Main" | "Extra";

// the pieces of one frame, split over several packets, as one array
const join = (parts: Uint8Array[]): Uint8Array => {
  const data = new Uint8Array(parts.reduce((n, x) => n + x.length, 0));
  parts.reduce((pos, x) => (data.set(x, pos), pos + x.length), 0);
  return data;
};

// An error that retrying cannot fix (wrong password, a firmware this page does not speak): no reconnect loop
export class FatalError extends Error {
  readonly fatal = true;
}
export const errorText = (x: unknown): string => (x instanceof Error ? x.message : String(x));

// the bridge that served this page (it serves the page and the WebSocket on the same port); ?ws=HOST:PORT for another
export const wsUrl = (): string => "ws://" + (new URLSearchParams(location.search).get("ws") || location.host) + "/";

interface Waiting { id: number; resolve: (j: Json) => void; reject: (e: Error) => void }

export class Dvrip {
  private session = 0;
  private seq = 0;
  private buf = new Uint8Array(0);
  private waiting: Waiting[] = []; // FIFO: replies come in order, reply id = request id + 1
  private ws: WebSocket | undefined;
  private alive: ReturnType<typeof setInterval> | undefined;
  private onMedia: ((b: Uint8Array) => void) | null = null;
  // the connection is gone (closed by the camera, the bridge, a refused keepalive, or close())
  onClose: ((e: Error) => void) | null = null;

  open(url = wsUrl()): Promise<void> {
    return new Promise((resolve, reject) => {
      const ws = (this.ws = new WebSocket(url));
      ws.binaryType = "arraybuffer";
      ws.onopen = () => resolve();
      ws.onerror = () => reject(new Error("Cannot reach the camera's DVRIP bridge (" + url + ")"));
      ws.onclose = () => this.fail(new Error("Connection closed"));
      ws.onmessage = (e: MessageEvent<ArrayBuffer>) => this.data(new Uint8Array(e.data));
    });
  }

  close(): void {
    clearInterval(this.alive);
    this.onMedia = null;
    if (this.ws) { this.ws.onclose = null; this.ws.close(); }
    this.fail(new Error("Closed"));
  }

  private fail(err: Error): void {
    clearInterval(this.alive);
    for (const w of this.waiting.splice(0)) w.reject(err);
    this.onClose?.(err);
  }

  // sub: header byte 13, the stream (0 Main, 1 Extra) for OPForceIframe; byte 12 (channel) stays 0
  private send(id: number, body: string | Uint8Array, sub = 0): void {
    const b = typeof body == "string" ? new TextEncoder().encode(body + "\n\0") : body;
    const p = new Uint8Array(20 + b.length), v = new DataView(p.buffer);
    p[0] = 255;
    v.setUint32(4, this.session, true);
    v.setUint32(8, this.seq++, true);
    p[13] = sub;
    v.setUint16(14, id, true);
    v.setUint32(16, b.length, true);
    p.set(b, 20);
    if (this.ws?.readyState == WebSocket.OPEN) this.ws.send(p);
    else this.fail(new Error("Not connected"));
  }

  // The bridge forwards TCP chunks as they come: reassemble packets from the byte stream.
  private data(chunk: Uint8Array): void {
    const all = new Uint8Array(this.buf.length + chunk.length);
    all.set(this.buf);
    all.set(chunk, this.buf.length);
    let o = 0;
    while (all.length - o >= 20) {
      const v = new DataView(all.buffer, o), n = v.getUint32(16, true);
      if (all.length - o < 20 + n) break;
      this.packet(v.getUint16(14, true), all.subarray(o + 20, o + 20 + n));
      o += 20 + n;
    }
    this.buf = all.slice(o);
  }

  private packet(id: number, body: Uint8Array): void {
    if (id == 1412) { this.onMedia?.(body); return; }
    const i = this.waiting.findIndex((w) => w.id + 1 == id);
    const w = this.waiting[i];
    if (!w) return; // unsolicited (alarms...)
    this.waiting.splice(i, 1);
    let end = body.length;
    while (end && (body[end - 1] == 0 || body[end - 1] == 10)) end--;
    if (!end) return w.reject(new FatalError("Empty reply: this firmware wants encrypted DVRIP, which this page does not speak"));
    // Sofia leaves raw control characters in some strings (the XM530's NetWork.Wifi "Auth" is binary junk), which
    // JSON.parse refuses: drop them (outside strings they are not valid JSON anyway; tab/CR/LF stay)
    const text = new TextDecoder().decode(body.subarray(0, end)).replace(/[\0-\x08\x0b\x0c\x0e-\x1f]/g, "");
    try { w.resolve(JSON.parse(text) as Json); } catch (x) { w.reject(x instanceof Error ? x : new Error(String(x))); }
  }

  private request(id: number, body: string): Promise<Json> {
    const reply = new Promise<Json>((resolve, reject) => this.waiting.push({ id, resolve, reject }));
    this.send(id, body);
    return reply;
  }

  // Send a command and wait for its reply (its `name` member if it has one, else the whole reply); throws on a bad Ret
  async call(id: number, name: string, data?: Json): Promise<Json> {
    const o: { [k: string]: Json } = { Name: name, SessionID: this.sid() };
    if (data !== undefined) o[name] = data;
    const j = await this.request(id, JSON.stringify(o));
    const ret = isObj(j) ? j.Ret : undefined;
    if (typeof ret == "number" && !OK.includes(ret)) throw new Error(ERR[ret] || `${name}: error ${ret}`);
    return isObj(j) && name in j ? (j[name] ?? null) : j;
  }
  // the same, with no reply expected (OPMonitor Start: its reply comes as media)
  private post(id: number, name: string, data: Json): void {
    this.send(id, JSON.stringify({ Name: name, SessionID: this.sid(), [name]: data }));
  }

  async login(user: string, hash: string): Promise<void> {
    const j = await this.request(MSG.login, JSON.stringify({ EncryptType: "MD5", LoginType: "DVRIP-Web", PassWord: hash, UserName: user }));
    const r = isObj(j) ? j : {}, ret = num(r.Ret);
    if (!OK.includes(ret)) throw new FatalError(ERR[ret] || "Login failed (" + (Number.isNaN(ret) ? "no reply code" : ret) + ")");
    this.session = parseInt(str(r.SessionID), 16) || 0;
    const every = (num(r.AliveInterval) || 20) * 1000 / 2;
    // a refused keepalive means the session is gone: close, so the owner's onClose reconnects
    this.alive = setInterval(() => this.call(MSG.keepalive, "KeepAlive").catch(() => this.ws?.close()), every);
  }

  private sid = (): string => "0x" + this.session.toString(16).toUpperCase().padStart(8, "0");

  // Ask for a key frame now (Sofia sends one 70-300 ms later and restarts its GOP), instead of waiting up to a whole
  // GOP (10 s on the R80X30-PQ). Fire and forget: the reply (1563) is ignored, and firmware without it ignores it.
  forceKey(stream: Stream): void {
    this.send(MSG.forceIframe, JSON.stringify({ Name: "OPForceIframe", SessionID: this.sid() }), stream == "Extra" ? 1 : 0);
  }

  get = (name: string): Promise<Json> => this.call(MSG.getConfig, name);
  set = (name: string, data: Json): Promise<Json> => this.call(MSG.setConfig, name, data);

  // Live video on this connection: each H.264/H.265 frame to onFrame, each G.711 A-law sound frame (0x1FA, codec 0x0E)
  // to onSound; frames of another codec, and info frames (0x1F9), are skipped
  async monitor(stream: Stream, onFrame: (f: Frame) => void, onSound?: (data: Uint8Array) => void): Promise<void> {
    const p = { Channel: 0, CombinMode: "NONE", StreamType: stream, TransMode: "TCP" };
    await this.call(MSG.monitorClaim, "OPMonitor", { Action: "Claim", Parameter: p });
    let cur: "I" | "J" | "P" | "A" | "X" | null = null, left = 0, parts: Uint8Array[] = [];
    let info: { codec: Frame["codec"] | null; fps: number; w: number; h: number } = { codec: null, fps: 0, w: 0, h: 0 };
    this.onMedia = (b) => {
      const v = new DataView(b.buffer, b.byteOffset, b.length);
      const at = (i: number): number => b[i] ?? 0;
      for (let o = 0; o < b.length; ) {
        if (!left) {
          if (b.length - o < 8) return; // lost sync: wait for the next packet start
          const t = v.getUint32(o); // big endian 0x000001FC..
          if ((t == 0x1fc || t == 0x1fe) && b.length - o >= 16) {
            info = { codec: at(o + 4) == 3 ? "h265" : at(o + 4) == 2 ? "h264" : null, fps: at(o + 5), w: at(o + 6) * 8, h: at(o + 7) * 8 };
            left = v.getUint32(o + 12, true); o += 16; cur = t == 0x1fc ? "I" : "J";
          } else if (t == 0x1fd) { left = v.getUint32(o + 4, true); o += 8; cur = "P"; }
          else if (t == 0x1fa || t == 0x1f9) { cur = t == 0x1fa && at(o + 4) == 0x0e ? "A" : "X"; left = v.getUint16(o + 6, true); o += 8; }
          else return; // lost sync: wait for the next packet start
          parts = [];
        }
        const n = Math.min(left, b.length - o);
        // video frames outlive this packet, so copy (slice); an audio frame is used now, inside onSound, so a view
        // (subarray) is enough and costs no allocation when the sound is off and the push is a no-op
        if (cur == "I" || cur == "P") parts.push(b.slice(o, o + n));
        else if (cur == "A") parts.push(b.subarray(o, o + n));
        o += n; left -= n;
        if (!left && cur == "A") onSound?.(parts.length == 1 ? parts[0]! : join(parts));
        if (!left && (cur == "I" || cur == "P") && info.codec) {
          onFrame({ codec: info.codec, fps: info.fps, w: info.w, h: info.h, key: cur == "I", data: join(parts) });
        }
      }
    };
    this.post(MSG.monitorStart, "OPMonitor", { Action: "Start", Parameter: p });
  }
}
