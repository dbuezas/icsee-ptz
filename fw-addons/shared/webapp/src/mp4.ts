// Minimal fragmented MP4 muxer: Annex B H.264/H.265 key/delta frames -> MSE segments.
// MSE (unlike WebCodecs) also works on a plain-http page, which is how a camera's page is served.
import { type Frame, nals, nalType, hevcPtl, codecString, lowDelaySps, isParamSet } from "./codec";

export const TS = 90000; // timescale
type Bytes = number[];
const u32 = (v: number): Bytes => [(v >>> 24) & 255, (v >>> 16) & 255, (v >>> 8) & 255, v & 255];
const u16 = (v: number): Bytes => [(v >> 8) & 255, v & 255];
const str = (s: string): Bytes => [...s].map((c) => c.charCodeAt(0));
function box(type: string, ...parts: (Bytes | Uint8Array)[]): Bytes {
  const body = parts.flatMap((p) => (p instanceof Uint8Array ? [...p] : p));
  return [...u32(body.length + 8), ...str(type), ...body];
}
const full = (type: string, vf: number, ...parts: (Bytes | Uint8Array)[]): Bytes => box(type, u32(vf), ...parts);
const zeros = (n: number): Bytes => new Array<number>(n).fill(0);
const MATRIX = [...u32(0x10000), ...zeros(12), ...u32(0x10000), ...zeros(12), ...u32(0x40000000)];

export interface Init {
  mime: string; // MSE type, e.g. video/mp4; codecs="avc1.4d001f"
  codec: string;
  data: Uint8Array<ArrayBuffer>; // the init segment (ftyp + moov)
}

// Init segment + MSE type from the parameter sets in a key frame; null if they are missing
export function init(f: Frame): Init | null {
  const h265 = f.codec == "h265";
  const ps = new Map<number, Uint8Array>();
  for (const n of nals(f.data)) if (isParamSet(h265, n)) ps.set(nalType(h265, n), n);
  let cfg: Bytes, entry: string;
  if (h265) {
    const vps = ps.get(32), sps = ps.get(33), pps = ps.get(34);
    if (!vps || !sps || !pps) return null;
    const p = hevcPtl(sps);
    const arr = (t: number, n: Uint8Array): Bytes => [0x80 | t, ...u16(1), ...u16(n.length), ...n];
    cfg = box("hvcC", [1, ...p, 0xf0, 0, 0xfc, 0xfd, 0xf8, 0xf8, 0, 0, 0x0f, 3], arr(32, vps), arr(33, sps), arr(34, pps));
    entry = "hvc1";
  } else {
    const raw = ps.get(7), pps = ps.get(8);
    if (!raw || !pps) return null;
    const sps = lowDelaySps(raw);
    cfg = box("avcC", [1, sps[1] ?? 0, sps[2] ?? 0, sps[3] ?? 0, 0xff, 0xe1, ...u16(sps.length), ...sps, 1, ...u16(pps.length), ...pps]);
    entry = "avc1";
  }
  const codec = codecString(f.codec, f.data, true);
  if (!codec) return null;
  const w = f.w ?? 0, h = f.h ?? 0;
  const sample = box(entry, zeros(6), u16(1), zeros(16), u16(w), u16(h), u32(0x480000), u32(0x480000), zeros(4), u16(1),
    zeros(32), u16(24), u16(0xffff), cfg);
  const stbl = box("stbl", full("stsd", 0, u32(1), sample), full("stts", 0, u32(0)), full("stsc", 0, u32(0)),
    full("stsz", 0, u32(0), u32(0)), full("stco", 0, u32(0)));
  const minf = box("minf", full("vmhd", 1, zeros(8)), box("dinf", full("dref", 0, u32(1), full("url ", 1))), stbl);
  const mdia = box("mdia", full("mdhd", 0, zeros(8), u32(TS), zeros(4), u16(0x55c4), zeros(2)),
    full("hdlr", 0, zeros(4), str("vide"), zeros(12), str("video"), [0]), minf);
  const trak = box("trak", full("tkhd", 3, zeros(8), u32(1), zeros(4), zeros(4), zeros(8), zeros(8), MATRIX, u32(w << 16), u32(h << 16)), mdia);
  const moov = box("moov", full("mvhd", 0, zeros(8), u32(1000), zeros(4), u32(0x10000), u16(0x100), zeros(10), MATRIX, zeros(24), u32(2)),
    trak, box("mvex", full("trex", 0, u32(1), u32(1), zeros(12))));
  return { mime: `video/mp4; codecs="${codec}"`, codec, data: new Uint8Array([...box("ftyp", str("isom"), u32(0x200), str("isomiso6mp41")), ...moov]) };
}

// One frame -> moof + mdat. Parameter sets stay out of the samples (they are in the init segment).
export function fragment(f: Frame, seq: number, time: number, dur: number): Uint8Array<ArrayBuffer> {
  const h265 = f.codec == "h265", parts = nals(f.data).filter((n) => !isParamSet(h265, n));
  const size = parts.reduce((s, n) => s + 4 + n.length, 0);
  const trun = (off: number) => full("trun", 0x701, u32(1), u32(off), u32(dur), u32(size), u32(f.key ? 0x2000000 : 0x1010000));
  const traf = (off: number) => box("traf", full("tfhd", 0x20000, u32(1)), full("tfdt", 0x1000000, u32(Math.floor(time / 2 ** 32)), u32(time >>> 0)), trun(off));
  const moofLen = box("moof", full("mfhd", 0, u32(seq)), traf(0)).length;
  const moof = box("moof", full("mfhd", 0, u32(seq)), traf(moofLen + 8));
  const out = new Uint8Array(moof.length + 8 + size);
  out.set(moof);
  out.set([...u32(size + 8), ...str("mdat")], moof.length);
  let o = moof.length + 8;
  for (const n of parts) { out.set(u32(n.length), o); out.set(n, o + 4); o += 4 + n.length; }
  return out;
}
