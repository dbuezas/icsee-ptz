import { createSignal, createEffect, onCleanup, Show, type JSX } from "solid-js";
import { auth, connect, device, loggedIn, connError, visible, backoff } from "./state";
import { webcodecsSink, mseSink } from "./sinks";
import { paramSets, type Frame } from "./codec";
import { FatalError, errorText, type Dvrip, type Stream } from "./dvrip";
import { str } from "./json";
import { DigitalPTZ } from "./digital-ptz";
import { Icon } from "./ui";
import { SoundPlayer } from "./audio";

// Live video: its own DVRIP connection (Monitor claim); frames go to a WebCodecs or MSE sink (sinks.ts).
// Wanted state: logged in, playing, page visible, a stream chosen. One effect builds the pipeline (connection, login,
// stream claim, sink) from it and tears it down when any of it changes; the stream stops while the page is hidden.
// Self-healing: when the pipeline dies (connection closed, no frame for 3 s, decoder/MSE error) it is torn down and
// the effect runs again after a backoff (1, 2, 4 ... 10 s; reset by the first picture), by bumping `attempt`.
// The picture zooms and pans with gestures (digital-ptz.ts); props.children are overlays (the PTZ joystick).
// Sound: off at each page load (a browser plays sound only after a click); the speaker button makes the player, and
// the stream's sound frames go to it while it exists (audio.ts). The stream carries sound only with "Audio" on in the
// Video tab; if none comes, the stats say so.
export default function Live(props: { children?: JSX.Element }) {
  const [stream, setStream] = createSignal<Stream>(localStorage.getItem("stream") == "Extra" ? "Extra" : "Main");
  const [playing, setPlaying] = createSignal(localStorage.getItem("playing") != "0");
  const [attempt, setAttempt] = createSignal(0);
  const [status, setStatus] = createSignal("");
  const [stats, setStats] = createSignal("");
  const [mode, setMode] = createSignal<"video" | "canvas">("video");
  const [player, setPlayer] = createSignal<SoundPlayer | null>(null);
  const toggleSound = () => {
    const p = player();
    if (p) { p.close(); setPlayer(null); return; }
    const n = new SoundPlayer();
    setPlayer(n);
    void n.resume();
  };
  onCleanup(() => player()?.close());
  // full screen: the browser's state (Fullscreen API), or, where a page cannot go full screen (iPhone), a CSS one
  const [full, setFull] = createSignal(false);
  const onFs = () => setFull(document.fullscreenElement == stage);
  document.addEventListener("fullscreenchange", onFs);
  onCleanup(() => {
    document.removeEventListener("fullscreenchange", onFs);
  });
  const toggleFull = () => stage.requestFullscreen
    ? (document.fullscreenElement ? document.exitFullscreen() : stage.requestFullscreen()).catch(() => setFull(!full()))
    : setFull(!full());
  // set by the ref= attributes below, which run before any effect
  let canvas!: HTMLCanvasElement, video!: HTMLVideoElement, stage!: HTMLDivElement, view!: HTMLDivElement, tf!: HTMLDivElement;
  let ptz: DigitalPTZ | undefined;

  // digital zoom on whichever element shows the picture, its zoom kept per camera
  createEffect(() => {
    const serial = str(device()?.info.SerialNo);
    if (!serial) return;
    const z = (ptz = new DigitalPTZ(view, tf, mode() == "canvas" ? canvas : video, { persist_key: serial }));
    onCleanup(() => z.destroy());
  });

  let fails = 0;
  createEffect(() => {
    const a = auth();
    attempt();
    setStats("");
    if (!a || !loggedIn()) return setStatus(connError() && connError() + " - retrying...");
    if (!visible()) return setStatus("");
    if (!playing()) return setStatus("Paused");
    const s = stream();
    let gone = false, conn: Dvrip | undefined, format = "", n = 0, bytes = 0, t0 = performance.now(), last = t0, codec = "", w = 0, asked = 0;
    let heard = t0; // when the last sound frame came (starts at pipeline start, so no false "no sound" right after a reconnect)
    let timer: ReturnType<typeof setTimeout> | undefined, watch: ReturnType<typeof setInterval> | undefined;
    // tear this pipeline down and build a new one after the backoff
    const retry = (why: string): void => {
      if (gone) return;
      stop();
      setStats("");
      setStatus(why + " - reconnecting...");
      timer = setTimeout(() => setAttempt((k) => k + 1), backoff(fails++));
    };
    const stop = (): void => { gone = true; clearInterval(watch); conn?.close(); sink.close(); };
    setStatus(attempt() ? "Reconnecting..." : "Connecting...");
    const useWebCodecs = "VideoDecoder" in window && !new URLSearchParams(location.search).has("mse"); // ?mse: test the MSE path
    const events = {
      ok: () => {
        if (gone) return;
        fails = 0;
        setStatus("");
        if (canvas.width != w) { w = canvas.width; ptz?.recomputeRects(); } // the canvas got its picture size
      },
      fail: (m: string, transient?: boolean) => { if (transient) retry(m); else if (!gone) setStatus(m); },
      wantKey: () => { if (performance.now() - asked > 1000) { asked = performance.now(); conn?.forceKey(s); } },
    };
    const makeSink = () => (useWebCodecs ? webcodecsSink(canvas, events) : mseSink(video, events));
    let sink = makeSink();
    setMode(useWebCodecs ? "canvas" : "video");
    const onFrame = (f: Frame): void => {
      if (gone) return;
      last = performance.now();
      // a key frame with other parameter sets: the camera changed the stream's format (resolution, codec, from these
      // settings or another app). The player is set up again for it, a new one only if it cannot (sinks.ts, reformat).
      if (f.key) {
        const ps = paramSets(f), was = format;
        format = ps;
        if (was && ps != was) {
          if (!sink.reformat(f)) { sink.close(); sink = makeSink(); }
          w = 0;
        }
      }
      sink.push(f);
      codec = f.codec.toUpperCase();
      n++; bytes += f.data.length;
      const dt = (last - t0) / 1000;
      if (dt > 1) {
        const mute = player() && last - heard > 3000 ? " - no sound: turn on Audio in the Video tab" : "";
        setStats(`${codec} ${(n / dt).toFixed(1)} fps ${Math.round(bytes * 8 / dt / 1000)} kbit/s ${useWebCodecs ? "WebCodecs" : "MSE"} lag ${Math.round(sink.lag())} ms${mute}`);
        n = bytes = 0; t0 = last;
      }
    };
    // a stream that stopped without closing (camera or bridge hung, WiFi gone) or a picture stuck far behind
    watch = setInterval(() => {
      if (performance.now() - last > 3000) retry("No video");
      else if (sink.lag() > 5000) retry("Stalled");
    }, 1000);
    connect(a).then(async (c) => {
      if (gone) return c.close();
      conn = c;
      c.onClose = (e) => retry(e.message);
      await c.monitor(s, onFrame, (d) => { if (gone) return; heard = performance.now(); player()?.push(d, "alaw"); });
      c.forceKey(s); // the picture starts at once, not at the next key frame
    }).catch((x: unknown) => { if (x instanceof FatalError) { if (!gone) setStatus(x.message); } else retry(errorText(x)); });

    onCleanup(() => {
      clearTimeout(timer);
      if (!gone) stop();
    });
  });

  const save = () => {
    if (mode() == "video") { // copy the current video picture to the canvas first
      canvas.width = video.videoWidth; canvas.height = video.videoHeight;
      canvas.getContext("2d")?.drawImage(video, 0, 0);
    }
    canvas.toBlob((b) => {
      if (!b) return;
      const a = document.createElement("a");
      a.href = URL.createObjectURL(b);
      a.download = "snapshot-" + new Date().toISOString().slice(0, 19).replace(/:/g, "-") + ".jpg";
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    }, "image/jpeg", 0.9);
  };

  return (
    <div class="stage" ref={stage} classList={{ full: full() }}>
      <div class="view" ref={view}>
        <div class="tf" ref={tf}>
          <canvas ref={canvas} hidden={mode() != "canvas"} />
          <video ref={video} muted playsinline hidden={mode() != "video"} />
        </div>
        <Show when={status()}><span class="ph">{status()}</span></Show>
      </div>
      <div class="ov">{props.children}</div>
      <div class="bar">
        <button class="i" title={playing() ? "Pause" : "Play"} onClick={() => { const on = !playing(); setPlaying(on); localStorage.setItem("playing", on ? "1" : "0"); }}>
          <Icon d={playing() ? "M7 5h4v14H7zM13 5h4v14h-4z" : "M8 5l11 7-11 7z"} />
        </button>
        <select value={stream()} onChange={(e) => { const v = e.currentTarget.value == "Extra" ? "Extra" : "Main"; setStream(v); localStorage.setItem("stream", v); }}>
          <option value="Main">Main</option>
          <option value="Extra">Sub</option>
        </select>
        <span class="dim stats">{stats()}</span>
        <button class="i" title={player() ? "Sound off" : "Sound on"} onClick={toggleSound}>
          <Icon d={player() ? "M4 9h4l5-4v14l-5-4H4zM16 8.5a5 5 0 010 7M18.5 6a8.5 8.5 0 010 12" : "M4 9h4l5-4v14l-5-4H4zM16 9l5 6M21 9l-5 6"} stroke />
        </button>
        <button class="i" title="Save a JPEG" onClick={save}>
          <Icon d="M4 8h3l2-3h6l2 3h3v11H4zM12 10a3.5 3.5 0 100 7 3.5 3.5 0 000-7z" />
        </button>
        <button class="i" title="Full screen" onClick={toggleFull}>
          <Icon d={full() ? "M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5" : "M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"} stroke />
        </button>
      </div>
    </div>
  );
}
