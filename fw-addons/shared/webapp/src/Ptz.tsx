import { createSignal, createEffect, onCleanup, Show, For, type JSX } from "solid-js";
import { cam, device } from "./state";
import { MSG, errorText } from "./dvrip";
import { toast } from "./ui";
import { str } from "./json";

// PTZ, only on cameras that report it. A thumb joystick: the angle picks one of the 8 DVRIP directions, the distance
// from the center one of 4 speeds. Per-camera options (by serial number, in localStorage): invert either axis (some
// motors are wired the other way), and zoom buttons (no camera reports zoom; the X2C-WR digital-zoom add-on answers to them).

const NAMES = ["Right", "RightUp", "Up", "LeftUp", "Left", "LeftDown", "Down", "RightDown"]; // 45 degree sectors, counterclockwise
const MIN_PX = 4; // no dead zone: this is only how far the thumb must move to give a stable angle
const EVERY = 100; // ms between commands while moving
// The camera keeps the speed of the first command of a move: a repeated direction with another Step is ignored until
// a stop (XmMotor.ko motor_cmd_parse returns early when the command equals the running one). So a speed change is a
// stop and a new start, at most every RESTART ms, and the levels have hysteresis so they don't flicker.
// The speed bands, easy to tune: `to` is each band's outer edge, as a fraction of the thumb's range. The range
// starts at MIN_PX (where an angle exists), so the first band never disappears on a small joystick. The rings
// drawn on the joystick come from this table too. Step 1 is the slowest the camera allows.
const LEVELS: { to: number; step: number }[] = [
  { to: 0.3, step: 1 },
  { to: 0.55, step: 3 },
  { to: 0.8, step: 5 },
  { to: 1, step: 8 },
];
const HYST = 0.15; // of the narrower of the two bands at an edge
const to = (i: number): number => LEVELS[i]?.to ?? 1;
const from = (i: number): number => (i > 0 ? to(i - 1) : 0);
const width = (i: number): number => (i < 0 || i >= LEVELS.length ? 1 : to(i) - from(i));
const margin = (a: number, b: number): number => HYST * Math.min(width(a), width(b)); // hysteresis at the edge between bands a and b
// the band for f, staying in the current one until f is past its edge by the margin
const band = (f: number, cur: number): number => {
  if (cur >= 0 && f > from(cur) - margin(cur - 1, cur) && f < to(cur) + margin(cur, cur + 1)) return cur;
  const i = LEVELS.findIndex((l) => f < l.to);
  return i < 0 ? LEVELS.length - 1 : i;
};
const RESTART = 300;

// per camera (by serial number): invert x, invert y, zoom buttons
type Opt = "x" | "y" | "zoom";
type Opts = Partial<Record<Opt, boolean>>;
const loadOpts = (): Record<string, Opts> => {
  try {
    const v: unknown = JSON.parse(localStorage.getItem("ptz") || "{}");
    return v && typeof v == "object" ? (v as Record<string, Opts>) : {}; // written only by togglePtzOpt below
  } catch { return {}; }
};
const [allOpts, setAllOpts] = createSignal(loadOpts());
const serial = (): string => str(device()?.info.SerialNo);
const opts = (): Opts => allOpts()[serial()] ?? {};
export const togglePtzOpt = (k: Opt) => {
  const all = { ...allOpts(), [serial()]: { ...opts(), [k]: !opts()[k] } };
  localStorage.setItem("ptz", JSON.stringify(all));
  setAllOpts(all);
};

// Preset 65535 starts a move, a command with preset -1 stops (what the official apps send)
const send = (Command: string, Preset: number, Step: number) =>
  cam()?.call(MSG.ptz, "OPPTZControl", { Command, Parameter: { AUX: { Number: 0, Status: "On" }, Channel: 0,
    MenuOpts: "Enter", Pattern: "Start", Preset, Step, Tour: 0 } }).catch((x: unknown) => toast(errorText(x), true));

// screen direction -> command, after the invert options
const command = (dir: string): string => {
  const o = opts();
  return "Direction" + dir.replace(/Left|Right/, (m) => (o.x ? (m == "Left" ? "Right" : "Left") : m))
    .replace(/Up|Down/, (m) => (o.y ? (m == "Up" ? "Down" : "Up") : m));
};

