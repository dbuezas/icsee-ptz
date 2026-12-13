import { createSignal, For, Show, type JSX } from "solid-js";
import { auth, cam, device, needCam } from "./state";
import { MSG, wsUrl } from "./dvrip";
import { Editor, Check, Num, Pick, Row, Button, Pw, toast, cached, remember, type Binding, type Json } from "./ui";
import { arr, get, hx, isObj, num, obj, str, type JsonObj } from "./json";
import { PtzOptions } from "./Ptz";
import Backup from "./Backup";
import { addonReq, type AddonConf } from "./addon";

const toHx = (n: number): string => "0x" + (n >>> 0).toString(16).toUpperCase().padStart(8, "0");
const hexFlag = (b: Binding): Binding => [() => hx(b[0]()), (v, delay) => b[1](toHx(Number(v)), delay), b[2]]; // "0x00000001" <-> 1 / true
// EsShutter: 0 = off, any level (factory 2) = on; on halves the frame rate in low light to expose longer
const slowShutter = (b: Binding): Binding => [() => hx(b[0]()) != 0, (v, delay) => b[1](toHx(v ? 2 : 0), delay), b[2]];
// the save result the Editor reads: Ret 603 = saved, applies after a reboot
const ret = (j: Json): { Ret?: number } => ({ Ret: num(obj(j).Ret) });

// Acutance packs two bytes (factory 0x0F08): the low byte is the sharpness, 0..15; the high byte stays
const sharpness = (b: Binding): Binding => [() => num(b[0]()) & 0xff, (v, delay) => b[1]((num(b[0]()) & 0xff00) | Number(v), delay), b[2]];

// an ability flag in SystemFunction.OtherFunction ("0x00000000" and 0 are off)
const can = (k: string): boolean => { const v = get(device()?.fn, "OtherFunction", k); return !!v && v !== "0x00000000" && v !== "0"; };
const whiteLight = (): boolean => can("SupportCameraWhiteLight") || can("SupportDoubleLightBoxCamera");
// the DayNightColor modes this camera offers, plus the current one. As in the HA integration (select.py
// _day_night_options), except that HA also offers 3 on a camera with the Camera.SupportIntellDoubleLight ability,
// which the page does not read (none of my cameras has it).
const dayNightOptions = (cur: number): [number, string][] => {
  const names: Record<number, string> = {
    0: whiteLight() ? "Auto, starlight (no lights)" : "Auto (infrared at night)", 1: "Always color (no infrared)",
    2: "Always black & white", 3: "Auto, two lights (white light by its mode)", 4: "Auto, full color with white light",
    5: "Auto, infrared light", 6: "License plate" };
  const v = [0, 1, 2];
  if (can("SupportSoftPhotosensitive") || whiteLight()) v.push(4, 5);
  if (whiteLight()) v.push(3);
  if (cur in names && !v.includes(cur)) v.push(cur);
  return v.sort().map((n) => [n, names[n] ?? String(n)]);
};

function WhiteLight() {
  const modes: [string, string][] = [["Close", "Off"], ["KeepOpen", "Always on"], ["Auto", "Auto (at night)"], ["Timing", "Schedule"], ["Intelligent", "On motion"]];
  return (
    <Show when={whiteLight()}>
      <h3>White light</h3>
      <Editor id="Camera.WhiteLight" load={() => needCam().get("Camera.WhiteLight")} save={(d) => needCam().set("Camera.WhiteLight", d).then(ret)}>
        {(_, b) => (
          <>
            <Pick label="Mode" b={b("WorkMode")} options={can("NotSupportAutoAndIntelligent") ? modes.slice(0, 2) : modes} />
            <Num label="Brightness" range min={1} max={100} b={b("Brightness")} />
          </>
        )}
      </Editor>
    </Show>
  );
}

