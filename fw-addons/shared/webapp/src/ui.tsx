import { createSignal, For, Show, type JSX } from "solid-js";
import { auth } from "./state";

// What the camera last said for each section, in RAM, per login (a new login starts empty; nothing is stored in the
// browser). A section shown again starts from it at once, with no "Loading...", and is read again from the camera.
const seen = new WeakMap<object, Map<string, unknown>>();
const store = (): Map<string, unknown> | undefined => {
  const a = auth();
  if (!a) return undefined;
  if (!seen.has(a)) seen.set(a, new Map());
  return seen.get(a);
};
export const cached = <T,>(key: string): T | undefined => store()?.get(key) as T | undefined;
export const remember = <T,>(key: string, v: T): T => { store()?.set(key, v); return v; };

// ---- toast (one signal)
const [msg, setMsg] = createSignal<{ text: string; bad: boolean } | null>(null);
let toastTimer: ReturnType<typeof setTimeout> | undefined;
export function toast(text: string, bad: boolean | number = false): void {
  setMsg({ text, bad: !!bad });
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => setMsg(null), 3500);
}
export const Toast = () => (
  <div class="toast" classList={{ on: !!msg(), bad: !!msg()?.bad }}>{msg()?.text}</div>
);

// ---- form rows
// The data an Editor holds is JSON from the camera. A binding is [get, set(value, delayMs), status] to one value in it.
export type Json = string | number | boolean | null | Json[] | { [k: string]: Json };
export type Mark = "saving" | "saved" | "failed";
export type Binding = [get: () => Json | undefined, set: (v: Json, delay?: number) => void, status: () => Mark | undefined];

const isObj = (o: Json | undefined): o is Json[] | { [k: string]: Json } => !!o && typeof o == "object";
const setIn = (o: Json | undefined, path: string[], v: Json): Json => {
  const [k, ...rest] = path;
  if (k === undefined) return v;
  if (Array.isArray(o)) { const c = [...o]; c[+k] = setIn(c[+k], rest, v); return c; }
  const c: { [k: string]: Json } = isObj(o) ? { ...o } : {};
  c[k] = setIn(c[k], rest, v);
  return c;
};
const getIn = (o: Json | undefined, path: string[]): Json | undefined =>
  path.reduce<Json | undefined>((x, k) => (Array.isArray(x) ? x[+k] : isObj(x) ? x[k] : undefined), o);
const same = (a: unknown, b: unknown): boolean => JSON.stringify(a) == JSON.stringify(b);
// paths ("a.0.b") of the leaves that differ between two values
const diff = (a: Json | undefined, b: Json | undefined, p = "", out: string[] = []): string[] => {
  if (isObj(a) && isObj(b)) {
    const ga = a as { [k: string]: Json }, gb = b as { [k: string]: Json }; // an array indexes by "0", "1", ... too
    for (const k of new Set([...Object.keys(a), ...Object.keys(b)])) diff(ga[k], gb[k], p + (p && ".") + k, out);
  } else if (a !== b) out.push(p);
  return out;
};

const MARK: Record<Mark, string> = { saving: "…", saved: "✓", failed: "✕" };
export const Row = (p: { label: string; b?: Binding; children?: JSX.Element }) => (
  <label class="f">
    <span>{p.label}<Show when={p.b?.[2]()}>{(m) => <i class={"mark " + m()} title={m()}>{MARK[m()]}</i>}</Show></span>
    {p.children}
  </label>
);
export const Check = (p: { label: string; b: Binding; map?: (checked: boolean) => Json }) => (
  <Row label={p.label} b={p.b}>
    <input type="checkbox" checked={!!p.b[0]()} onChange={(e) => p.b[1](p.map ? p.map(e.currentTarget.checked) : e.currentTarget.checked)} />
  </Row>
);
// A value is sent when it is committed: a number field on Enter/blur, a range slider 1 s after it is let go (its
// "change" event: finger or mouse up, or each arrow key), so a few arrow presses in a row send only the last value.
// While a slider is dragged only the number beside it follows (`drag`): sending then re-rendered the row under the
// finger and broke the drag.
export const Num = (p: { label: string; b: Binding; min: number; max: number; range?: boolean }) => {
  const [drag, setDrag] = createSignal<number | null>(null);
  const clamp = (e: { currentTarget: HTMLInputElement }): number => Math.min(p.max, Math.max(p.min, +e.currentTarget.value));
  const value = (): number => Number(p.b[0]() ?? 0);
  const shown = (): number => drag() ?? value();
  return (
    <Row label={p.label} b={p.b}>
      <Show when={p.range} fallback={<input type="number" inputMode="numeric" min={p.min} max={p.max} value={value()} onChange={(e) => p.b[1](clamp(e))} />}>
        <span class="rng">
          <input type="range" min={p.min} max={p.max} value={shown()} onInput={(e) => setDrag(clamp(e))}
            onChange={(e) => { p.b[1](clamp(e), 1000); setDrag(null); }} />
          <output>{shown()}</output>
        </span>
      </Show>
    </Row>
  );
};
// options: [[value, text], ...] or plain values
export type Option = string | number | [value: string | number, text: string];
export const Pick = (p: { label: string; b: Binding; options: Option[]; num?: boolean }) => (
  <Row label={p.label} b={p.b}>
    <select onChange={(e) => p.b[1](p.num ? +e.currentTarget.value : e.currentTarget.value)}>
      <For each={p.options}>
        {(o) => {
          const [v, t] = Array.isArray(o) ? o : [o, String(o)];
          return <option value={v} selected={String(v) == String(p.b[0]())}>{t}</option>;
        }}
      </For>
    </select>
  </Row>
);