export function Joystick() {
  // The one wanted state: null (stopped) or { cmd, step }. reconcile() drives the camera toward it: at most one
  // command per EVERY ms; a new direction is sent as is (the camera switches by itself), a new speed in the same
  // direction as a stop + start (at most every RESTART ms); a stop at once.
  type Move = { cmd: string; step: number };
  const [want, setWant] = createSignal<Move | null>(null);
  const [thumb, setThumb] = createSignal<{ x: number; y: number } | null>(null); // px while dragging; null = back in the center
  const [level, setLevel] = createSignal(-1); // the speed band (with hysteresis); -1 when idle
  let sent: Move | null = null, last = 0, restarted = 0, timer: ReturnType<typeof setTimeout> | undefined;
  let base: HTMLDivElement | undefined;
  const reconcile = (): void => {
    clearTimeout(timer);
    const t = want(), now = Date.now();
    if (!t) {
      if (sent) { send("DirectionUp", -1, 5); sent = null; last = now; }
    } else if (!sent || sent.cmd != t.cmd || sent.step != t.step) {
      const respeed = sent && sent.cmd == t.cmd;
      const wait = Math.max(last + EVERY, respeed ? restarted + RESTART : 0) - now;
      if (wait > 0) { timer = setTimeout(reconcile, wait); return; }
      if (respeed) send("DirectionUp", -1, 5);
      if (respeed || !sent) restarted = now; // a (re)start: the next speed change waits RESTART ms
      sent = { cmd: t.cmd, step: t.step };
      last = now;
      send(t.cmd, 65535, t.step);
    }
  };
  createEffect(() => { want(); reconcile(); });

  const move = (e: PointerEvent) => {
    if (!base) return;
    const r = base.getBoundingClientRect(), R = r.width / 2;
    const x = e.clientX - r.left - R, y = e.clientY - r.top - R;
    const d = Math.hypot(x, y), k = d > R ? R / d : 1;
    setThumb({ x: x * k, y: y * k });
    if (d < MIN_PX) return; // too close to the center for an angle: keep what is moving (release stops)
    const lv = band(Math.min((d - MIN_PX) / (R - MIN_PX), 1), level());
    setLevel(lv);
    const dir = NAMES[(Math.round(Math.atan2(-y, x) / (Math.PI / 4)) + 8) % 8] ?? "Right";
    setWant({ cmd: command(dir), step: LEVELS[lv]?.step ?? 1 });
  };
  const stop = () => { setThumb(null); setLevel(-1); setWant(null); };
  // stop when the page loses focus or is hidden: a pointerup would never come
  const onHide = () => document.hidden && stop();
  window.addEventListener("blur", stop);
  document.addEventListener("visibilitychange", onHide);
  onCleanup(() => {
    window.removeEventListener("blur", stop);
    document.removeEventListener("visibilitychange", onHide);
    stop();
  });

  // press and hold; any release stops
  const Zoom = (p: { title: string; cmd: string; children: JSX.Element }) => (
    <button title={p.title} onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); send(p.cmd, 65535, 5); }}
      onPointerUp={() => send(p.cmd, -1, 5)} onPointerCancel={() => send(p.cmd, -1, 5)}>{p.children}</button>
  );
  return (
    <div class="ptz">
      <Show when={opts().zoom}>
        <div class="zoom">
          <Zoom title="Zoom in" cmd="ZoomTile">+</Zoom>
          <Zoom title="Zoom out" cmd="ZoomWide">−</Zoom>
        </div>
      </Show>
      <div class="joy" ref={base} classList={{ on: !!thumb() }}
        onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); move(e); }}
        onPointerMove={(e) => thumb() && move(e)}
        onPointerUp={stop} onPointerCancel={stop} onLostPointerCapture={stop}>
        {/* a ring at each band's outer edge (from LEVELS); the active one is highlighted */}
        <For each={LEVELS}>
          {(l, i) => <b classList={{ on: level() == i() }} style={{ width: `calc(${2 * MIN_PX}px + ${l.to} * (100% - ${2 * MIN_PX}px))` }} />}
        </For>
        <i style={{ transform: `translate(${thumb()?.x || 0}px,${thumb()?.y || 0}px)` }} />
      </div>
    </div>
  );
}

export function PtzOptions() {
  const Opt = (p: { label: string; k: Opt }) => (
    <label class="f"><span>{p.label}</span><input type="checkbox" checked={!!opts()[p.k]} onChange={() => togglePtzOpt(p.k)} /></label>
  );
  return (
    <>
      <p class="dim">Drag the joystick on the picture: the farther from the center, the faster (4 speeds). Saved on this browser, for this camera.</p>
      <Opt label="Invert left/right" k="x" />
      <Opt label="Invert up/down" k="y" />
      <Opt label="Zoom buttons" k="zoom" />
    </>
  );
}