function Image() {
  return (
    <>
    <Editor id="Camera.Param" load={() => needCam().get("Camera.Param")} save={(d) => needCam().set("Camera.Param", d).then(ret)}>
      {(_, bb) => {
        const b = (...k: string[]) => bb(0, ...k);
        return (
          <>
            <Check label="Flip" b={hexFlag(b("PictureFlip"))} />
            <Check label="Mirror" b={hexFlag(b("PictureMirror"))} />
            <Pick label="Day / night" num b={hexFlag(b("DayNightColor"))} options={dayNightOptions(hx(b("DayNightColor")[0]()))} />
            <Check label="Anti-flicker" b={hexFlag(b("RejectFlicker"))} />
            <Check label="Slow shutter (halves fps in low light)" b={slowShutter(b("EsShutter"))} />
            <Check label="Backlight comp." b={hexFlag(b("BLCMode"))} />
            <Pick label="White balance" num b={hexFlag(b("WhiteBalance"))} options={[[0, "Auto"], [1, "Indoor"], [2, "Outdoor"]]} />
            <Num label="Target brightness" range min={0} max={100} b={b("ElecLevel")} />
            <Num label="AE sensitivity" range min={1} max={10} b={b("AeSensitivity")} />
            <Num label="Noise red. day" range min={0} max={5} b={b("Day_nfLevel")} />
            <Num label="Noise red. night" range min={0} max={5} b={b("Night_nfLevel")} />
          </>
        );
      }}
    </Editor>
    <WhiteLight />
    <h3>Color</h3>
    <Editor id="AVEnc.VideoColor" load={() => needCam().get("AVEnc.VideoColor")} save={(d) => needCam().set("AVEnc.VideoColor", d).then(ret)}>
      {(_, bb) => {
        const c = (k: string) => bb(0, 0, "VideoColorParam", k); // channel 0, first time section
        return (
          <>
            <Num label="Brightness" range min={0} max={100} b={c("Brightness")} />
            <Num label="Contrast" range min={0} max={100} b={c("Contrast")} />
            <Num label="Saturation" range min={0} max={100} b={c("Saturation")} />
            <Num label="Hue" range min={0} max={100} b={c("Hue")} />
            <Num label="Sharpness" range min={0} max={15} b={sharpness(c("Acutance"))} />
          </>
        );
      }}
    </Editor>
    </>
  );
}

// XM SDK CaptureSize list: the bit index in the capability masks is the position here
const RES = "D1 HD1 BCIF CIF QCIF VGA QVGA SVCD QQVGA ND1 650TVL 720P 1_3M UXGA 1080P WUXGA 2_5M 3M 5M 1080N 4M 6M 8M 12M 4K 720N WSVGA NHD 3M_N 4M_N 5M_N 4K_N".split(" ");
// the sizes a capability mask allows, plus the current one (so the select can show it)
const masked = (m: Json | undefined, cur: string): string[] => {
  const o = RES.filter((_, i) => (hx(m) >>> i) & 1);
  if (cur && !o.includes(cur)) o.push(cur);
  return o;
};
const STREAMS = [["MainFormat", "Main stream", "MainStream"], ["ExtraFormat", "Sub stream", "ExtraStream2"]] as const;