export function Button(p: { class?: string; onClick: () => unknown; children?: JSX.Element }) {
  const [busy, setBusy] = createSignal(false);
  const run = async () => {
    setBusy(true);
    try { await p.onClick(); } catch (x) { toast(x instanceof Error ? x.message : String(x), true); }
    setBusy(false);
  };
  return <button class={p.class} disabled={busy()} onClick={run}>{p.children}</button>;
}

// One config section, applied live. `want` is the one source of truth for what the user wants; `have` is what the
// camera last confirmed. reconcile() sends `want` whenever it differs from `have`, one request at a time; when a
// reply comes it runs again, so the latest wanted value always wins and nothing compares against an old snapshot.
// A failed save reloads the section, so the form shows what the camera really has.
// children(want, b): b(...path) is a binding to one value; its status (saving/saved/failed) is derived from
// want vs have, plus the outcome of the last save of that path.
export type Bind = (...path: (string | number)[]) => Binding;
export function Editor(p: {
  id: string; // the cache key (see cached())
  load: () => Promise<Json>;
  save: (want: Json, have: Json | undefined) => Promise<{ Ret?: number } | void>;
  children: (want: () => Json | undefined, b: Bind) => JSX.Element;
}) {
  const [want, setWant] = createSignal<Json | undefined>(cached<Json>(p.id));
  const [have, setHave0] = createSignal<Json | undefined>(cached<Json>(p.id));
  const setHave = (d: Json) => setHave0(() => remember(p.id, d));
  const [marks, setMarks] = createSignal<Record<string, Mark>>({}); // path -> "saved" | "failed"
  const [err, setErr] = createSignal("");
  let busy = false, timer: ReturnType<typeof setTimeout> | undefined;
  // a fresh read replaces the form only where the user has no change on its way to the camera
  const load = () => p.load().then((d) => {
    const pending = busy || !same(want(), have());
    setHave(d);
    if (!pending) setWant(() => d);
  }, (x: unknown) => { if (want() === undefined) setErr(x instanceof Error ? x.message : String(x)); });
  void load();
  const mark = (paths: string[], m?: Mark) => setMarks((o) => {
    const c = { ...o };
    for (const k of paths) if (m) c[k] = m; else delete c[k];
    return c;
  });
  const reconcile = async (): Promise<void> => {
    const w = want(), h = have();
    if (busy || w === undefined || same(w, h)) return;
    busy = true;
    const paths = diff(h, w);
    try {
      const r = await p.save(w, h);
      setHave(w);
      mark(paths, "saved");
      setTimeout(() => setMarks((o) => { const c = { ...o }; for (const k of paths) if (c[k] == "saved") delete c[k]; return c; }), 1500);
      if (r?.Ret == 603) toast("Saved; applies after a reboot");
    } catch (x) {
      mark(paths, "failed");
      toast(x instanceof Error ? x.message : String(x), true);
      setWant(() => have()); // drop the failed change, then read what the camera really has
      await load();
    }
    busy = false;
    void reconcile();
  };
  const b: Bind = (...path) => {
    const keys = path.map(String), k = keys.join(".");
    return [
      () => getIn(want(), keys),
      (v, delay = 0) => {
        setWant((d) => setIn(d, keys, v));
        mark([k]);
        clearTimeout(timer);
        timer = setTimeout(() => void reconcile(), delay);
      },
      () => (!same(getIn(want(), keys), getIn(have(), keys)) ? "saving" : marks()[k]),
    ];
  };
  return (
    <Show when={want() !== undefined} fallback={<p class={err() ? "err" : "dim"}>{err() || "Loading..."}</p>}>
      {p.children(want, b)}
    </Show>
  );
}

// ---- icons (inline SVG, no image files); d = path in a 24x24 box
export const Icon = (p: { d: string; stroke?: boolean }) => (
  <svg viewBox="0 0 24 24" width="20" height="20"><path d={p.d} fill={p.stroke ? "none" : "currentColor"} stroke={p.stroke ? "currentColor" : "none"} stroke-width="2" /></svg>
);

// a password field with a show/hide eye inside it, on the right
const EYE = "M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12zM12 9a3 3 0 100 6 3 3 0 000-6z";
const EYE_OFF = "M3 3l18 18M10.6 5.1A10 10 0 0112 5c6.5 0 10 7 10 7a17 17 0 01-3.2 4.2M6.6 6.6C3.7 8.4 2 12 2 12s3.5 7 10 7a9.7 9.7 0 005.4-1.6M9.9 9.9a3 3 0 004.2 4.2";
export function Pw(p: { value: string; onInput: (v: string) => void; autocomplete: string }) {
  const [show, setShow] = createSignal(false);
  return (
    <span class="pw">
      <input type={show() ? "text" : "password"} value={p.value} onInput={(e) => p.onInput(e.currentTarget.value)} autocomplete={p.autocomplete} />
      <button type="button" class="i" title={show() ? "Hide password" : "Show password"} aria-pressed={show()} onClick={() => setShow(!show())}>
        <Icon d={show() ? EYE_OFF : EYE} stroke />
      </button>
    </span>
  );
}
