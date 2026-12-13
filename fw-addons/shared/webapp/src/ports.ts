// Groups the open ports for the Device tab. The input is GET /ports from the camera's bridge: one "proto port program"
// line per port that is open to the network, read from the kernel. A port is never hidden: one that no table knows
// still shows, as "unknown use" or under an "unknown" group. Shared by the XM and the CareCam pages (one copy each).

export type PortGroup = { title: string; rows: { port: string; use: string }[] };

// owners: process name -> the add-on or app it belongs to (this also labels a random port of a known program)
// uses: "proto port" -> what the port is for
// firmware: the owner name of the camera's own firmware; its group comes right after the unknown ones
export function groupPorts(
  lines: string[],
  owners: Record<string, string>,
  uses: Record<string, string>,
  firmware: string,
): PortGroup[] {
  type Row = { proto: string; port: number; prog: string };
  const groups = new Map<string, { known: boolean; progs: Set<string>; rows: Row[] }>();
  for (const l of lines) {
    const m = /^(\w+) (\d+) (\S+)/.exec(l);
    if (!m) continue;
    const [, proto, port, prog] = m as unknown as [string, string, string, string];
    const owner = owners[prog];
    const title = owner ?? (prog == "?" ? "Unknown program" : `${prog} (unknown add-on or app)`);
    let g = groups.get(title);
    if (!g) groups.set(title, (g = { known: !!owner, progs: new Set(), rows: [] }));
    g.progs.add(prog);
    g.rows.push({ proto, port: +port, prog });
  }
  // unknown first (a port nobody recognises is the one worth a look), then the firmware, then the rest as they came
  const rank = (title: string, known: boolean) => (!known ? 0 : title == firmware ? 1 : 2);
  return [...groups]
    .sort(([ta, a], [tb, b]) => rank(ta, a.known) - rank(tb, b.known))
    .map(([title, g]) => {
      const one = g.known && g.progs.size == 1; // a single program: name it once, in the title
      const rows = g.rows
        .sort((a, b) => a.proto.localeCompare(b.proto) || a.port - b.port)
        .map((r) => {
          const use = uses[`${r.proto} ${r.port}`] ?? "unknown use";
          return { port: `${r.port}/${r.proto}`, use: one || !g.known ? use : `${use} (${r.prog})` };
        });
      return { title: one ? `${title} (${[...g.progs][0]})` : title, rows };
    });
}
