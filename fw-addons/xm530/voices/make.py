#!/usr/bin/env python3
"""Generate short English voice prompts for the XM530 camera (see README.md).

Usage: ORIG_MUSIC=<stock share/music> python make.py [voice_key...]

Output per voice in out/<voice>/:
  pcm/<name>_english.pcm   headerless G.711 A-law, 8 kHz mono (what goes on the camera)
  wav/<name>.wav           full-rate processed speech (16-bit)
  wav8k/<name>.wav         the .pcm decoded back to 16-bit 8 kHz wav (what the camera plays)
  preview_<voice>.wav      all clips concatenated (8 kHz decoded), 0.4 s gaps
  table.md                 size/duration table
"""

import sys, os, zlib, wave, shutil
import numpy as np
from scipy.signal import resample_poly, butter, sosfilt
import audioop  # audioop-lts, only used to cross-check my encoder

HERE = os.path.dirname(os.path.abspath(__file__))
ORIG = os.environ[
    "ORIG_MUSIC"
]  # the stock /usr/share/music, unpacked from an official all.bin

TEXTS = {
    "dengdailianjie": "Waiting for connection.",
    "huanyingguanglin": "Hello, welcome!",
    "huifuchuchang": "Restoring factory settings.",
    "jiankongquyu": "This area is monitored.",
    "jingjiequyu": "Warning! Please leave.",
    "jinruzhilian": "Quick setup mode.",
    "jinzhitingche": "No parking here.",
    "kuaisupeizhi": "Quick configuration.",
    "lianjiechenggong": "Connected.",
    "mimacuowu": "Wrong password.",
    "qingwuchupeng": "Please don't touch.",
    "qingwupanpa": "Danger! Do not climb.",
    "shuishenweixian": "Danger, deep water!",
    "sirenlingyu": "Private area. No entry.",
    "weixianquyu": "Danger zone. Keep out.",
    "welcome": "Welcome!",
    "zhengzailianjie": "Connecting.",
}
COPY = ["qrcodesuccess"]  # beep, copied unchanged


# ---------- synthesis ----------
def synth_kokoro(voice, speed):
    from kokoro_onnx import Kokoro

    k = Kokoro(f"{HERE}/voices/kokoro-v1.0.int8.onnx", f"{HERE}/voices/voices-v1.0.bin")

    def f(text):
        a, sr = k.create(text, voice=voice, speed=speed, lang="en-us")
        return np.asarray(a, dtype=np.float64), sr

    return f


def synth_piper(model, length_scale):
    from piper_tts import PiperVoice, SynthesisConfig

    v = PiperVoice.load(f"{HERE}/voices/{model}.onnx")
    cfg = SynthesisConfig(length_scale=length_scale, normalize_audio=True)

    def f(text):
        chunks = list(v.synthesize(text, syn_config=cfg))
        a = np.concatenate([c.audio_float_array for c in chunks]).astype(np.float64)
        return a, chunks[0].sample_rate

    return f


VOICES = {
    "kokoro_af_heart": lambda: synth_kokoro("af_heart", 1.1),
    "piper_lessac_high": lambda: synth_piper("en_US-lessac-high", 0.9),
    "kokoro_am_michael": lambda: synth_kokoro("am_michael", 1.1),
}


# ---------- processing ----------
def trim(a, sr, keep=0.05, thr_db=-40):
    env = np.abs(a)
    thr = env.max() * 10 ** (thr_db / 20)
    idx = np.nonzero(env > thr)[0]
    k = int(keep * sr)
    return a[max(0, idx[0] - k) : min(len(a), idx[-1] + 1 + k)]


def compress(x, sr, thr_db=-18, ratio=3.0, att=0.003, rel=0.08):
    """Feed-forward peak compressor (envelope follower)."""
    x = x / np.max(np.abs(x))
    a_att, a_rel = np.exp(-1 / (att * sr)), np.exp(-1 / (rel * sr))
    env = np.empty_like(x)
    e = 0.0
    for i, v in enumerate(np.abs(x)):
        c = a_att if v > e else a_rel
        e = c * e + (1 - c) * v
        env[i] = e
    lvl = 20 * np.log10(np.maximum(env, 1e-9))
    over = np.maximum(lvl - thr_db, 0)
    gain_db = -over * (1 - 1 / ratio)
    return x * 10 ** (gain_db / 20)


def fade(x, sr, ms=5):
    n = int(sr * ms / 1000)
    r = np.linspace(0, 1, n)
    x[:n] *= r
    x[-n:] *= r[::-1]
    return x


