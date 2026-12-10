# Stock firmware parts to write, with their flash offsets, and a check of their internal CRCs.
# Source: General_IPC_XM530V200_X2C-WR_WIFIXM713G.713g.Nat.dss_V5.00.R02.20231008_all.bin
import os, struct, zlib

PARTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stock-firmware")

# Zone where writing is allowed: NEVER u-boot/env (< 0x40000) or mtd (>= 0x7B0000).
SAFE_LO, SAFE_HI = 0x40000, 0x7B0000

# name -> (file, partition start, partition size)
PARTS = {
    "kernel": ("uImage.img", 0x040000, 0x180000),
    "romfs": ("romfs-x.cramfs.img", 0x1C0000, 0x140000),
    "user": ("user-x.cramfs.img", 0x300000, 0x470000),
    "custom": ("custom-x.cramfs.img", 0x770000, 0x040000),
}


def load(name):
    """Returns (offset, partition_size, payload). Checks the header, the offsets and the internal CRCs."""
    fn, off, psize = PARTS[name]
    d = open(os.path.join(PARTS_DIR, fn), "rb").read()
    magic, hcrc, tm, size, load_addr, ep, dcrc = struct.unpack(">7I", d[:28])
    assert magic == 0x27051956, f"{name}: not a uImage"
    h = bytearray(d[:64])
    h[4:8] = b"\0\0\0\0"
    assert zlib.crc32(h) == hcrc, f"{name}: bad header CRC"
    pay = d[64 : 64 + size]
    assert len(pay) == size and zlib.crc32(pay) == dcrc, f"{name}: bad data CRC"
    assert (
        load_addr == off
    ), f"{name}: the header says {load_addr:#x}, the partition is at {off:#x}"
    assert size <= psize, f"{name}: does not fit in the partition"
    assert (
        SAFE_LO <= off and off + psize <= SAFE_HI
    ), f"{name}: outside the allowed zone"
    if name == "kernel":
        k = pay  # the kernel uImage is written whole (with its own inner header)
        assert k[:4] == b"\x27\x05\x19\x56", "kernel: inner uImage header missing"
        kh = bytearray(k[:64])
        kcrc = struct.unpack(">I", kh[4:8])[0]
        kh[4:8] = b"\0\0\0\0"
        ksize, kdcrc = (
            struct.unpack(">I", k[12:16])[0],
            struct.unpack(">I", k[24:28])[0],
        )
        assert (
            zlib.crc32(kh) == kcrc and zlib.crc32(k[64 : 64 + ksize]) == kdcrc
        ), "kernel: bad inner CRC"
    else:
        csize = struct.unpack("<I", pay[4:8])[0]
        x = bytearray(pay[:csize])
        stored = struct.unpack("<I", x[32:36])[0]
        x[32:36] = b"\0\0\0\0"
        assert (
            pay[:4] == b"\x45\x3d\xcd\x28" and zlib.crc32(x) == stored
        ), f"{name}: bad cramfs CRC"
    return off, psize, pay


if __name__ == "__main__":
    for n in PARTS:
        off, psize, pay = load(n)
        print(
            f"{n:7} flash {off:#08x}..{off + psize:#08x}  payload {len(pay):#x}  crc32 {zlib.crc32(pay):08x}  OK"
        )
