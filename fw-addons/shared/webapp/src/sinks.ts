// Two ways to show the frames:
// - WebCodecs onto a <canvas>: lowest latency, but browsers only offer it on https/localhost pages.
// - MSE (fragmented MP4) into a <video>: also works on the plain-http page a camera serves.
// A sink reports pictures through ok(), problems through fail(message, transient) (transient: rebuilding the pipeline
// may help) and asks for a key frame through wantKey() when it has to wait for one.
import { type Frame, codecString } from "./codec";
import * as mp4 from "./mp4";

export interface SinkEvents {
  ok: () => void;
  fail: (message: string, transient?: boolean) => void;
  wantKey: () => void;
}
export interface Sink {
  push(f: Frame): void;
  // the stream's format changed (a key frame with other parameter sets: resolution, codec, ...): the same player set
  // up again for it, so no new hardware decoder is needed (a phone has very few: Chrome on Android hung the whole tab
  // after a few quick changes when each one made a new player). false: this player cannot; make a new one.
  reformat(f: Frame): boolean;
  // how far behind live the picture is, in ms (MSE: buffered end - playhead; WebCodecs: frames waiting x frame time)
  lag(): number;
  close(): void;
}

const why = (f: Frame, codec: string): string => `This browser cannot play ${f.codec.toUpperCase()} (${codec}).` +
  (f.codec == "h265" ? " Try Safari, or Chrome/Edge with H.265 hardware decoding, or set this stream to H.264 under Video." : "");
const message = (e: unknown): string => (e instanceof Error ? e.message : String(e));

export function webcodecsSink(canvas: HTMLCanvasElement, { ok, fail, wantKey }: SinkEvents): Sink {
  let dec: VideoDecoder | undefined, state: "new" | "checking" | "ok" | "fail" = "new", waitKey = true, ts = 0, frameMs = 40;
  const setup = async (f: Frame): Promise<void> => {
    const codec = codecString(f.codec, f.data);
    if (!codec) return;
    const cfg: VideoDecoderConfig = { codec, optimizeForLatency: true };
    state = "checking";
    const support = await VideoDecoder.isConfigSupported(cfg).catch((): VideoDecoderSupport => ({ supported: false }));
    if (!support.supported) { state = "fail"; return fail(why(f, codec)); }
    dec = new VideoDecoder({
      output: (frame) => {
        if (canvas.width != frame.displayWidth) canvas.width = frame.displayWidth;
        if (canvas.height != frame.displayHeight) canvas.height = frame.displayHeight;
        canvas.getContext("2d")?.drawImage(frame, 0, 0);
        frame.close();
        ok();
      },
      error: (e) => fail("Decoder error: " + e.message, true),
    });
    dec.configure(cfg);
    state = "ok";
  };
  return {
    push(f) {
      if (state == "new" && f.key) void setup(f);
      if (state != "ok" || !dec) return;
      // each frame is drawn as soon as it is decoded; if the decoder falls behind, skip to the next key frame
      if (dec.decodeQueueSize > 3 && !waitKey) { waitKey = true; wantKey(); }
      if (waitKey && !f.key) return;
      waitKey = false;
      dec.decode(new EncodedVideoChunk({ type: f.key ? "key" : "delta", timestamp: ts, data: f.data }));
      frameMs = 1000 / (f.fps || 25);
      ts += frameMs * 1000;
    },
    reformat(f) {
      if (state == "new") return true; // not set up yet: push() sets it up from this very frame
      if (state != "ok" || !dec) return false;
      const codec = codecString(f.codec, f.data);
      if (!codec) return true;
      try { dec.configure({ codec, optimizeForLatency: true }); } catch { return false; }
      waitKey = true;
      return true;
    },
    lag: () => (dec ? dec.decodeQueueSize * frameMs : 0),
    close: () => { if (dec && dec.state != "closed") dec.close(); },
  };
}

