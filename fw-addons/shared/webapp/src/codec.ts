// Annex B helpers and RFC 6381 codec strings, from the in-band parameter sets of a key frame.

export type VideoCodec = "h264" | "h265";
// One video frame from the camera: Annex B NAL units; key frames carry their parameter sets (SPS/PPS, VPS for H.265).
// w, h and fps are what the camera's frame header says (fps is the sensor rate, not always the real one).
export interface Frame {
  codec: VideoCodec;
  key: boolean;
  data: Uint8Array;
  fps?: number;
  w?: number;
  h?: number;
}

// byte i of a; 0 past the end (callers check lengths where it matters)
const at = (a: ArrayLike<number>, i: number): number => a[i] ?? 0;

export function nals(data: Uint8Array): Uint8Array[] {
  const starts: number[] = [];
  for (let i = 0; i + 3 < data.length; i++) {
    if (data[i] == 0 && data[i + 1] == 0 && data[i + 2] == 1) { starts.push(i + 3); i += 2; }
  }
  return starts.map((s, k) => data.subarray(s, k + 1 < starts.length ? at(starts, k + 1) - 3 : data.length));
}

// H.265 profile_tier_level (12 bytes) from an SPS NAL, emulation prevention bytes (00 00 03) removed
export function hevcPtl(sps: Uint8Array): number[] {
  const o: number[] = [];
  for (let i = 2, z = 0; i < sps.length && o.length < 13; i++) {
    const v = at(sps, i);
    if (z >= 2 && v == 3) { z = 0; continue; }
    z = v ? 0 : z + 1;
    o.push(v);
  }
  return o.slice(1); // skip vps id / max sub layers / nesting
}

export const nalType = (h265: boolean, n: Uint8Array): number => (h265 ? (at(n, 0) >> 1) & 63 : at(n, 0) & 31);

// the parameter sets of a key frame (H.264: SPS, PPS; H.265: VPS, SPS, PPS)
export const isParamSet = (h265: boolean, n: Uint8Array): boolean => {
  const t = nalType(h265, n);
  return h265 ? t >= 32 && t <= 34 : t == 7 || t == 8;
};
// a key frame's parameter sets as one string, to see when the stream's format changed (resolution, codec, ...)
export const paramSets = (f: Frame): string =>
  nals(f.data).filter((n) => isParamSet(f.codec == "h265", n)).map((n) => n.join(",")).join("|");

// "hev1.1.6.L123.B0" / "avc1.64001f"; `boxed` gives "hvc1" (parameter sets out of band, for MP4); null without an SPS
export function codecString(codec: VideoCodec, data: Uint8Array, boxed = false): string | null {
  const h265 = codec == "h265";
  const sps = nals(data).find((n) => nalType(h265, n) == (h265 ? 33 : 7));
  if (!sps) return null;
  if (!h265) return "avc1." + [at(sps, 1), at(sps, 2), at(sps, 3)].map((v) => v.toString(16).padStart(2, "0")).join("");
  const p = hevcPtl(sps);
  const p0 = at(p, 0);
  let compat = ((at(p, 1) << 24) | (at(p, 2) << 16) | (at(p, 3) << 8) | at(p, 4)) >>> 0, rev = 0;
  for (let i = 0; i < 32; i++) { rev = (rev << 1) | (compat & 1); compat >>>= 1; }
  const cons = p.slice(5, 11);
  while (cons.length && !cons[cons.length - 1]) cons.pop();
  return [boxed ? "hvc1" : "hev1", (p0 >> 6 ? "ABC".charAt((p0 >> 6) - 1) : "") + (p0 & 31), (rev >>> 0).toString(16),
    (p0 & 32 ? "H" : "L") + at(p, 11), ...cons.map((c) => c.toString(16).toUpperCase())].join(".");
}

