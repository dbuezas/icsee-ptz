import { createSignal, createEffect, createRoot } from "solid-js";
import { Dvrip, MSG, FatalError, errorText } from "./dvrip";
import type { Json } from "./ui";
import { arr, obj, str, type JsonObj } from "./json";

// The one source of truth: the login { u: user, h: sofia hash } or null.
// Kept in localStorage ("remember me") or sessionStorage, never the password itself.
export interface Auth { u: string; h: string }
const load = (): Auth | null => {
  try {
    const a: unknown = JSON.parse(localStorage.getItem("cam") || sessionStorage.getItem("cam") || "null");
    const { u, h } = (a ?? {}) as { u?: unknown; h?: unknown };
    return typeof u == "string" && typeof h == "string" ? { u, h } : null;
  } catch { return null; }
};
export const [auth, setAuthSignal] = createSignal<Auth | null>(load());
export const [loginError, setLoginError] = createSignal("");

export function setAuth(a: Auth | null, remember = false): void {
  localStorage.removeItem("cam");
  sessionStorage.removeItem("cam");
  if (a) (remember ? localStorage : sessionStorage).setItem("cam", JSON.stringify(a));
  setAuthSignal(a);
}

// Open a connection and log in; a refused login throws a FatalError (retrying cannot help).
export async function connect(a: Auth): Promise<Dvrip> {
  const c = new Dvrip();
  try {
    await c.open();
    await c.login(a.u, a.h);
    return c;
  } catch (x) {
    c.close();
    throw x;
  }
}

// What the camera is and can do: SystemInfo (model, serial, firmware...), SystemFunction (abilities), its name.
export interface Device { info: JsonObj; fn: JsonObj; title: string }

// The command connection. Wanted: a logged-in connection whenever auth is set. reconcile() is the one place that
// moves the real state toward that; it runs when auth changes, when the connection drops, when a retry timer fires
// and when the page becomes visible again (hidden tabs get their timers throttled, so the camera may end the session
// for lack of keepalives: it is healed on return). Wrong credentials sign out at once (no retries: the camera locks
// the account after a few failed logins); anything else is retried with backoff (1, 2, 4 ... 10 s).
export const [cam, setCam] = createSignal<Dvrip | null>(null);
export const [device, setDevice] = createSignal<Device | null>(null);
export const [loggedIn, setLoggedIn] = createSignal(false); // auth was accepted (once is enough: live video follows)
export const [connError, setConnError] = createSignal("");
export const [visible, setVisible] = createSignal(!document.hidden);
export const backoff = (fails: number): number => Math.min(1000 * 2 ** fails, 10000);

// the connection for components that are only shown while there is one (Settings); throws if it just went away
export const needCam = (): Dvrip => {
  const c = cam();
  if (!c) throw new Error("Not connected");
  return c;
};

// the current attempt or connection, for its auth
interface Attempt { a: Auth; gone: boolean; d?: Dvrip; close(): void }
let conn: Attempt | null = null, timer: ReturnType<typeof setTimeout> | undefined, fails = 0;
function reconcile(): void {
  const a = auth();
  if (conn && conn.a !== a) { conn.close(); conn = null; setCam(null); setDevice(null); setLoggedIn(false); }
  if (!a || conn || timer || document.hidden) return;
  const c: Attempt = (conn = { a, gone: false, close() { this.gone = true; this.d?.close(); } });
  connect(a).then(
    (d) => {
      if (c.gone) return d.close();
      c.d = d; fails = 0;
      d.onClose = () => { if (!c.gone) { conn = null; setCam(null); later(); } };
      setCam(d); setLoggedIn(true); setConnError("");
      void Promise.all([d.call(MSG.info, "SystemInfo"), d.call(MSG.ability, "SystemFunction").catch((): Json => ({})),
        d.call(MSG.getTitle, "ChannelTitle").catch((): Json => [])])
        .then(([info, fn, t]) => { if (!c.gone) setDevice({ info: obj(info), fn: obj(fn), title: str(arr(t)[0]) }); })
        .catch(() => {}); // the connection died meanwhile: onClose reconnects
    },
    (x: unknown) => {
      if (c.gone) return;
      conn = null;
      if (x instanceof FatalError) { setLoginError(x.message); setAuth(null); } else { setConnError(errorText(x)); later(); }
    },
  );
}
const later = (): void => { timer = setTimeout(() => { timer = undefined; reconcile(); }, backoff(fails++)); };
export const reconnect = (): void => { clearTimeout(timer); timer = undefined; fails = 0; reconcile(); }; // the Reconnect button
document.addEventListener("visibilitychange", () => { setVisible(!document.hidden); if (!document.hidden) reconnect(); });
createRoot(() => createEffect(reconcile));