// One fMP4 fragment per frame. Two things keep the delay low:
// - mp4.init gives H.264 an SPS that says "no reordering", or Chrome holds a full DPB of pictures (16 at level 5.1);
// - the playhead chases the live edge gently: 1.1x while more than 0.5 s behind, until back under 0.25 s, and a jump
//   only when more than 3 s behind. Chrome stalls when the buffer runs dry and then waits for about a second of
//   data, so a harder chase (it was 1.25x from 0.3 s and a jump at 1 s) caused the very stutter and lag it fought.
// Old data is removed only up to a key frame the playhead has passed: P-frames without their key frame are useless
// (MSE removes them too), and on a camera with a 10 s GOP the old trim emptied the whole buffer every 10 s.
// A new format goes into the same SourceBuffer: a new init segment (MSE allows one before any key frame), after a
// changeType() when the codec string changes.
type Queued = { data: Uint8Array<ArrayBuffer>; init?: boolean } | { mime: string };
export function mseSink(video: HTMLVideoElement, { ok, fail, wantKey }: SinkEvents): Sink {
  // iOS 17.1+ has only ManagedMediaSource (same API)
  const MS = (window as Window & { ManagedMediaSource?: typeof MediaSource }).ManagedMediaSource ?? window.MediaSource;
  let sb: SourceBuffer | undefined, mime = "", state: "new" | "opening" | "ok" | "fail" = "new", queue: Queued[] = [];
  let seq = 0, t = 0, waitKey = true, url = "", last = 0, gap = 0, keys: number[] = [], fast = false;
  const end = (): number => { const b = video.buffered; return b.length ? b.end(b.length - 1) : 0; };
  const lag = (): number => Math.max(0, end() - video.currentTime) * 1000;
  const chase = (): void => {
    const l = lag(), b = video.buffered;
    if (b.length && (l > 3000 || video.currentTime < b.start(0))) video.currentTime = Math.max(b.start(0), end() - 0.2);
    fast = l > 500 || (fast && l > 250);
    video.playbackRate = fast ? 1.1 : l < 150 ? 0.9 : 1;
  };
  const pump = (): void => {
    if (!sb || sb.updating) return;
    chase();
    const x = queue.shift();
    if (x) {
      try {
        if ("mime" in x) { sb.changeType(x.mime); return pump(); }
        sb.appendBuffer(x.data);
      } catch (e) { fail("Playback error: " + message(e), true); state = "fail"; }
      return;
    }
    const k = keys.filter((x) => x < video.currentTime - 1).pop(); // keep memory small (a few MB on a phone)
    if (k !== undefined && video.buffered.length && k > video.buffered.start(0) + 10) { keys = keys.filter((x) => x >= k); sb.remove(0, k); }
  };
  const setup = (f: Frame): void => {
    const ini = mp4.init(f);
    if (!ini) return;
    if (!MS || !MS.isTypeSupported(ini.mime)) { state = "fail"; return fail(why(f, ini.codec)); }
    state = "opening";
    mime = ini.mime;
    const ms = new MS();
    video.disableRemotePlayback = true;
    url = URL.createObjectURL(ms);
    video.src = url;
    ms.addEventListener("sourceopen", () => {
      const b = ms.addSourceBuffer(ini.mime);
      b.addEventListener("updateend", pump);
      sb = b;
      queue.unshift({ data: ini.data, init: true });
      state = "ok";
      pump();
      video.play().catch(() => {});
    });
    video.onplaying = ok;
    video.onerror = () => fail("Playback error: " + (video.error?.message || video.error?.code), true);
  };
  return {
    push(f) {
      if (state == "new" && f.key) setup(f);
      if (state == "fail" || state == "new") return;
      // too slow: skip to a key frame, keeping init segments and codec changes
      if (queue.length > 30 && !waitKey) { queue = queue.filter((x) => "mime" in x || x.init); waitKey = true; wantKey(); }
      if (waitKey && !f.key) return;
      waitKey = false;
      // duration = running average of the real frame interval, so playback speed follows the camera's actual rate
      // (the header's fps is the sensor rate: the R80X30-PQ says 25 and sends 12.5)
      const now = performance.now(), dt = Math.min(now - last, 1000);
      gap = !last ? 1000 / (f.fps || 25) : gap && seq > 1 ? gap * 0.9 + dt * 0.1 : dt;
      last = now;
      const d = Math.round(gap * mp4.TS / 1000);
      if (f.key) keys.push(t / mp4.TS);
      queue.push({ data: mp4.fragment(f, ++seq, t, d) });
      t += d;
      pump();
    },
    reformat(f) {
      if (state == "new") return true; // not set up yet: push() sets it up from this very frame
      if (state == "fail") return false;
      const ini = mp4.init(f);
      if (!ini) return true;
      if (ini.mime != mime) {
        // "opening": sb does not exist yet, so its changeType cannot be checked; a new player is simpler then
        if (!sb || typeof sb.changeType != "function" || !MS.isTypeSupported(ini.mime)) return false;
        queue.push({ mime: ini.mime });
        mime = ini.mime;
      }
      queue.push({ data: ini.data, init: true });
      waitKey = true;
      pump();
      return true;
    },
    lag,
    close() { video.onerror = null; video.removeAttribute("src"); video.load(); if (url) URL.revokeObjectURL(url); },
  };
}
