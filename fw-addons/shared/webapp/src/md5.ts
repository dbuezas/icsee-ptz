// MD5 (RFC 1321) of a UTF-8 string, as 16 bytes
export function md5(str: string): number[] {
  const m = new TextEncoder().encode(str), l = m.length, n = (((l + 8) >>> 6) + 1) << 4;
  const x = new Array<number>(n).fill(0), K: number[] = [], S = [7, 12, 17, 22, 5, 9, 14, 20, 4, 11, 16, 23, 6, 10, 15, 21];
  const w = (i: number): number => x[i] ?? 0;
  for (let i = 0; i < l; i++) x[i >> 2] = w(i >> 2) | ((m[i] ?? 0) << ((i % 4) * 8));
  x[l >> 2] = w(l >> 2) | (128 << ((l % 4) * 8));
  x[n - 2] = l * 8;
  for (let i = 0; i < 64; i++) K[i] = Math.floor(Math.abs(Math.sin(i + 1)) * 4294967296) | 0;
  let a = 1732584193, b = -271733879, c = -1732584194, d = 271733878;
  for (let i = 0; i < n; i += 16) {
    let A = a, B = b, C = c, D = d;
    for (let j = 0; j < 64; j++) {
      const r = j >> 4;
      const f = r == 0 ? (B & C) | (~B & D) : r == 1 ? (D & B) | (~D & C) : r == 2 ? B ^ C ^ D : C ^ (B | ~D);
      const g = r == 0 ? j : r == 1 ? (5 * j + 1) & 15 : r == 2 ? (3 * j + 5) & 15 : (7 * j) & 15;
      const s = S[r * 4 + (j & 3)] ?? 0, v = (A + f + (K[j] ?? 0) + w(i + g)) | 0;
      A = D; D = C; C = B; B = (B + ((v << s) | (v >>> (32 - s)))) | 0;
    }
    a = (a + A) | 0; b = (b + B) | 0; c = (c + C) | 0; d = (d + D) | 0;
  }
  return [a, b, c, d].flatMap((v) => [v & 255, (v >>> 8) & 255, (v >>> 16) & 255, v >>> 24]);
}

// The XM "sofia" password hash used by the DVRIP login: MD5, then each byte pair summed mod 62 -> [0-9A-Za-z]
export function sofia(pw: string): string {
  const h = md5(pw);
  let s = "";
  for (let i = 0; i < 8; i++) {
    const v = ((h[2 * i] ?? 0) + (h[2 * i + 1] ?? 0)) % 62;
    s += String.fromCharCode(v + (v < 10 ? 48 : v < 36 ? 55 : 61));
  }
  return s;
}