function Video() {
  const load = async (): Promise<Json> => {
    const c = needCam();
    const [enc, cap, loc] = await Promise.all([c.get("Simplify.Encode"), c.call(MSG.ability, "EncodeCapability"),
      c.get("General.Location").catch((): Json => ({}))]);
    return { enc, cap, max: get(loc, "VideoFormat") == "NTSC" ? 30 : 25 };
  };
  return (
    <Editor id="Video" load={load} save={(d) => needCam().set("Simplify.Encode", get(d, "enc") ?? null).then(ret)}>
      {(d, bb) => (
        <For each={STREAMS}>
          {([k, title, st]) => {
            const b = (...p: string[]) => bb("enc", 0, k, ...p), v = (...p: string[]) => b("Video", ...p);
            const cap = (): JsonObj => obj(get(d(), "cap"));
            const max = (): number => num(get(d(), "max")) || 25;
            const cur = (what: string): string => str(v(what)[0]());
            const codecs = (): string[] => {
              const info = obj(arr(cap().EncodeInfo).find((i) => get(i, "StreamType") == st));
              const o = ([["H.264", 7], ["H.265", 8]] as const).filter((c) => (hx(info.CompressionMask) >>> c[1]) & 1).map((c) => c[0] as string);
              return o.includes(cur("Compression")) ? o : [...o, cur("Compression")];
            };
            // the sub stream's sizes depend on the main stream's size (ExImageSizePerChannelEx[0][main size index])
            const sizes = (): string[] => k == "MainFormat"
              ? masked(get(cap(), "ImageSizePerChannel", 0), cur("Resolution"))
              : masked(get(cap(), "ExImageSizePerChannelEx", 0, RES.indexOf(str(get(d(), "enc", 0, "MainFormat", "Video", "Resolution"))))
                  || get(cap(), "ExImageSizePerChannel", 0), cur("Resolution"));
            return (
              <>
                <h3>{title}</h3>
                <Show when={k == "ExtraFormat"}><Check label="Enabled" b={b("VideoEnable")} /></Show>
                <Pick label="Codec" options={codecs()} b={v("Compression")} />
                <Pick label="Resolution" options={sizes()} b={v("Resolution")} />
                <Num label={`FPS (max ${max()})`} min={1} max={max()} b={v("FPS")} />
                <Pick label="Bitrate control" options={["CBR", "VBR"]} b={v("BitRateControl")} />
                <Pick label="Quality (VBR)" num options={[[1, "1 (lowest)"], 2, 3, 4, 5, [6, "6 (best)"]]} b={v("Quality")} />
                <Num label="Bitrate kbit/s" min={32} max={16384} b={v("BitRate")} />
                <Num label="I-frame every (s)" min={1} max={12} b={v("GOP")} />
                <Check label="Audio" b={b("AudioEnable")} />
              </>
            );
          }}
        </For>
      )}
    </Editor>
  );
}

// fVideo.Volume / InVolume hold a left and a right level per channel; the page shows one level and sets both
const level = (bb: (...p: (string | number)[]) => Binding, ...at: (string | number)[]): Binding => {
  const l = bb(...at, 0, "LeftVolume"), rgt = bb(...at, 0, "RightVolume");
  return [l[0], (v, delay) => { l[1](v, delay); rgt[1](v, delay); }, l[2]];
};
const numFlag = (b: Binding): Binding => [() => num(b[0]()) != 0, (v, delay) => b[1](v ? 1 : 0, delay), b[2]]; // 0 / 1 <-> false / true

// Speaker and microphone levels, as in the HA integration (number.py speaker_volume, microphone_volume: InVolume, or
// VolumeIn where the camera has no InVolume), and the voice prompts (switch.py voice_prompts).
function Audio() {
  const mic = async (): Promise<Json> => {
    const c = needCam();
    for (const name of ["fVideo.InVolume", "fVideo.VolumeIn"]) {
      const v = await c.get(name).catch((): Json => null);
      if (Array.isArray(v) && isObj(v[0])) return { name, v }; // a name the camera lacks answers [null] (as HA reads it)
    }
    throw new Error("This camera has no microphone level");
  };
  return (
    <>
      <Editor id="fVideo.Volume" load={() => needCam().get("fVideo.Volume")} save={(d) => needCam().set("fVideo.Volume", d).then(ret)}>
        {(_, b) => <Num label="Speaker volume" range min={0} max={100} b={level(b)} />}
      </Editor>
      <Editor id="microphone" load={mic} save={(d) => needCam().set(str(get(d, "name")), get(d, "v") ?? null).then(ret)}>
        {(_, b) => <Num label="Microphone volume" range min={1} max={100} b={level(b, "v")} />}
      </Editor>
      <Editor id="FbExtraStateCtrl" load={() => needCam().get("FbExtraStateCtrl")} save={(d) => needCam().set("FbExtraStateCtrl", d).then(ret)}>
        {(_, b) => <Check label="Voice prompts" b={numFlag(b("PlayVoiceTip"))} />}
      </Editor>
      <p class="dim">The microphone volume is the level of the sound in the video. To hear it here, turn on Audio for the
        stream in the Video tab and press the speaker button under the picture.</p>
    </>
  );
}

