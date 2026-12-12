import { createSignal, Show } from "solid-js";
import { render } from "solid-js/web";
import "./style.css";
import { auth, setAuth, cam, device, reconnect } from "./state";
import Login from "./Login";
import Live from "./Live";
import { Joystick } from "./Ptz";
import Settings from "./Settings";
import { Toast, Icon } from "./ui";
import { get, str } from "./json";

// An app, not a page: the layout fills the visible viewport exactly and never scrolls; only the settings pane does.
// --h follows the visual viewport, so the layout also shrinks above an on-screen keyboard. The keyboard covers the
// page instead of resizing it (interactive-widget=resizes-visual): the orientation stays portrait, so the layout
// does not switch to side by side while typing.
const vv = window.visualViewport;
const fit = () => {
  if (vv && vv.scale < 1.01) document.documentElement.style.setProperty("--h", vv.height + "px");
  scrollTo(0, 0);
};
vv?.addEventListener("resize", fit);
fit();

// "Add to Home Screen": a manifest made here (a data URL; no extra file on the camera) with an inline SVG icon
const ICON = "data:image/svg+xml," + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="14" fill="#4c8dff"/><rect x="10" y="20" width="32" height="24" rx="5" fill="#fff"/><path d="M44 28l10-6v20l-10-6z" fill="#fff"/></svg>');
const link = (rel: string, href: string) => document.head.append(Object.assign(document.createElement("link"), { rel, href }));
link("icon", ICON);
link("manifest", "data:application/manifest+json," + encodeURIComponent(JSON.stringify({
  name: "Camera " + location.hostname, short_name: "Camera", display: "standalone", start_url: location.href,
  scope: location.origin + "/", background_color: "#0f1115", theme_color: "#0f1115",
  icons: [{ src: ICON, sizes: "any", type: "image/svg+xml" }],
})));

const PTZ_FLAGS = ["SupportPTZDirectionControl", "SupportPTZDirectionHorizontalControl", "SupportPTZDirectionVerticalControl",
  "SupportPTZTour", "SupportSetPTZPresetAttribute"];

function App() {
  const title = () => device()?.title || "Camera";
  // PTZ: XM530 cameras with a motor do not always say SupportPTZDirectionControl (the R80X30-PQ doesn't), so any
  // of the PTZ flags counts, like in the iCSee app
  const hasPtz = () => PTZ_FLAGS.some((k) => !!get(device()?.fn, "OtherFunction", k));
  const [panel, setPanel] = createSignal(localStorage.panel != "0");
  const togglePanel = () => { localStorage.panel = panel() ? "0" : "1"; setPanel(!panel()); };
  return (
    <Show when={auth()} fallback={<Login />}>
      <div class="app">
        <header>
          <b>{(document.title = title())}</b>
          <span class="dim model">{str(device()?.info.DeviceModel)}</span>
          <span class="sp" />
          <Show when={!cam()}><button class="g" onClick={reconnect}>Reconnect</button></Show>
          <button class="i" classList={{ on: panel() }} title="Settings" onClick={togglePanel}>
            <Icon stroke d="M4 7h10M18 7h2M4 17h2M10 17h10M16 5v4M8 15v4" />
          </button>
          <button class="g" onClick={() => setAuth(null)}>Sign out</button>
        </header>
        <div class="body" classList={{ open: panel() }}>
          <Live><Show when={hasPtz()}><Joystick /></Show></Live>
          <Show when={panel()}><Settings ptz={hasPtz()} /></Show>
        </div>
      </div>
    </Show>
  );
}

const root = document.getElementById("root");
if (!root) throw new Error("index.html has no #root");
render(() => (<><App /><Toast /></>), root);
