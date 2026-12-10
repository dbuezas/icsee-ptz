# XM530 cameras (X2C-WR, R80X30-PQ)

Add-ons and tools for the XM530 cameras. `../build.sh` takes the camera's official firmware (`all.bin`, a zip with
one image per partition) and builds a new `/usr` (the `user` partition, where the main program Sofia lives) from it.
The official firmware files are kept local, not in git; [`../../recovery-u-boot/README.md`](../../recovery-u-boot/README.md#stock-firmware)
says where the X2C-WR one comes from.

> [!CAUTION]
> ## An add-on image goes on a camera only after one COMPLETE flash of the matching firmware
>
> An add-on image replaces **only `/usr`**. The kernel, romfs and custom partitions stay whatever the camera already
> has, and `/usr` only works with the build it was made for. Any mix of two builds is a **frankenfirmware**: that is
> exactly what put an X2C-WR in a reboot loop ([`../../recovery-u-boot/README.md`](../../recovery-u-boot/README.md)).
>
> ### LOOKING AT THE VERSION AND THE DATE IS NOT ENOUGH. NEVER.
> **What the camera reports is NOT proof of what is in its flash.** The version string, the build date, the hardware
> name, `SystemInfo`, the firmware line in the app: none of it tells which build the kernel, romfs and custom really
> are. Vendors reuse version strings and dates, so two different builds can report the same ones. No check of reported
> values makes a partial flash safe, and no script can: the only proof is a complete flash I did myself.
>
> ### The two valid ways
> Both end with every partition coming from ONE official `all.bin`:
>
> - **A. Flash the original, then the mod.** First the complete official `all.bin` (every partition). Then the add-on
>   image built from that same file with `../build.sh`.
> - **B. Flash the complete mod in one go.** `COMPLETE=1 ../build.sh ...` keeps every partition of the official
>   `all.bin` in the image and swaps only `user` for my build. Flash that whole image.
>
> After A or B, that camera is known, and later builds from the same official file can go on as they are (only
> `/usr`). Keep a note, outside the camera, of which official file each camera got its complete flash from.
> A complete flash also writes u-boot and the kernel, so **a power cut during it can brick the camera**: do it only
> with a way back (serial access to u-boot, see `../../recovery-u-boot/`), and never cut power.

## Flash safely

- An image with only `/usr` burns only the `user` partition; u-boot, env, kernel, romfs and custom are never erased.
  If such a flash is interrupted, the camera still boots u-boot (worst case a corrupt `/usr`, recoverable over serial).
- **Never cut the camera's power during a flash.** `flash_ota.py` only talks DVRIP; it never controls power.
- The camera uploads the whole image first, then writes: a dropped network during the upload writes nothing. The risky
  window is the few seconds of "Waiting for upgrade...".
- The bare `/usr` image (`../out/*.user`, padded to the partition size for cramfs) can also be written over serial
  from u-boot with [`../../recovery-u-boot/flash_user.py`](../../recovery-u-boot/README.md).

`pack_ota.py` (called by `build.sh`) swaps only `user-x.cramfs.img` in the official `all.bin`, recomputes the XM
`InstallDesc` CRC (XM's own algorithm, reversed from Sofia), and keeps every other member. With `--user-only` (the
default of `build.sh`) the image's upgrade command burns only `user`.

## Making room

The stock `/usr` nearly fills its partition (on the X2C-WR 4,512 of 4,544 KB, compressed), so every add-on needs room
made first. `make_room.sh` (run by `build.sh` on XM530 firmware) has three options for it. Sizes measured on the
X2C-WR, compressed as in the image:

| Option | What it does | Room it makes |
|---|---|---|
| `KEEP_LANG=english` (default) | Keeps the voice prompts of one language only: removes the other translations of each prompt. Prompts with no translation (the alarm siren `xiaojiaojingbao`, `motiondetect`, `index.pcm` = the language list) stay. Also `""` for none, or `all`. | 648 KB (`""`: 240 KB more, but the camera stays silent) |
| `REPLACE_VOICE=female` or `male` | Replaces the English prompts with shorter ones of mine ([`voices/`](voices/README.md)). | about 90 KB more |
| `CLEAN=1` | Removes stock extras that nothing on the camera starts. | 16 KB (X2C-WR), 296 KB (R80X30-PQ) |

**`REPLACE_VOICE` saves a lot of room for nothing lost:** the same 17 messages, said in fewer words by a clearer voice
(about 90 KB less). It is often what makes one more add-on fit. It needs `KEEP_LANG=english` (the
default) and a camera set to English, because Sofia picks the files by the camera's language.

`CLEAN=1` removes the factory test tools (`sbin/WifiTest_iw`, `sbin/iperf-arm`), the R80X30-PQ's `bin/debug` daemon and
its old web page (`/usr/web`, the stock plugin UI), and the USB-camera modules (`lib/modules/modules_uvc`). Each is
removed only if the model has it.

With `CLEAN=1 REPLACE_VOICE=male` and every XM530 add-on (telnet, rtsp, onvif, mqtt-onvif-events, full-sensor-view,
digital-zoom, webapp and full-frame-rate), the X2C-WR image fits, with some room left.

## R80X30-PQ: never set the sub stream to VGA

The R80X30-PQ offers VGA (640x480) for its sub stream, but its video input driver refuses it (`VI: too large size` in
`dmesg`) and Sofia dies within a second; the camera reboots and comes back with the old size (VGA is never saved).
It happens with the stock firmware too (tested with every add-on off). Use CIF or D1 for the sub stream.