def process(a, sr):
    a = trim(a, sr)
    a = sosfilt(
        butter(2, 150, "highpass", fs=sr, output="sos"), a
    )  # tiny speaker: no bass
    full = a / np.max(np.abs(a)) * 10 ** (-1 / 20)
    g = np.gcd(sr, 8000)
    b = resample_poly(a, 8000 // g, sr // g)  # polyphase with anti-alias filter
    b = compress(b, 8000)
    b = fade(b, 8000)
    b = b / np.max(np.abs(b)) * 10 ** (-1 / 20)  # peak -1 dBFS
    return full, b


# ---------- G.711 A-law ----------
def alaw_encode(pcm16):  # Sun g711.c linear2alaw
    out = bytearray(len(pcm16))
    for i, s in enumerate(pcm16.astype(np.int32)):
        s >>= 3  # 13-bit
        if s >= 0:
            mask = 0xD5
        else:
            mask = 0x55
            s = -s - 1
        seg = 0
        while seg < 8 and s > (0x1F, 0x3F, 0x7F, 0xFF, 0x1FF, 0x3FF, 0x7FF, 0xFFF)[seg]:
            seg += 1
        if seg >= 8:
            out[i] = 0x7F ^ mask
            continue
        aval = seg << 4
        aval |= (s >> 1) & 0xF if seg < 2 else (s >> seg) & 0xF
        out[i] = aval ^ mask
    return bytes(out)


def alaw_decode(b):
    out = np.empty(len(b), dtype=np.int16)
    for i, v in enumerate(b):
        v ^= 0x55
        t = (v & 0x0F) << 4
        seg = (v & 0x70) >> 4
        if seg == 0:
            t += 8
        elif seg == 1:
            t += 0x108
        else:
            t = (t + 0x108) << (seg - 1)
        out[i] = t if v & 0x80 else -t
    return out


def write_wav(path, pcm16, sr):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(np.asarray(pcm16, dtype="<i2").tobytes())


def cramfs_size(data):
    return sum(
        len(zlib.compress(data[i : i + 4096], 9)) for i in range(0, len(data), 4096)
    )


def main(voice_key):
    out = f"{HERE}/out/{voice_key}"
    shutil.rmtree(out, ignore_errors=True)
    for d in ("pcm", "wav", "wav8k"):
        os.makedirs(f"{out}/{d}")
    syn = VOICES[voice_key]()
    rows, preview = [], []
    gap = np.zeros(3200, dtype=np.int16)
    for name in sorted(list(TEXTS) + COPY):
        fn = f"{name}_english.pcm"
        old = open(f"{ORIG}/{fn}", "rb").read()
        if name in COPY:
            new = old
            text = "(beep, unchanged)"
        else:
            text = TEXTS[name]
            a, sr = syn(text)
            full, b8 = process(a, sr)
            write_wav(f"{out}/wav/{name}.wav", np.round(full * 32767), sr)
            pcm16 = np.round(b8 * 32767).astype(np.int16)
            new = alaw_encode(pcm16)
            assert new == audioop.lin2alaw(pcm16.astype("<i2").tobytes(), 2), name
        dec = alaw_decode(new)
        assert np.array_equal(dec, np.frombuffer(audioop.alaw2lin(new, 2), "<i2")), name
        assert alaw_encode(dec) == new  # round trip
        open(f"{out}/pcm/{fn}", "wb").write(new)
        write_wav(f"{out}/wav8k/{name}.wav", dec, 8000)
        preview += [dec, gap]
        rows.append(
            (
                fn,
                text,
                len(old) / 8000,
                len(new) / 8000,
                cramfs_size(old),
                cramfs_size(new),
            )
        )
    write_wav(f"{out}/preview_{voice_key}.wav", np.concatenate(preview), 8000)
    lines = [
        f"### {voice_key}",
        "",
        "| file | new text | old s | new s | old KB | new KB |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for fn, t, os_, ns, oc, nc in rows:
        lines.append(
            f"| {fn} | {t} | {os_:.2f} | {ns:.2f} | {oc/1024:.1f} | {nc/1024:.1f} |"
        )
    T = [sum(r[i] for r in rows) for i in (2, 3, 4, 5)]
    lines.append(
        f"| **total** | | {T[0]:.2f} | {T[1]:.2f} | {T[2]/1024:.1f} | {T[3]/1024:.1f} |"
    )
    lines.append(
        f"\nSaving: {(T[2]-T[3])/1024:.1f} KB compressed ({100*(1-T[3]/T[2]):.0f}%), "
        f"raw {T[0]*8000/1024:.0f} -> {T[1]*8000/1024:.0f} KB"
    )
    open(f"{out}/table.md", "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    for v in sys.argv[1:] or VOICES:
        main(v)
