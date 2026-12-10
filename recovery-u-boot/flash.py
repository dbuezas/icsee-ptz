# Writes the stock parts (kernel, romfs, user, custom) to the flash. NEVER touches u-boot/env or mtd.
# Usage: flash.py --dry-run [PART...]   (shows the plan, writes nothing)
#        flash.py --write [PART...]     (writes only the named parts; all four if none are named)
#        add --allow-mixed to write some parts even if the others on the flash are not this stock build
# Before a partial write: the parts NOT being written must be byte-identical to stock-firmware/.
# For each part: upload to RAM and check CRC -> (flash lock) sf erase + sf write -> read back and check CRC.
import sys, os, re, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from parts import load, PARTS, SAFE_LO, SAFE_HI
from fastload import upload, ram_crc

STAGE = 0x81000000  # where the part is uploaded
READBACK = 0x80100000  # where the flash is read back for the check (up to 0x80570000)


def guard(off, size):
    """Lock: nothing outside [0x40000, 0x7B0000). Neither u-boot/env nor mtd."""
    if not (
        SAFE_LO <= off
        and off + size <= SAFE_HI
        and off % 0x10000 == 0
        and size % 0x10000 == 0
    ):
        raise SystemExit(f"LOCK: refusing to touch the flash at {off:#x}+{size:#x}")


def plan(name):
    off, psize, pay = load(name)
    guard(off, psize)
    return (
        off,
        psize,
        pay,
        [
            "sf probe 0",
            "sf erase %x %x" % (off, psize),
            "sf write %x %x %x" % (STAGE, off, len(pay)),
        ],
    )


def check_rest_matches_stock(p, writing):
    """A partial flash is only safe if the parts left alone are from the SAME build.
    The same version string is no proof: a downloaded firmware with the camera's version
    once differed from what was on the camera, and a partial flash made a mix of two builds.
    So compare bytes: CRC of each untouched part on the flash vs. stock-firmware/.
    Returns the list of parts that differ (empty = safe)."""
    bad = []
    p.cmd("sf probe 0", 10)
    for n in PARTS:
        if n in writing:
            continue
        off, psize, pay = load(n)
        want = "%08x" % zlib.crc32(pay)
        r = p.cmd("sf read %x %x %x" % (READBACK, off, len(pay)), 60)
        assert "Read: OK" in r, r
        got = ram_crc(p, READBACK, len(pay))
        same = got == want
        print(
            f"   {n} on flash: crc {got}, stock {want} -> {'same build' if same else 'DIFFERENT'}",
            flush=True,
        )
        if not same:
            bad.append(n)
    return bad


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("--dry-run", "--write"):
        raise SystemExit(
            "usage: flash.py --dry-run|--write [" + "|".join(PARTS) + " ...]"
        )
    mode = sys.argv[1]
    allow_mixed = "--allow-mixed" in sys.argv
    names = [a for a in sys.argv[2:] if a != "--allow-mixed"] or list(PARTS)
    for n in names:
        off, psize, pay, cmds = plan(n)
        print(
            f"== {n}: flash {off:#x}..{off+psize:#x}, {len(pay)} bytes, crc {zlib.crc32(pay):08x}"
        )
        for c in cmds:
            print("   ", c)
    if mode != "--write":
        print("(dry run: nothing was written)")
        return
    from serlib import Port, flash_lock

    p = Port()
    assert p.ensure_uboot_wd(), "no u-boot"
    if set(names) != set(PARTS):
        print("== partial flash: checking that the other parts are this same build")
        bad = check_rest_matches_stock(p, names)
        if bad and not allow_mixed:
            raise SystemExit(
                f"REFUSED: {', '.join(bad)} on the flash differ from stock-firmware/. "
                "Writing only some parts would mix two builds. "
                "Flash all four parts (flash.py --write), or add --allow-mixed if you are sure."
            )
    for n in names:
        off, psize, pay, cmds = plan(n)
        want = "%08x" % zlib.crc32(pay)
        for attempt in range(3):
            if upload(p, pay, STAGE):
                break
            assert p.ensure_uboot_wd(), "no u-boot"
        else:
            raise SystemExit(
                f"{n}: could not upload it to RAM correctly; NOTHING was written"
            )
        assert ram_crc(p, STAGE, len(pay)) == want
        with flash_lock():
            p._stamp(f"FLASH: writing {n} at {off:#x}")
            r = p.cmd(
                cmds[0], 10
            )  # on this u-boot, sf probe prints nothing when it works
            assert "U-Boot>" in r and not re.search(
                r"(?i)fail|error|unknown|no spi", r
            ), r
            r = p.cmd(cmds[1], 300)
            assert "Erased: OK" in r, r
            r = p.cmd(cmds[2], 300)
            assert "Written: OK" in r, r
            r = p.cmd("sf read %x %x %x" % (READBACK, off, len(pay)), 60)
            assert "Read: OK" in r, r
            got = ram_crc(p, READBACK, len(pay))
        print(
            f"   {n}: read back from flash: crc {got}, expected {want} -> {'OK' if got == want else 'BAD'}",
            flush=True,
        )
        if got != want:
            raise SystemExit(
                f"{n}: check failed; stopping here (u-boot is intact, it is safe to try again)"
            )
    print("ALL WRITTEN AND CHECKED")


if __name__ == "__main__":
    main()
