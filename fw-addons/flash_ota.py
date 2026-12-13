#!/usr/bin/env python3
# Flash an OTA all.bin to a camera over DVRIP -- the camera's own upgrade path, no serial.
#
# SAFETY:
# - Do NOT flash a partial (--user-only) image on a camera I did not flash COMPLETELY myself from the same official
#   all.bin (the original first, or the whole mod image, COMPLETE=1 ./build.sh). LOOKING AT THE VERSION AND THE DATE
#   THE CAMERA REPORTS IS NOT ENOUGH, NEVER: it proves nothing about what is in the flash. See xm530/README.md (top).
# - This talks ONLY DVRIP. It NEVER controls the camera's power. Never cut power during a
#   flash (a power cut mid-write is the one real way to brick it).
# - A user-only image (what build.sh makes by default) is the safer one to write, but only on a camera that already had a
#   complete flash: a power cut during it leaves u-boot/kernel/rootfs intact (recoverable over serial). A complete image
#   (the first flash of a camera) can hard-brick on a power cut, so have a way back (serial) first.
# - The camera receives the whole image first, then writes; a dropped network during the
#   upload writes nothing. The risky window is the few seconds of "Waiting for upgrade...".
#
# Success (exit 0) means the camera acknowledged every block and the last packet; it then writes the image and reboots by
# itself. Anything else exits 1.
#
# Usage: flash_ota.py ALL.bin HOST [--user U] [--pass P] [--port 34567] [--no-addons-account]
#   Defaults: user admin, empty password.
# Before the upload it makes (or repairs) the "addons" account the add-ons log in with (addons_account.py); a failure
# there is printed and does not stop the flash. --no-addons-account skips it.
import sys, os, asyncio

HERE = os.path.dirname(os.path.abspath(__file__))
# append (not insert): the integration dir has a select.py that would shadow stdlib select
sys.path.append(os.path.join(HERE, "..", "custom_components", "icsee_ptz"))
from asyncio_dvrip import DVRIPCam  # noqa: E402
import addons_account  # noqa: E402


def getopt(flag, default):
    if flag in sys.argv:
        return sys.argv[sys.argv.index(flag) + 1]
    return default


async def main():
    pos = [
        a
        for i, a in enumerate(sys.argv[1:], 1)
        if not a.startswith("--")
        and sys.argv[i - 1] not in ("--user", "--pass", "--port")
    ]
    if len(pos) < 2:
        print("usage: flash_ota.py ALL.bin HOST [--user U] [--pass P] [--port N]")
        sys.exit(2)
    img = pos[0]
    host = pos[1]
    user = getopt("--user", "admin")
    password = getopt("--pass", "")
    port = int(getopt("--port", "34567"))
    assert os.path.exists(img), img

    c = DVRIPCam(host, user=user, password=password, port=port)
    await c.connect(timeout=60)
    c.timeout = 60
    if not await c.login(asyncio.get_event_loop(), keepalive=False):
        print("LOGIN FAILED")
        sys.exit(1)
    if "--no-addons-account" not in sys.argv:
        try:
            print(await addons_account.ensure(c, host, port))
        except Exception as e:  # the flash does not depend on it
            print("add-ons account: FAILED:", e)
    print(f"flashing {os.path.basename(img)} to {host} -- do NOT cut power")
    res = await c.upgrade(img, 0x8000, lambda s: print(s, flush=True))
    try:
        c.close()
    except Exception:
        pass
    if not res or res.get("Ret") != 515:
        print("FLASH FAILED:", res)
        sys.exit(1)
    print(
        "DONE: the camera acknowledged the last packet and is writing the image, then reboots by itself. "
        "Do NOT cut power for about a minute."
    )


if __name__ == "__main__":
    asyncio.run(main())