// H.264 SPS that tells the decoder it may output each picture at once: adds VUI bitstream_restriction with
// max_num_reorder_frames = 0. Without it a decoder must assume reordering and hold up to a full DPB of pictures
// (16 at level 5.1: 1.3 s at 12.5 fps, the R80X30-PQ's MSE lag). Only for SPS that cannot reorder (no B
// slices: pic_order_cnt_type 2, Baseline/Main profiles without scaling lists); anything else comes back unchanged.
export function lowDelaySps(sps: Uint8Array): Uint8Array {
  const rbsp: number[] = [];
  for (let i = 1, z = 0; i < sps.length; i++) { // NAL payload without emulation prevention bytes
    const v = at(sps, i);
    if (z >= 2 && v == 3) { z = 0; continue; }
    z = v ? 0 : z + 1;
    rbsp.push(v);
  }
  class End extends Error {}
  let pos = 0;
  const bitAt = (p: number): number => {
    if (p >> 3 >= rbsp.length) throw new End();
    return (at(rbsp, p >> 3) >> (7 - (p & 7))) & 1;
  };
  const bit = (): number => bitAt(pos++);
  const bits = (n: number): number => { let v = 0; while (n--) v = v * 2 + bit(); return v; };
  const ue = (): number => { let z = 0; while (!bit()) if (++z > 31) throw new End(); return bits(z) + (1 << z) - 1; };
  const out: number[] = [];
  const put = (v: number, n: number): void => { while (n--) out.push((v >> n) & 1); };
  const putUe = (v: number): void => { const n = Math.floor(Math.log2(v + 1)); put(0, n); put(v + 1, n + 1); };
  const copy = (from: number): void => { for (let p = from; p < pos; p++) out.push(bitAt(p)); };
  const vuiEmpty = (): number[] => [0, 0, 0, 0, 0, 0, 0, 0]; // 8 absent VUI parts, no restriction yet
  const finish = (pre: number[], refs: number): Uint8Array => {
    out.push(...pre, 1); // bitstream_restriction_flag
    out.push(1); putUe(2); putUe(1); putUe(15); putUe(15); // mv over pic boundaries, bytes/bits denoms, mv lengths
    putUe(0); putUe(Math.max(1, refs)); // max_num_reorder_frames, max_dec_frame_buffering
    out.push(1); while (out.length & 7) out.push(0); // rbsp trailing bits
    const b = [at(sps, 0)];
    for (let i = 0, z = 0; i < out.length; i += 8) {
      let v = 0; for (let k = 0; k < 8; k++) v = v * 2 + at(out, i + k);
      if (z >= 2 && v <= 3) { b.push(3); z = 0; }
      b.push(v); z = v ? 0 : z + 1;
    }
    return new Uint8Array(b);
  };
  try {
    const profile = bits(8); bits(16); ue(); // constraint flags, level, sps id
    if (![66, 77, 88].includes(profile)) return sps; // High profiles: chroma format / scaling lists not handled
    ue(); // log2_max_frame_num
    if (ue() != 2) return sps; // pic_order_cnt_type: only 2 means output order = decoding order
    const refs = ue(); bits(1); ue(); ue(); // max_num_ref_frames, gaps flag, width, height
    if (!bit()) bit(); // frame_mbs_only, mb_adaptive
    bit(); // direct_8x8
    if (bit()) { ue(); ue(); ue(); ue(); } // cropping
    if (!bit()) { copy(0); out.pop(); out.push(1); return finish(vuiEmpty(), refs); }
    // VUI: copy everything up to bitstream_restriction_flag
    if (bit() && bits(8) == 255) bits(32); // aspect ratio
    if (bit()) bit(); // overscan
    if (bit()) { bits(4); if (bit()) bits(24); } // video signal type
    if (bit()) { ue(); ue(); } // chroma loc
    if (bit()) bits(65); // timing
    const hrd = (): void => { const n = ue() + 1; bits(8); for (let i = 0; i < n; i++) { ue(); ue(); bit(); } bits(20); };
    const nal = bit(); if (nal) hrd();
    const vcl = bit(); if (vcl) hrd();
    if (nal || vcl) bit(); // low_delay_hrd
    bit(); // pic_struct_present
    if (bit()) return sps; // bitstream_restriction already there: trust it
    copy(0); out.pop(); // all but the 0 flag
    return finish([], refs);
  } catch (e) {
    if (e instanceof End) return sps; // a short or odd SPS: left as it is
    throw e;
  }
}

// The picture size from an H.264 SPS NAL (cropping applied), for a stream that carries no size of its own (RTSP).
// Throws on an SPS too short to hold the size.
export function spsSize(sps: Uint8Array): { w: number; h: number } {
  const r: number[] = [];
  for (let i = 1, z = 0; i < sps.length; i++) {
    const b = at(sps, i);
    if (z >= 2 && b == 3) { z = 0; continue; }
    z = b ? 0 : z + 1;
    r.push(b);
  }
  let pos = 0;
  const bit = (): number => (at(r, pos >> 3) >> (7 - (pos++ & 7))) & 1;
  const bits = (n: number): number => { let v = 0; while (n--) v = v * 2 + bit(); return v; };
  const ue = (): number => { let z = 0; while (!bit()) if (++z > 31) throw new Error("ue"); return bits(z) + (1 << z) - 1; };
  const se = (): number => { const v = ue(); return v & 1 ? (v + 1) / 2 : -v / 2; };
  const profile = bits(8); bits(16); ue();
  let chroma = 1;
  if ([100, 110, 122, 244, 44, 83, 86, 118, 128, 138, 139, 134, 135].includes(profile)) {
    chroma = ue();
    if (chroma == 3) bit();
    ue(); ue(); bit();
    if (bit()) for (let i = 0; i < (chroma != 3 ? 8 : 12); i++) if (bit()) {
      let last = 8, next = 8;
      for (let j = 0; j < (i < 6 ? 16 : 64); j++) { if (next) next = (last + se() + 256) % 256; last = next || last; }
    }
  }
  ue();
  const poc = ue();
  if (poc == 0) ue();
  else if (poc == 1) { bit(); se(); se(); const n = ue(); for (let i = 0; i < n; i++) se(); }
  ue(); bit();
  const wm = ue() + 1, hm = ue() + 1, frameMbs = bit();
  if (!frameMbs) bit();
  bit();
  let cl = 0, cr = 0, ct = 0, cb = 0;
  if (bit()) { cl = ue(); cr = ue(); ct = ue(); cb = ue(); }
  const cx = chroma == 0 || chroma == 3 ? 1 : 2, cy = (chroma == 1 ? 2 : 1) * (2 - frameMbs);
  return { w: wm * 16 - (cl + cr) * cx, h: hm * 16 * (2 - frameMbs) - (ct + cb) * cy };
}
