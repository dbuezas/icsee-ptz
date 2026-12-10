#!/usr/bin/env python3
# xmpack.py OUT.bin NAME:IMAGE:START:END [...]
# Build an all.bin for the vendor upgrader (/bin/upgrader, in romfs) of the Goke G4-WR, with only the listed partitions.
# Each image is padded with 0xff to END-START-64 bytes and gets the 64-byte XM header: a uImage header whose load
# address is the flash START and entry point the flash END (checked against official X2C images: byte-identical).
# The InstallDesc needs SupportFlashType with this camera's flash ID, or the upgrader refuses ("old program no support
# this flash") and reboots without writing. Example (/usr of the G4-WR, 0x320000..0x740000):
#   xmpack.py usr.bin usr-x.squashfs.img:usr.sqfs:0x320000:0x740000
import json, struct, sys, time, zipfile, zlib

HARDWARE = "IPC_GK7202V300_G4-WR_S38"  # /mnt/custom/ProductDefinition
FLASH_ID = "0x00204017"  # XM25QH64C, as the upgrader prints it ("flashID:0x204017")


def header(data, start, end, name=b"linux", typ=2):
    h = struct.pack(
        ">IIIIIIIBBBB32s",
        0x27051956,
        0,
        int(time.time()),
        len(data),
        start,
        end,
        zlib.crc32(data),
        5,
        2,
        typ,
        1,
        name,
    )
    return h[:4] + struct.pack(">I", zlib.crc32(h)) + h[8:]


cmds, files = [], {}
for spec in sys.argv[2:]:
    name, path, start, end = spec.split(":")
    start, end = int(start, 0), int(end, 0)
    d = open(path, "rb").read()
    room = end - start - 64
    assert len(d) <= room, f"{path}: {len(d)} bytes, room {room}"
    d += b"\xff" * (room - len(d))
    files[name] = header(d, start, end) + d
    cmds.append({"Command": "Burn", "FileName": name})
desc = {
    "UpgradeCommand": cmds,
    "Hardware": HARDWARE,
    "Vendor": "General",
    "CompatibleVersion": 1,
    "SupportFlashType": [{"FlashID": FLASH_ID}],
}
with zipfile.ZipFile(sys.argv[1], "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("InstallDesc", json.dumps(desc, indent="\t"))
    for n, b in files.items():
        z.writestr(n, b)
print("wrote", sys.argv[1], [(n, len(b)) for n, b in files.items()])