function Overlay() {
  const load = async (): Promise<Json> => {
    const c = needCam();
    const [w, t] = await Promise.all([c.get("AVEnc.VideoWidget"), c.call(MSG.getTitle, "ChannelTitle")]);
    return { w, title: str(arr(t)[0]) };
  };
  // only what changed: the title has its own command
  const save = async (d: Json, old: Json | undefined): Promise<{ Ret?: number } | void> => {
    const c = needCam(), title = str(get(d, "title"));
    if (title != str(get(old, "title"))) await c.call(MSG.setTitle, "ChannelTitle", [title]);
    if (JSON.stringify(get(d, "w")) != JSON.stringify(get(old, "w"))) return c.set("AVEnc.VideoWidget", get(d, "w") ?? null).then(ret);
  };
  return (
    <Editor id="Overlay" load={load} save={save}>
      {(d, b) => (
        <>
          <Check label="Show time" b={b("w", 0, "TimeTitleAttribute", "EncodeBlend")} />
          <Check label="Show name" b={b("w", 0, "ChannelTitleAttribute", "EncodeBlend")} />
          <Row label="Name" b={b("title")}><input maxLength={31} value={str(get(d(), "title"))} onChange={(e) => b("title")[1](e.currentTarget.value)} /></Row>
        </>
      )}
    </Editor>
  );
}

const ip = (h: Json | undefined): string => { const n = hx(h); return [n & 255, (n >>> 8) & 255, (n >>> 16) & 255, n >>> 24].join("."); };
const two = (n: number): string => String(n).padStart(2, "0");

// "0x00096842": Sofia's total run time in minutes, summed over all boots (not the time since the last boot)
const runTime = (h: Json | undefined): string => { const m = hx(h); return `${Math.floor(m / 1440)} d ${Math.floor((m % 1440) / 60)} h`; };

// what a port is for (by port number), on these cameras (stock firmware and the add-ons)
const PORTS: Record<string, string> = {
  "tcp 23": "telnet", "tcp 80": "this web page", "tcp 81": "the camera's own web server", "tcp 554": "RTSP video",
  "tcp 8080": "ONVIF", "tcp 8899": "ONVIF", "tcp 34567": "DVRIP: the apps and Home Assistant", "udp 3702": "ONVIF discovery",
  "udp 5004": "RTSP video over UDP", "udp 5005": "RTSP video over UDP", "udp 34569": "the apps' camera search",
  "udp 34568": "DVRIP over UDP", "tcp 23000": "the XM cloud agent's control", "udp 67": "DHCP for the repeater's clients",
  "udp 5353": "mDNS (.local names)",
};
// which program (and so which add-on or app) opened the port, by its process name — works even for a random port
const PROGS: Record<string, string> = {
  wsdvrip: "this web app", telnetd: "telnet add-on", rtspd: "rtsp add-on", onvif_httpd: "onvif add-on",
  wsd_simple_serv: "onvif add-on", dhcpfwd: "Wi-Fi repeater add-on", mdnsrelay: "Wi-Fi repeater add-on",
  hostapd: "Wi-Fi repeater add-on", repeaterd: "Wi-Fi repeater add-on", localonlyd: "local-only add-on",
  lightsd: "lights-only-when-watched add-on", Sofia: "the camera's own firmware", App: "the camera's own firmware",
};

