import { auth } from "./state";
import { wsUrl } from "./dvrip";

// Add-on settings, through wsdvrip's /addon/NAME HTTP API on the page's own host: GET returns the add-on's config
// file (key=value lines), PUT with key=value lines sets those keys and keeps the others. 404: the firmware has no
// such add-on. The file on the camera is the truth; the page only shows and changes it.
export type AddonConf = Record<string, string>;

// the add-ons whose settings a backup keeps (light-pins is the pins' live state, not a setting)
export const BACKUP_ADDONS = ["wifi-repeater", "lights-only-when-watched", "local-only"];

export class AddonError extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}

export const confText = (c: AddonConf): string => Object.entries(c).map(([k, v]) => k + "=" + v).join("\n");

export async function addonReq(name: string, body?: string): Promise<AddonConf> {
  // admin with the password hash the page keeps after login (the only login the server takes)
  const r = await fetch(wsUrl().replace(/^ws/, "http") + "addon/" + name, { method: body == null ? "GET" : "PUT", body,
    headers: { Authorization: "Basic " + btoa("admin:" + (auth()?.h ?? "")) } });
  if (!r.ok) throw new AddonError(r.status == 401 ? "Refused: needs the admin login" : `Failed (HTTP ${r.status})`, r.status);
  // the last line of a key wins, as in the add-ons
  return Object.fromEntries((await r.text()).split("\n").filter((l) => l.includes("="))
    .map((l) => [l.slice(0, l.indexOf("=")), l.slice(l.indexOf("=") + 1)]));
}
