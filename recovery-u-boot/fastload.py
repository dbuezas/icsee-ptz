# Fast binary upload to the camera's RAM with the small recv.bin program. Writes RAM only.
# As a module: upload(p, data, dst, baud) -> True if u-boot's crc32 matches.
# Directly (test): fastload.py PART   (uploads that stock part to 0x81000000 and checks it)
import sys, os, time, struct, fcntl, termios, zlib, re

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from serlib import Port

CODE_ADDR = 0x80F01000
UARTCLK = 24_000_000
IOSSIOSPEED = 0x80085402
# RAM that is safe to write without overwriting u-boot (stack 0x81B85F30, reloc 0x81F96000) or the programs.
RAM_OK = [(0x80008000, 0x80F00000), (0x80F02000, 0x81A00000)]


def set_speed(fd, b):
    fcntl.ioctl(fd, IOSSIOSPEED, struct.pack("L", b))


def divisors(baud):
    div = UARTCLK / (16 * baud)
    ibrd = int(div)
    fbrd = int(round((div - ibrd) * 64))
    if fbrd == 64:
        ibrd, fbrd = ibrd + 1, 0
    return ibrd, fbrd


def ram_crc(p, addr, n):
    r = p.cmd("crc32 %x %x" % (addr, n), 60)
    m = re.search(r"==>\s*([0-9a-f]{8})", r)
    return m.group(1) if m else None


def load_code(p):
    code = open(os.path.join(HERE, "recv.bin"), "rb").read()
    want = "%08x" % zlib.crc32(code[:0x100])
    if ram_crc(p, CODE_ADDR, 0x100) != want:
        for i in range(0, len(code), 4):
            w = struct.unpack("<I", code[i : i + 4].ljust(4, b"\0"))[0]
            p.cmd("mw.l %x %08x" % (CODE_ADDR + i, w))
        assert (
            ram_crc(p, CODE_ADDR, 0x100) == want
        ), "recv.bin did not land correctly in RAM"


def upload(p, data, dst, baud=1500000):
    assert any(
        lo <= dst and dst + len(data) <= hi for lo, hi in RAM_OK
    ), f"destination {dst:#x} is outside the safe RAM"
    load_code(p)
    ibrd, fbrd = divisors(baud)
    for off, v in [(4, dst), (8, len(data)), (12, ibrd), (16, fbrd)]:
        p.cmd("mw.l %x %x" % (CODE_ADDR + 0x104 + off, v))
    p._stamp(f"fastload: uploading {len(data):#x} bytes to RAM {dst:#x} at {baud} baud")
    p.send("go %x" % CODE_ADDR)
    assert "Starting application" in p.read_until("Starting application", 5)
    time.sleep(0.05)
    set_speed(p.fd, baud)
    termios.tcflush(p.fd, termios.TCIFLUSH)
    ok = False
    t0 = time.time()
    last = 0
    rx = b""
    while time.time() - t0 < 5:  # handshake S -> K
        if time.time() - last > 0.02:
            os.write(p.fd, b"S")
            last = time.time()
        try:
            rx += os.read(p.fd, 1024)
        except BlockingIOError:
            time.sleep(0.002)
        if b"K" in rx:
            ok = True
            break
    if not ok:
        p._stamp("fastload: no 'K' answer at the new speed")
        set_speed(p.fd, 115200)
        return False
    time.sleep(0.05)  # let it drop the extra 'S' bytes
    termios.tcflush(p.fd, termios.TCIFLUSH)
    t1 = time.time()
    payload = b"\xa5" + data
    i = 0
    while i < len(payload):
        try:
            i += os.write(p.fd, payload[i : i + 4096])
        except BlockingIOError:
            time.sleep(0.001)
    termios.tcdrain(p.fd)
    rx = b""
    t2 = time.time()
    while time.time() - t2 < 3 and b"E" not in rx:  # wait for the final 'E'
        try:
            rx += os.read(p.fd, 1024)
        except BlockingIOError:
            time.sleep(0.002)
    got_e = b"E" in rx
    os.write(p.fd, b"D")
    time.sleep(0.05)
    set_speed(p.fd, 115200)
    termios.tcflush(p.fd, termios.TCIFLUSH)
    if not got_e:
        p._stamp(
            "fastload: no 'E' came (bytes were lost); the camera may still be waiting"
        )
        return False
    back = p.cmd("", 3)
    if "U-Boot>" not in back:
        return False
    dt = time.time() - t1
    want = "%08x" % zlib.crc32(data)
    got = ram_crc(p, dst, len(data))
    p._stamp(
        f"fastload: {len(data)} bytes in {dt:.1f} s, RAM crc {got}, expected {want}"
    )
    print(
        f"uploaded {len(data)} bytes in {dt:.1f} s ({len(data)/dt/1024:.0f} KB/s); RAM crc {got}, expected {want}",
        flush=True,
    )
    return got == want


if __name__ == "__main__":
    from parts import load

    off, psize, pay = load(sys.argv[1])
    p = Port()
    assert p.ensure_uboot_wd(), "no u-boot"
    ok = upload(p, pay, 0x81000000)
    print("RAM TEST:", "OK" if ok else "FAILED")