function Device() {
  // network: the WiFi config, its live status, and the wired config (eth0 is often unused)
  type Net = { wired: JsonObj; wifi: JsonObj | null; link: JsonObj | null };
  const [net, setNet0] = createSignal<Net>(cached<Net>("net") ?? { wired: {}, wifi: null, link: null });
  const [time, setTime0] = createSignal(cached<string>("time") ?? "");
  const setNet = (n: Net) => setNet0(remember("net", n)), setTime = (t: string) => setTime0(remember("time", t));
  const refresh = () => {
    const c = needCam();
    void Promise.all([c.get("NetWork.NetCommon").catch((): Json => ({})), c.get("NetWork.Wifi").catch((): Json => null),
      c.call(MSG.info, "WifiRouteInfo").catch((): Json => null)])
      .then(([wired, wifi, link]) => setNet({ wired: obj(wired), wifi: isObj(wifi) ? wifi : null, link: isObj(link) ? link : null }));
    c.call(MSG.timeQuery, "OPTimeQuery").then((t) => setTime(str(t))).catch(() => {});
  };
  // every port open to the network, as the camera's kernel lists them (wsdvrip GET /ports: "tcp 554 rtspd" lines)
  const [ports, setPorts0] = createSignal<string[]>(cached<string[]>("ports") ?? []);
  const setPorts = (l: string[]) => setPorts0(remember("ports", l));
  fetch(wsUrl().replace(/^ws/, "http") + "ports").then((r) => (r.ok ? r.text() : "")).then((t) => setPorts(t.split("\n").filter(Boolean)), () => {});
  refresh();
  const i = (): JsonObj => device()?.info ?? {};
  const addr = (n: JsonObj): string => (n.HostIP ? `${ip(n.HostIP)} / ${ip(n.Submask)}, gateway ${ip(n.GateWay)}` : "");
  const rows = (): [string, string][] => {
    // WiFi is the link in use if the camera says so (WifiRouteInfo), else if it is enabled and has the address this
    // page connected to; wired only if eth0 is up, or it has that address, or there is no WiFi at all
    const { wired, wifi, link } = net(), host = new URL(wsUrl()).hostname;
    const onWifi = !!wifi?.Enable && (link ? !!link.WlanStatus : ip(wifi.HostIP) == host);
    const onWired = link ? !!link.Eth0Status : !onWifi || ip(wired.HostIP) == host;
    const r: [string, string][] = [["Model", str(i().DeviceModel)], ["Firmware", str(i().SoftWareVersion)], ["Built", str(i().BuildTime)],
      ["Serial", str(i().SerialNo)], ["Run time (total)", i().DeviceRunTime ? runTime(i().DeviceRunTime) : ""], ["Camera time", time()]];
    if (onWifi && wifi) r.push(["WiFi", str(wifi.SSID) + (link && link.SignalLevel != null ? ` (signal ${str(link.SignalLevel)} %)` : "")],
      ["WiFi IP", addr(wifi)], ["WiFi MAC", str(link?.WlanMac)]);
    if (onWired) r.push(["Wired IP", addr(wired)], ["Wired MAC", str(wired.MAC)]);
    // the ports the camera's config names, only if the bridge cannot list the open ones (an older firmware)
    if (wired.TCPPort && !ports().length) r.push(["Ports", `HTTP ${str(wired.HttpPort)}, DVRIP ${str(wired.TCPPort)}`]);
    return r;
  };
  const setClock = async () => {
    const d = new Date();
    await needCam().call(MSG.opMachine, "OPTimeSetting", `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}:${two(d.getMinutes())}:${two(d.getSeconds())}`);
    toast("Time set");
    refresh();
  };
  const reboot = async () => {
    if (!confirm("Reboot the camera?")) return;
    await needCam().call(MSG.opMachine, "OPMachine", { Action: "Reboot" });
    toast("Rebooting...");
  };
  return (
    <>
      <table><tbody><For each={rows()}>{(r) => <tr><td>{r[0]}</td><td>{r[1]}</td></tr>}</For></tbody></table>
      <Show when={ports().length}>
        <h3>Open ports</h3>
        <table><tbody><For each={ports()}>{(l) => {
          const [proto, port, prog] = l.split(" ");
          const note = [PROGS[prog!], PORTS[`${proto} ${port}`]].filter(Boolean).join(" — ");
          return <tr><td>{port}/{proto}</td><td>{prog == "?" ? "unknown program" : prog}{note ? ` (${note})` : ""}</td></tr>;
        }}</For></tbody></table>
        <p class="dim">Every port open to the network, as the camera itself lists them, with the program that opened it.
          In brackets: which add-on or app it belongs to, and what the port is for.</p>
      </Show>
      <div class="btns">
        <Button class="g" onClick={setClock}>Set time from this computer</Button>
        <Button class="d" onClick={reboot}>Reboot</Button>
      </div>
      {/* the server takes only admin's login: another user's hash would count as a failed admin login in Sofia */}
      <Show when={auth()?.u == "admin"}><Repeater /><LightsOnlyWhenWatched /><LocalOnly /><LightPins /></Show>
      <Backup />
    </>
  );
}

