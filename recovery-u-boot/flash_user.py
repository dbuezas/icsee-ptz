# Writes a user partition (../fw-addons/out/*.user, built by ../fw-addons/build.sh) to 0x300000.
# Never touches u-boot/env or mtd.
# Usage: flash_user.py IMAGE [--allow-mixed]
# Refuses if kernel/romfs/custom on the flash are not the stock build the image was made from
# (see check_rest_matches_stock in flash.py). Add --allow-mixed to skip that.
# Uploads to RAM + checks CRC -> (flash lock) sf erase + write -> reads back and checks CRC -> boots.
import sys, os, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from serlib import Port, flash_lock
from fastload import upload, ram_crc
from parts import SAFE_LO, SAFE_HI
from flash import check_rest_matches_stock

OFF = 0x300000
PSIZE = 0x470000
STAGE = 0x81000000
READBACK = 0x80100000
assert SAFE_LO <= OFF and OFF + PSIZE <= SAFE_HI, "outside the safe zone"

args = [a for a in sys.argv[1:] if a != "--allow-mixed"]
allow_mixed = "--allow-mixed" in sys.argv
if not args:
    sys.exit(
        "usage: flash_user.py IMAGE [--allow-mixed]   (IMAGE: ../fw-addons/out/<...>.user, an XM530 cramfs)"
    )
path = args[0]
img = open(path, "rb").read()
assert len(img) == PSIZE, len(img)
assert img[:4] == b"\x45\x3d\xcd\x28", "not a little-endian cramfs"
want = "%08x" % zlib.crc32(img)
print(f"image {len(img)} bytes, crc {want} -> user {OFF:#x}")

p = Port()
assert p.ensure_uboot_wd(), "no u-boot"
# The image is the stock /usr plus add-ons: the other parts must be that same stock build.
bad = check_rest_matches_stock(p, ["user"])
if bad and not allow_mixed:
    raise SystemExit(
        f"REFUSED: {', '.join(bad)} on the flash differ from stock-firmware/. "
        "Flash the stock firmware first (flash.py --write), or add --allow-mixed if you are sure."
    )
for attempt in range(3):
    if upload(p, img, STAGE):
        break
    assert p.ensure_uboot_wd()
else:
    raise SystemExit("could not upload the image to RAM; NOTHING was written")
assert ram_crc(p, STAGE, len(img)) == want

with flash_lock():
    p._stamp("FLASH user at 0x300000")
    p.cmd("sf probe 0")
    r = p.cmd("sf erase %x %x" % (OFF, PSIZE), 300)
    assert "Erased: OK" in r, r
    r = p.cmd("sf write %x %x %x" % (STAGE, OFF, len(img)), 300)
    assert "Written: OK" in r, r
    r = p.cmd("sf read %x %x %x" % (READBACK, OFF, len(img)), 60)
    assert "Read: OK" in r, r
    got = ram_crc(p, READBACK, len(img))
print(
    f"read back from flash: crc {got}, expected {want} -> {'OK' if got == want else 'BAD'}"
)
if got != want:
    raise SystemExit("check failed; u-boot is intact, it is safe to try again")
print("WRITTEN AND CHECKED. Booting...")
p._stamp("boot with the new user partition")
p.send("boot")
print(p.read_for(8))
