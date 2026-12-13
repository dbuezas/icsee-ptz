// Live sound: the camera's G.711 frames (8 kHz, one channel), decoded to samples and played through Web Audio.
// Each frame is scheduled right after the one before; a small lead (0.15 s) rides out jitter, and when the queue runs
// dry or falls more than a second behind it starts again from now, so the sound never drifts far from the picture.

export type Law = "alaw" | "ulaw";

const table = (f: (v: number) => number): Float32Array => Float32Array.from({ length: 256 }, (_, v) => f(v) / 32768);
const ALAW = table((a) => {
  a ^= 0x55;
  const seg = (a & 0x70) >> 4;
  let t = ((a & 0x0f) << 4) + 8;
  if (seg) t = (t + 0x100) << (seg - 1);
  return a & 0x80 ? t : -t;
});
const ULAW = table((u) => {
  u = ~u & 0xff;
  const t = (((u & 0x0f) << 3) + 0x84) << ((u & 0x70) >> 4);
  return u & 0x80 ? 0x84 - t : t - 0x84;
});

export class SoundPlayer {
  private ctx = new AudioContext();
  private next = 0;

  // call from a click: browsers only start sound after the user asked for it
  resume(): Promise<void> { return this.ctx.resume(); }

  push(data: Uint8Array, law: Law, rate = 8000): void {
    if (this.ctx.state != "running" || !data.length) return;
    const t = law == "alaw" ? ALAW : ULAW, buf = this.ctx.createBuffer(1, data.length, rate), ch = buf.getChannelData(0);
    for (let i = 0; i < data.length; i++) ch[i] = t[data[i] ?? 0] ?? 0;
    const src = this.ctx.createBufferSource();
    src.buffer = buf;
    src.connect(this.ctx.destination);
    const now = this.ctx.currentTime;
    if (this.next < now + 0.02 || this.next > now + 1) this.next = now + 0.15;
    src.start(this.next);
    this.next += buf.duration;
  }

  close(): void { void this.ctx.close(); }
}
