#!/usr/bin/env python3
# Make (or repair) the "addons" account that the camera's own add-ons log in with (eventd, rtspd, ptz_move).
#
# Why: once the admin password is changed, the camera keeps the new one only encrypted ("PasswordV2" in
# /mnt/mtd/Config/Account1), and the add-ons cannot log in as admin any more. So they get their own user, in the admin
# group, with a random login hash. The hash is written into the user's own "Memo" ("add-ons key XXXXXXXX"), where
# the add-ons read it (shared/common/sofia.h, sofia_logins). Only root on the camera reads that file, and over DVRIP
# only an admin sees the users. The account stays when the admin password changes, and when a firmware is flashed.
#
# flash_ota.py runs this before every flash. By hand, for a camera that is already flashed:
#   addons_account.py HOST [--user U] [--pass P] [--port 34567]      (defaults: admin, empty password)
import sys, os, asyncio, secrets

HERE = os.path.dirname(os.path.abspath(__file__))
# append (not insert): the integration dir has a select.py that would shadow stdlib select
sys.path.append(os.path.join(HERE, "..", "custom_components", "icsee_ptz"))
from asyncio_dvrip import DVRIPCam  # noqa: E402

NAME = "addons"
MEMO = "add-ons key "  # + the 8-letter login hash; the same text as SOFIA_ADDONS_MEMO in sofia.h
CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
ADD_USER, MODIFY_USER, DEL_USER = 1482, 1484, 1486


async def key_works(host, port, key):
    """True if the add-ons account logs in with this hash."""
    c = DVRIPCam(host, user=NAME, password="", port=port)
    c.hash_pass = key  # log in with the hash itself
    try:
        await c.connect(timeout=8)
        return bool(await c.login(asyncio.get_event_loop(), keepalive=False))
    except Exception:
        return False
    finally:
        c.close()


async def ensure(c, host, port=34567):
    """With c logged in as an admin: make sure the add-ons account exists and logs in. Returns a short status."""
    users = {u["Name"]: u for u in await c.getUsers()}
    old = users.get(NAME)
    if old:
        memo = old.get("Memo", "")
        key = memo[len(MEMO) :] if memo.startswith(MEMO) else ""
        if len(key) == 8 and not old.get("Sharable"):
            # made by an earlier version: one session only. Share it (Password "" keeps the password).
            r = await c.send(
                MODIFY_USER,
                {
                    "SessionID": "0x%08X" % c.session,
                    "UserName": NAME,
                    "User": {
                        **{
                            k: old[k]
                            for k in (
                                "AuthorityList",
                                "Group",
                                "Memo",
                                "Name",
                                "Reserved",
                            )
                        },
                        "Password": "",
                        "Sharable": True,
                    },
                },
            )
            if not r or r.get("Ret") not in c.OK_CODES:
                raise RuntimeError(f"add-ons account: could not make it sharable: {r}")
            if await key_works(host, port, key):
                return "add-ons account: made sharable"
        if len(key) == 8 and await key_works(host, port, key):
            return "add-ons account: ok"
        r = await c.send(DEL_USER, {"Name": NAME, "SessionID": "0x%08X" % c.session})
        if not r or r.get("Ret") not in c.OK_CODES:
            raise RuntimeError(f"add-ons account: could not remove the broken one: {r}")
    group = [g for g in await c.getGroups() if g["Name"] == "admin"]
    if not group:
        raise RuntimeError("add-ons account: the camera has no admin group")
    key = "".join(secrets.choice(CHARS) for _ in range(8))
    user = {
        "AuthorityList": group[0]["AuthorityList"],
        "Group": "admin",
        "Memo": MEMO + key,
        "Name": NAME,
        "Password": key,
        "Reserved": False,
        "Sharable": True,  # several add-ons are logged in at once; with False the second one gets Ret 208
    }
    r = await c.send(
        ADD_USER,
        {"EncryptType": "MD5", "SessionID": "0x%08X" % c.session, "User": user},
    )
    if not r or r.get("Ret") not in c.OK_CODES:
        raise RuntimeError(f"add-ons account: AddUser refused: {r}")
    if not await key_works(host, port, key):
        raise RuntimeError("add-ons account: made, but it does not log in")
    return "add-ons account: " + ("repaired" if old else "made")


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
    if len(pos) != 1:
        sys.exit("usage: addons_account.py HOST [--user U] [--pass P] [--port 34567]")
    host, port = pos[0], int(getopt("--port", "34567"))
    c = DVRIPCam(
        host, user=getopt("--user", "admin"), password=getopt("--pass", ""), port=port
    )
    await c.connect(timeout=8)
    if not await c.login(asyncio.get_event_loop(), keepalive=False):
        sys.exit("login failed")
    try:
        print(await ensure(c, host, port))
    finally:
        c.close()


if __name__ == "__main__":
    asyncio.run(main())