// An add-on's config file (key=value lines), through addon.ts. Its section is shown only if the firmware has the add-on (GET answers 200). The file on the camera is the truth:
// every reply replaces `conf`, and a switch is put back to it after each save.
function addonConf(name: string) {
  const [conf, setConf0] = createSignal<AddonConf | null>(cached("addon:" + name) ?? null);
  const setConf = (c: AddonConf) => setConf0(remember("addon:" + name, c));
  const [busy, setBusy] = createSignal(false), [msg, setMsg] = createSignal({ t: "", bad: false });
  const req = async (body?: string): Promise<AddonConf> => {
    const c = await addonReq(name, body);
    setConf(c);
    return c;
  };
  const loaded = req();
  loaded.catch(() => {});
  const on = () => conf()?.enabled != "0"; // a missing key means on
  const put = async (body: string) => {
    setBusy(true);
    try { await req(body); setMsg({ t: "Saved", bad: false }); } catch (x) { setMsg({ t: x instanceof Error ? x.message : String(x), bad: true }); }
    setBusy(false);
  };
  const onSwitch = () => (
    <Row label="On">
      <input type="checkbox" checked={on()} disabled={busy()}
        onChange={(e) => { const el = e.currentTarget; void put("enabled=" + (el.checked ? 1 : 0)).then(() => (el.checked = on())); }} />
    </Row>
  );
  return { conf, loaded, busy, msg, setMsg, put, onSwitch, reload: req };
}

// The wifi-repeater add-on. It applies changes within 5 s.
function Repeater() {
  const { conf, loaded, busy, msg, setMsg, put, onSwitch } = addonConf("wifi-repeater");
  const [ssid, setSsid] = createSignal(""), [pass, setPass] = createSignal("");
  void loaded.then((c) => { setSsid(c.ssid ?? ""); setPass(c.pass ?? ""); }, () => {});
  const save = () => {
    const s = ssid(), p = pass(), bytes = (x: string) => new TextEncoder().encode(x).length; // hostapd counts bytes
    const e = /[\r\n]/.test(s + p) ? "No line breaks" : !s || bytes(s) > 32 ? "Network name: 1 to 32 bytes"
      : bytes(p) < 8 || bytes(p) > 63 ? "Password: 8 to 63 bytes" : "";
    if (e) setMsg({ t: e, bad: true }); else void put(`ssid=${s}\npass=${p}\n`);
  };
  return (
    <Show when={conf()}>
      <h3>Wi-Fi repeater</h3>
      {onSwitch()}
      <Row label="Network name"><input maxLength={32} value={ssid()} onInput={(e) => setSsid(e.currentTarget.value)} autocomplete="off" /></Row>
      <Row label="Password"><Pw value={pass()} onInput={setPass} autocomplete="new-password" /></Row>
      <div class="row"><button disabled={busy()} onClick={save}>Save</button><span class={msg().bad ? "err" : "dim"}>{msg().t}</span></div>
      <p class="dim">Devices on this network are on your home network too. The camera applies changes within 5 s.</p>
    </Show>
  );
}

