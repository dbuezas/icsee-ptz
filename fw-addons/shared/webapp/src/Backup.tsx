import { createSignal, For, Show } from "solid-js";
import { device, needCam } from "./state";
import { Button, toast, type Json } from "./ui";
import type { Dvrip } from "./dvrip";
import { errorText } from "./dvrip";
import { isObj, obj, str, type JsonObj } from "./json";
import { addonReq, AddonError, BACKUP_ADDONS, confText, restoreConf, sameConf, type AddonConf } from "./addon";

// Export / import of the whole configuration with the plain DVRIP config commands (not the binary ConfigExport),
// so a file works across XM/Sofia cameras. getconfig of a group ("Camera") returns all its sections at once; the
// file keeps them one by one ("Camera.Param"), and import writes back only the sections picked, one setconfig each.
// Only groups are read: no camera lists its section names, and reading groups is one request each.
// The add-ons' settings go in the same file, as "addon:NAME" sections (their key=value lines as an object), read and
// written through /addon/NAME (admin login only).
const GROUPS = "General Camera AVEnc NetWork Detect Alarm Uart Storage System Record fVideo Consumer Custom Frequent IPAdaptive OEMcfg ExtDevIDConfig WIFINVR".split(" ");
// left out of an import unless asked for: they can cut the camera off the network or lock the user out
const RISKY = /^(NetWork|Frequent|IPAdaptive|Custom|OEMcfg|ExtDevIDConfig|WIFINVR)\.|User|Pwd|Wifi/i;
// counters and live status, not settings
const STATUS = /RebootCnt|ChnStatus|CheckNetState|DefinitionCfgTable/;

async function readAll(c: Dvrip): Promise<JsonObj> {
  const out: JsonObj = {};
  for (const g of GROUPS) { // one at a time: these cameras are small
    const v = await c.get(g).catch((): Json => null);
    if (isObj(v)) for (const [k, x] of Object.entries(v)) out[g + "." + k] = x;
    else if (v != null) out[g] = v;
  }
  return out;
}

// the settings of the add-ons this firmware has; `refused` when the login is not admin
async function readAddons(): Promise<{ addons: JsonObj; refused: boolean }> {
  const addons: JsonObj = {};
  let refused = false;
  for (const n of BACKUP_ADDONS) {
    try { addons["addon:" + n] = await addonReq(n); } catch (x) { if (x instanceof AddonError && x.status == 401) refused = true; }
  }
  return { addons, refused };
}

const ADDON = /^addon:/;
const asConf = (v: Json | undefined): AddonConf => Object.fromEntries(Object.entries(obj(v ?? null)).map(([k, x]) => [k, str(x)]));
// an add-on section is the same when its keys are, an empty value counting as a missing key (addon.ts)
const sameSection = (name: string, a: Json | undefined, b: Json | undefined): boolean =>
  ADDON.test(name) ? sameConf(asConf(a), asConf(b)) : same(a, b);
const writeSection = async (c: Dvrip, name: string, val: Json): Promise<string> => {
  if (!ADDON.test(name)) return c.set(name, val).then((x) => (obj(x).Ret == 603 ? "applied, needs a reboot" : "applied"));
  const n = name.replace(ADDON, "");
  await addonReq(n, confText(restoreConf(await addonReq(n), asConf(val))));
  return "applied";
};

const same = (a: Json | undefined, b: Json | undefined): boolean => JSON.stringify(a) == JSON.stringify(b);

interface Row { name: string; val: Json; missing: boolean; diff: boolean }
interface Import { meta: { model: string }; rows: Row[]; pick: Record<string, boolean>; done: Record<string, string> }

