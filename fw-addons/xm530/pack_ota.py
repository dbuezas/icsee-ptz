#!/usr/bin/env python3
# Repack the official all.bin into an OTA image that adds an add-on over WiFi/app.
# Every stock member is kept; only `user` is swapped for the add-on build.
# The InstallDesc "CRC" is recomputed (XM's own algorithm, reversed from Sofia).
#
# WARNING: LOOKING AT THE VERSION AND THE DATE THE CAMERA REPORTS IS NOT ENOUGH, NEVER: they prove nothing about what
# is in its flash. A --user-only image (below) is safe only on a camera that already had ONE COMPLETE flash from this same
# official all.bin (the original first, or this tool WITHOUT --user-only, flashed whole). Never a partial flash on a camera
# I did not flash completely myself: that makes a frankenfirmware. See README.md here.
#
# Called by ../build.sh. Usage: pack_ota.py [--user-only] OFFICIAL_all.bin USER_IMAGE [OUT_all.bin]
#   (default OUT: user_full_all.bin, or user_only_all.bin with --user-only)
#
#   --user-only  reduce the burn list to ONLY the user partition: u-boot / env / kernel / romfs / custom are
#                never erased, so an interrupted flash still boots (worst case is a corrupt /usr, recoverable over
#                serial). ONLY for a camera that already had one complete flash from this same official all.bin
#                (never judge that by the version or date the camera reports: that proves nothing).
#                Without it, a COMPLETE image is written (all partitions from the one official build, with my user
#                partition): this is the way to put the mod on a camera in one go, but the write window includes
#                u-boot/kernel -> a power cut can brick it, so have a way back (serial) first.
#
# NOTE: InstallDesc also carries an "Mx8Q" RSA signature that I can NOT forge (no private key).
# This build's updater does not verify it (proven by live flashes). If a different build did,
# the OTA would be rejected (a clean failure, NOT a brick). **Never cut power during a flash.**
import sys, zipfile, json, struct, zlib, time


def installdesc_crc(desc, blob_of):
    # Reverse-engineered from Sofia (fcn 0x429b4 + 0x424f0). Reproduces XM's InstallDesc "CRC"
    # byte-for-byte, offline, from the firmware files alone (no per-camera data).
    a4 = sum(desc["Vendor"].encode())  # e.g. "General"
    a48 = sum(desc["Hardware"].encode())  # e.g. "XM530V200_X2C-WR_8M"

    def fileval(data, fname):
        size = len(data)
        fnsum = sum(fname.encode())
        acc = sum(data[:28])  # bytesum of the 28-byte uImage header core
        m1 = (((fnsum * fnsum) + a4 + a48) & 7) + 2
        pos = m1 * (size // 10)  # start position
        m2 = ((fnsum + a4 + a48) & 7) + 2
        inc = m2 * (size // 50)  # step
        if inc <= 9:
            inc = a48 % size
        for _ in range(36):  # sample 36 bytes along the file
            acc += data[pos]
            pos = (pos + inc) % size
        return acc

    SUM, PROD = 0, 1
    for c in desc["UpgradeCommand"]:
        fv = fileval(blob_of(c["FileName"]), c["FileName"])
        SUM += fv
        PROD = (PROD * ((fv % 98) + 2)) % 10_000_000
    return "%04d%08d" % (SUM % 10000, PROD % 100_000_000)


def main():
    args = [a for a in sys.argv[1:] if a != "--user-only"]
    user_only = "--user-only" in sys.argv
    official, cramfs_path = args[0], args[1]
    out = (
        args[2]
        if len(args) > 2
        else ("user_only_all.bin" if user_only else "user_full_all.bin")
    )

    z = zipfile.ZipFile(official)
    names = z.namelist()
    assert "user-x.cramfs.img" in names, names
    tmpl = z.read("user-x.cramfs.img")[:64]  # legacy header of the stock user img

    # payload = the real filesystem (without any padding to the partition size)
    img = open(cramfs_path, "rb").read()
    if img[:4] == b"\x45\x3d\xcd\x28":  # cramfs (little-endian)
        real = struct.unpack("<I", img[4:8])[0]  # size from the cramfs superblock
    elif img[:4] == b"hsqs":  # squashfs v4
        real = struct.unpack("<Q", img[0x28:0x30])[0]  # bytes_used from the superblock
    else:
        raise SystemExit("image is neither cramfs nor squashfs")
    payload = img[:real]

    # Rebuild the 64-byte u-boot legacy header for user, with new size/dcrc/hcrc.
    # Keeps load=0x300000, ep=0x770000, os/arch/type/comp/name from the original.
    h = bytearray(tmpl)
    struct.pack_into(">I", h, 8, int(time.time()))  # time
    struct.pack_into(">I", h, 12, len(payload))  # size
    struct.pack_into(">I", h, 24, zlib.crc32(payload) & 0xFFFFFFFF)  # dcrc
    struct.pack_into(">I", h, 4, 0)  # hcrc=0 before computing
    struct.pack_into(">I", h, 4, zlib.crc32(h) & 0xFFFFFFFF)  # hcrc
    new_user = bytes(h) + payload

    # Final member bytes: every stock member, with user swapped.
    blobs = {n: (new_user if n == "user-x.cramfs.img" else z.read(n)) for n in names}

    # Recompute the InstallDesc CRC over the new file set and store it.
    desc = json.loads(blobs["InstallDesc"])
    old_crc = desc.get("CRC")
    if user_only:
        # Burn ONLY user: the updater never erases boot/env/kernel/romfs/custom.
        desc["UpgradeCommand"] = [{"Command": "Burn", "FileName": "user-x.cramfs.img"}]
    desc["CRC"] = installdesc_crc(desc, lambda fn: blobs[fn])
    blobs["InstallDesc"] = json.dumps(desc, indent="\t").encode()
    print(f"InstallDesc CRC: {old_crc} -> {desc['CRC']}")

    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as o:
        for n in names:
            o.writestr(n, blobs[n])
    scope = (
        "burns ONLY user (boot/env/kernel untouched)"
        if user_only
        else "full image, only user swapped"
    )
    print(f"OK: {out}  ({scope}; user {len(payload)} B)")
    print(
        "Upload via the app (Upgrade from file) or DVRIP (flash_ota.py). "
        "Never cut power during the flash."
    )


if __name__ == "__main__":
    main()