// The lights-only-when-watched add-on: its on/off switch.
function LightsOnlyWhenWatched() {
  const { conf, msg, onSwitch } = addonConf("lights-only-when-watched");
  return (
    <Show when={conf()}>
      <h3>Lights only when watched</h3>
      {onSwitch()}
      <Show when={msg().bad}><p class="err">{msg().t}</p></Show>
      <p class="dim">At night, the infrared and white lights stay off while no one watches the video and nothing is
        recorded to the SD card. They come on as soon as someone starts watching.</p>
    </Show>
  );
}

// The local-only add-on: its on/off switch.
function LocalOnly() {
  const { conf, msg, onSwitch } = addonConf("local-only");
  return (
    <Show when={conf()}>
      <h3>Local-only mode</h3>
      {onSwitch()}
      <Show when={msg().bad}><p class="err">{msg().t}</p></Show>
      <p class="dim">Cuts the camera off from the internet: no cloud, no P2P, no internet time. Everything on your
        network keeps working, the Wi-Fi repeater too. Connections already open stay open until the next reboot. A
        factory reset turns it off.</p>
    </Show>
  );
}

// The light pins panel (lights-only-when-watched add-on): sets the light pins by hand. lightsd runs the command
// within 0.1 s and writes the pins' state back, so the panel reads the file again shortly after.
function LightPins() {
  const { conf, busy, msg, put, reload } = addonConf("light-pins");
  const send = async (cmd: string) => {
    await put(`cmd=${cmd}\n`);
    await new Promise((r) => setTimeout(r, cmd.startsWith("cut") ? 600 : 300));
    await reload().catch(() => {});
  };
  const b = (label: string, cmd: string) => <button disabled={busy()} onClick={() => void send(cmd)}>{label}</button>;
  const state = (s?: string) => <span class="dim">{s == "held" ? "off (no one watching)" : s}</span>;
  return (
    <Show when={conf()?.ir_pin || conf()?.white_pin || conf()?.cut_pins}>
      <h3>Light pins</h3>
      <Show when={conf()?.ir_pin}>
        <Row label={`Infrared LEDs (GPIO ${conf()?.ir_pin})`}><span>{b("On", "ir_on")} {b("Off", "ir_off")} {state(conf()?.ir)}</span></Row>
      </Show>
      <Show when={conf()?.white_pin}>
        <Row label={`White LED (GPIO ${conf()?.white_pin})`}><span>{b("On", "white_on")} {b("Off", "white_off")} {state(conf()?.white)}</span></Row>
      </Show>
      <Show when={conf()?.cut_pins}>
        <Row label={`IR-cut filter (GPIO ${conf()?.cut_pins})`}><span>{b("Night (out)", "cut_night")} {b("Day (in)", "cut_day")} {state(conf()?.cut)}</span></Row>
      </Show>
      <div class="row"><button disabled={busy()} onClick={() => void reload().catch(() => {})}>Refresh</button>
        <Show when={msg().bad}><span class="err">{msg().t}</span></Show></div>
      <p class="dim">Sets the lights by hand, whatever the day/night mode. The camera changes them again at its next
        day/night switch or mode change. While no one watches, lights-only-when-watched keeps the infrared and white
        lights off.</p>
    </Show>
  );
}

const TABS: Record<string, () => JSX.Element> = { Image, Video, Audio, Overlay, PTZ: PtzOptions, Device };

// The settings panel (a side panel on wide screens, a bottom sheet on phones); only its pane scrolls.
// A tab is built only while there is a connection (its parts call needCam).
export default function Settings(p: { ptz: boolean }) {
  const tabs = () => Object.keys(TABS).filter((t) => t != "PTZ" || p.ptz);
  const [tab, setTab] = createSignal(localStorage.getItem("tab") || "Image");
  const cur = () => (tabs().includes(tab()) ? tab() : "Image");
  const pick = (t: string) => { setTab(t); localStorage.setItem("tab", t); };
  return (
    <aside class="panel">
      <nav><For each={tabs()}>{(t) => <button classList={{ on: cur() == t }} onClick={() => pick(t)}>{t}</button>}</For></nav>
      <div class="pane"><Show when={cam() && cur()} keyed>{(t) => TABS[t]?.()}</Show></div>
    </aside>
  );
}
