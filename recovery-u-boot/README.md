# U-Boot recovery for the XM530 camera (X2C-WR)

Unbricking a Xiongmai PTZ IP camera, model **XM530V200_X2C-WR**: get into u-boot over the serial port, load a small
program into RAM for fast transfers, and rewrite only the right partitions of the 8 MB SPI flash. **u-boot itself is
never touched.**

> **Golden rule:** while u-boot is intact, everything can be recovered.
> Never write below `0x40000` (u-boot + env). `flash.py` has a lock that refuses to do it.

> [!WARNING]
> **A partial flash must never trust the version string.** Writing only some partitions is safe only
> when the partitions left alone are byte-identical to the firmware the new ones come from. Two builds can report the
> same version; a mix of them ends in a reboot loop (the app crashes, the watchdog resets the camera every few
> seconds). The full rule is in [`../fw-addons/xm530/README.md`](../fw-addons/xm530/README.md).
>
> So `flash.py` and `flash_user.py` check the bytes before a partial write: they read every
> partition they will NOT write and compare its CRC with `stock-firmware/`. If one differs, they refuse.
> Then flash all four partitions from the same firmware (`flash.py --write`), so they all match. The device's own
> data (`mtd` partition) is not touched and survives.
> `--allow-mixed` skips the check; use it only if you know exactly why the parts differ.

## Hardware and access

- **Camera:** Xiongmai XM530V200 X2C-WR.
- **Serial (UART):** a USB serial adapter, **115200 8N1**. `serlib.py` takes the first `/dev/cu.usbserial-*`;
  set `XM_SERIAL_PORT` to pick another.
- **u-boot password:** `#Ux6@9V&4_Rz`. It is the generic one of these XM devices. `serlib.py` types it for you.
  To get in, send Ctrl+C during "Press Ctrl+C to stop autoboot" (it lasts only 1 s).
- **Linux root password:** `xmhdipc` (XM default).
- **Power:** when u-boot does not answer, the scripts ask you to turn the camera off and on. While the flash is
  written they say so: do not cut the power then.

## Partitions

Never write below `0x40000` (u-boot and its env), and never rewrite the `mtd` partition (`0x7B0000`-`0x800000`): it
holds the camera's own data (serial number, MAC, motor calibration, presets, Wi-Fi). The four firmware partitions
(kernel, romfs, user, custom) lie between `0x40000` and `0x7B0000`. The Linux console stays silent on the serial port,
even when Linux boots fine.

The scripts use their own fast transfer over serial, so they run on macOS only.

## Stock firmware

`stock-firmware/` is not in git. It holds the files of the official firmware for this model:
`General_IPC_XM530V200_X2C-WR_WIFIXM713G.713g.Nat.dss_V5.00.R02.20231008_all.bin`
(7296000 bytes, md5 `a45cf3d1c57d0b2066286aa88ec5c160`). A copy is in the OpenIPC `xmupdates` firmware archive
(device id `000807AF`). The `all.bin` is a ZIP file. Unzip it into `stock-firmware/`.
Then check it with `python3 -I parts.py`: it checks the CRCs of every part.

## Usage

```sh
cd recovery-u-boot

# 1. Download the whole flash (read-only, checks the CRC of each 64 KB block):
python3 -I fastdump.py 1500000 0 800000 /path/to/backup_8M.bin

# 2. Dry run (writes nothing, shows the plan):
python3 -I flash.py --dry-run

# 3. Flash the stock kernel+romfs+user+custom, everything checked, u-boot untouched:
python3 -I flash.py --write                 # all four partitions
python3 -I flash.py --write user custom     # only some of them: refused if the others are another build
```

For a partial write, `flash.py` first checks that the other partitions on the flash are the same build
as `stock-firmware/` (see the warning at the top). Each part is checked after upload and after writing; if anything
fails, it stops, and u-boot stays intact. Keep the power on while the scripts say the flash is being written.

Make a backup with `fastdump.py` before the first write. Keep it outside the repo (`this-camera-backup/` is
ignored by git): it holds the camera's accounts, Wi-Fi and serial number.

## Undo

To go back to a full backup, upload it to RAM in pieces with `fastload.upload()` and write it with `sf write`,
the same way `flash.py` does it. Keep the lock: do not write below `0x40000`. Normally you only need to
restore the partitions you changed, between `0x40000` and `0x7B0000`.

## Optional: add-ons (telnet and more)

The stock firmware has no telnet. [`../fw-addons/build.sh`](../fw-addons/README.md) builds a `user` image with the
add-ons I pick; keep the [`telnet`](../fw-addons/shared/telnet/README.md) add-on in every image. `flash_user.py` writes
its `.user` file (`../fw-addons/out/*.user`) over serial. Most of the time I flash the `_all.bin` over the network instead, with
`../fw-addons/flash_ota.py`.

How it works: [DEVELOPMENT.md](../fw-addons/DEVELOPMENT.md#recovery-u-boot).
