// Groups the open ports for the Device tab. The input is GET /ports from the camera's bridge: one "proto port program"
// line per port that is open to the network, read from the kernel. A port is never hidden: one that no table knows
// still shows, as "unknown use" or in the "Unknown" group. Shared by the XM and the CareCam pages (one copy each).
//
// Same layout everywhere: the group title is always the owner (the add-on or app), and each row is always
// "program: use", so the program name and the owner each have one fixed place.

export type PortGroup = { title: string; rows: { port: string; use: string }[] };

export const UNKNOWN = "Unknown";

// owners: process name -> the add-on or app it belongs to
// uses: "proto port" -> what the port is for; "program proto" -> the use of a port of that program that is not in
//   the table by number (a random port, e.g. a second socket the program binds to port 0)
// firmware: the owner name of the camera's own firmware; its group comes right after the unknown one
export function groupPorts(
  lines: string[],
  owners: Record<string, string>,
  uses: Record<string, string>,
  firmware: string,
): PortGroup[] {
  type Row = { proto: string; port: number; prog: string };
  const groups = new Map<string, Row[]>();
  for (const l of lines) {
    const m = /^(\w+) (\d+) (\S+)/.exec(l);
    if (!m) continue;
    const [, proto, port, prog] = m as unknown as [string, string, string, string];
    const title = owners[prog] ?? UNKNOWN;
    const rows = groups.get(title) ?? [];
    groups.set(title, rows);
    rows.push({ proto, port: +port, prog });
  }
  // unknown first (a port nobody recognises is the one worth a look), then the firmware, then the rest as they came
  const rank = (title: string) => (title == UNKNOWN ? 0 : title == firmware ? 1 : 2);
  return [...groups]
    .sort(([a], [b]) => rank(a) - rank(b))
    .map(([title, rows]) => ({
      title,
      rows: rows
        .sort((a, b) => a.proto.localeCompare(b.proto) || a.port - b.port)
        .map((r) => {
          const use = uses[`${r.proto} ${r.port}`] ?? uses[`${r.prog} ${r.proto}`] ?? "unknown use";
          return { port: `${r.port}/${r.proto}`, use: `${r.prog == "?" ? "(no program)" : r.prog}: ${use}` };
        }),
    }));
}