export default function Backup() {
  // one state: the file being imported, with each section's comparison, the choices and the results
  const [imp, setImp] = createSignal<Import | null>(null);
  const [risky, setRisky] = createSignal(false);
  const info = (): JsonObj => device()?.info ?? {};

  const exportAll = async () => {
    const { addons, refused } = await readAddons();
    const sections = { ...(await readAll(needCam())), ...addons }, i = info();
    const file = { format: "xm-dvrip-config/1", model: str(i.DeviceModel), serial: str(i.SerialNo), firmware: str(i.SoftWareVersion),
      exported: new Date().toISOString(), sections };
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(file, null, 1)], { type: "application/json" }));
    a.download = `config-${file.model || "camera"}-${file.serial.slice(-6)}-${file.exported.slice(0, 10)}.json`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    toast(`Exported ${Object.keys(sections).length} sections` + (refused ? " (add-on settings left out: they need the admin login)" : ""));
  };

  const open = async (e: { currentTarget: HTMLInputElement }) => {
    const input = e.currentTarget, f = input.files?.[0];
    input.value = "";
    if (!f) return;
    let file: Json;
    try { file = JSON.parse(await f.text()) as Json; } catch { file = null; }
    const sections = isObj(file) && isObj(file.sections) ? file.sections : null;
    if (!sections) return toast("Not a configuration file", true);
    const meta = { model: str(obj(file).model) };
    const now = { ...(await readAll(needCam())), ...(await readAddons()).addons };
    const rows = Object.entries(sections).filter(([n]) => !STATUS.test(n))
      .map(([name, val]) => ({ name, val, missing: !(name in now), diff: !sameSection(name, val, now[name]) }));
    setImp({ meta, rows, pick: {}, done: {} });
  };
  // a section is chosen by the user's click, else by default: it differs, exists here and is not risky
  const chosen = (r: Row): boolean => !r.missing && r.diff && (!RISKY.test(r.name) || risky()) && (imp()?.pick[r.name] ?? !RISKY.test(r.name));
  const toggle = (r: Row) => setImp((s) => s && { ...s, pick: { ...s.pick, [r.name]: !chosen(r) } });
  const apply = async () => {
    for (const r of imp()?.rows.filter(chosen) ?? []) {
      const res = await writeSection(needCam(), r.name, r.val).catch((x: unknown) => "failed: " + errorText(x));
      setImp((s) => s && { ...s, done: { ...s.done, [r.name]: res } });
    }
    toast("Import done");
  };

  return (
    <>
      <h3>Configuration backup</h3>
      <p class="dim">Export saves every setting the camera reports, and the add-ons' settings, in one JSON file (it includes
        the WiFi key and any other passwords in the configuration: keep it private). Import shows what differs and applies
        the sections you pick. Add-on settings need the admin login.</p>
      <div class="btns">
        <Button class="g" onClick={exportAll}>Export</Button>
        <label class="btn g">Import...<input type="file" accept=".json,application/json" hidden onChange={(e) => open(e).catch((x: unknown) => toast(errorText(x), true))} /></label>
      </div>
      <Show when={imp()}>
        {(s) => {
          const changed = () => s().rows.filter((r) => r.diff && !r.missing);
          return (
            <div class="imp">
              <Show when={s().meta.model != str(info().DeviceModel)}>
                <p class="err">This file is from a {s().meta.model || "different camera"}; this camera is a {str(info().DeviceModel)}.</p>
              </Show>
              <p class="dim">{changed().length} of {s().rows.length} sections differ from the camera
                {s().rows.some((r) => r.missing) ? "; sections this camera does not have are skipped" : ""}.</p>
              <label class="row"><input type="checkbox" checked={risky()} onChange={(e) => setRisky(e.currentTarget.checked)} />
                Include network, WiFi and user sections</label>
              <Show when={risky()}><p class="err">These can cut the camera off the network or lock you out.</p></Show>
              <div class="list">
                <For each={changed()}>
                  {(r) => (
                    <label class="row" classList={{ dim: RISKY.test(r.name) && !risky() }}>
                      <input type="checkbox" checked={chosen(r)} disabled={RISKY.test(r.name) && !risky()} onChange={() => toggle(r)} />
                      <span class="sp">{r.name}</span><small class="dim">{s().done[r.name]}</small>
                    </label>
                  )}
                </For>
              </div>
              <div class="btns">
                <Button onClick={apply}>Apply {s().rows.filter(chosen).length} sections</Button>
                <button class="g" onClick={() => setImp(null)}>Close</button>
              </div>
            </div>
          );
        }}
      </Show>
    </>
  );
}
