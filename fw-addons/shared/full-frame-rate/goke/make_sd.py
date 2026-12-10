#!/usr/bin/env python3
"""make_sd.py USR_DIR OUT_DIR [FPS]: build the full-frame-rate override for the Goke G4-WR camera.

Reads /usr/jsons/GK7202V300_IPC_G4-WR_LIBXMCAP.json from an unpacked usr partition (USR_DIR), decodes it
(XMFV1001: byte k rotated left by (k+1)&7, see ../README.md), and writes OUT_DIR/full-frame-rate/{LIBXMCAP.json,full-frame-rate-sd.sh}:
- the sensor frame rate ("ispFrameRate") set to FPS (default 25), and
- 1080P (1920x1080, the sensor's own size) added as a main stream size, at up to FPS: stock offers only 3M and 4M,
  which are the 1080p picture scaled up.
"""

import os, re, shutil, sys

usr, sd = sys.argv[1], sys.argv[2]
fps = int(sys.argv[3]) if len(sys.argv) > 3 else 25
d = open(os.path.join(usr, "jsons/GK7202V300_IPC_G4-WR_LIBXMCAP.json"), "rb").read()
assert d[:8] == b"XMFV1001", d[:8]
t = bytes(
    ((b << r) | (b >> (8 - r))) & 0xFF if r else b
    for b, r in ((b, (k + 1) & 7) for k, b in enumerate(d[8:]))
)
t = t.decode()


def sub(pat, rep, s):
    s, n = re.subn(pat, rep, s)
    assert n == 1, f"expected one match of {pat!r}, found {n}"
    return s


t = sub(
    r'"ispFrameRate":\s*\[\s*\d+\s*,\s*\d+\s*\]', f'"ispFrameRate":[{fps}, {fps}]', t
)
t = sub(r'("CaptureSizes":\s*\{)', r'\1\n\t\t"1080P": [1920, 1080, 1080],', t)
t = sub(r'"EncCapSizeSrcs": \["3M","4M"\]', '"EncCapSizeSrcs": ["1080P","3M","4M"]', t)
t = sub(r'("DstFpsMax": \{)', rf'\1\n                    "1080P": {fps},', t)
t = sub(r'("Main2SecondMappings": \{)', r'\1\n\t\t\t"1080P":["D1","CIF"],', t)
out = os.path.join(sd, "full-frame-rate")
os.makedirs(out, exist_ok=True)
open(os.path.join(out, "LIBXMCAP.json"), "w").write(t)
shutil.copy(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "full-frame-rate-sd.sh"),
    os.path.join(out, "full-frame-rate-sd.sh"),
)
print(
    f"wrote {out}/LIBXMCAP.json (ispFrameRate {fps}, 1080P added) and full-frame-rate-sd.sh"
)
