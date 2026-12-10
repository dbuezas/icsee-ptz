# Fast binary dump of the flash (through a copy in RAM) with the small dump.bin program.
# Read-only. Usage: fastdump.py BAUD START LEN OUTFILE
#   BAUD: 921600 or 1500000 (UART clock = 24 MHz)
#   START/LEN: offset/length in the flash (hex), multiples of 0x10000 so each block can be checked.
import sys, os, time, struct, fcntl, termios, zlib, re

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from serlib import Port

CODE_ADDR = 0x80F00000
RAM_FLASH = 0x81000000
UARTCLK = 24_000_000
IOSSIOSPEED = 0x80085402

baud = int(sys.argv[1])
start = int(sys.argv[2], 16)
length = int(sys.argv[3], 16)
outf = sys.argv[4]
div = UARTCLK / (16 * baud)
ibrd = int(div)
fbrd = int(round((div - ibrd) * 64))
if fbrd == 64:
    ibrd, fbrd = ibrd + 1, 0
real = UARTCLK / (16 * (ibrd + fbrd / 64))
print(
    f"baud {baud}: IBRD={ibrd} FBRD={fbrd} real={real:.0f} ({(real/baud-1)*100:+.2f}%)",
    flush=True,
)


def set_speed(fd, b):
    fcntl.ioctl(fd, IOSSIOSPEED, struct.pack("L", b))


code = open(os.path.join(HERE, "dump.bin"), "rb").read()
p = Port()
assert p.ensure_uboot_wd(), "no u-boot"

# 1. Fresh copy of the flash in RAM, and the CRC of each block measured NOW by u-boot
#    (Linux writes to mtd at every boot: an old CRC may no longer match).
p.cmd("sf probe 0")
p.cmd("sf read %x 0 800000" % RAM_FLASH, 30)
FLASH_CRC = {}
for o in range(start, start + length, 0x10000):
    r = p.cmd("crc32 %x 10000" % (RAM_FLASH + o))
    FLASH_CRC[hex(o)] = re.search(r"==>\s*([0-9a-f]{8})", r).group(1)
# 2. Load the program (unless it is already there) and check it.
want = "%08x" % zlib.crc32(code[:0x100])
if want not in p.cmd("crc32 %x 100" % CODE_ADDR):
    for i in range(0, len(code), 4):
        w = struct.unpack("<I", code[i : i + 4].ljust(4, b"\0"))[0]
        p.cmd("mw.l %x %08x" % (CODE_ADDR + i, w))
    assert want in p.cmd(
        "crc32 %x 100" % CODE_ADDR
    ), "the code did not land correctly in RAM"
# 3. Parameters.
par = CODE_ADDR + 0x104
for off, v in [(4, RAM_FLASH + start), (8, length), (12, ibrd), (16, fbrd)]:
    p.cmd("mw.l %x %x" % (par + off, v))

# 4. go: wait for the u-boot message, then change the Mac's speed.
p._stamp(f"fastdump: go, {length:#x} bytes from flash {start:#x} at {baud} baud")
p.send("go %x" % CODE_ADDR)
r = p.read_until("Starting application", 5)
assert "Starting application" in r, r
time.sleep(0.05)  # the program waits for BUSY=0 and changes the divisor
set_speed(p.fd, baud)
termios.tcflush(p.fd, termios.TCIFLUSH)

buf = bytearray()
t0 = time.time()
last_g = 0
got_magic = False
deadline = t0 + 5 + length * 12 / baud
while time.time() < deadline:
    if not got_magic and time.time() - last_g > 0.05:
        os.write(p.fd, b"G")
        last_g = time.time()
    try:
        d = os.read(p.fd, 65536)
    except BlockingIOError:
        d = b""
    if d:
        buf += d
        if not got_magic:
            i = buf.find(b"XMDP")
            if i >= 0:
                got_magic = True
                t1 = time.time()
                buf = buf[i + 4 :]
        if got_magic and len(buf) >= length:
            break
    else:
        time.sleep(0.001)
t2 = time.time()
os.write(p.fd, b"D")
time.sleep(0.05)
set_speed(p.fd, 115200)
termios.tcflush(p.fd, termios.TCIFLUSH)
back = p.cmd("", 3)
p._stamp(
    f"fastdump: done, got {len(buf)} of {length:#x} bytes; u-boot {'OK' if 'U-Boot>' in back else 'NOT answering'}"
)

if not got_magic:
    print("FAILED: the XMDP header never came", flush=True)
    sys.exit(1)
data = bytes(buf[:length])
print(
    f"got {len(buf)}/{length} bytes in {t2 - t1:.1f} s = {len(buf)/max(t2-t1,1e-6)/1024:.0f} KB/s; u-boot back: {'U-Boot>' in back}",
    flush=True,
)
bad = []
for o in range(0, length, 0x10000):
    blk = data[o : o + 0x10000]
    if "%08x" % zlib.crc32(blk) != FLASH_CRC.get(hex(start + o)):
        bad.append(hex(start + o))
print("blocks with a bad CRC:", bad if bad else "none", flush=True)
if not bad and len(data) == length:
    open(outf, "wb").write(data)
    print("saved", outf)
else:
    sys.exit(2)
