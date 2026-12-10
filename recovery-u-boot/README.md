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

- **Camera:** Xiongmai XM530V200 X2C-WR, 8 MB SPI flash (`xm_sfc` controller), Linux kernel 3.10.103+.
- **Serial (UART):** FTDI adapter on the Mac at `/dev/cu.usbserial-A50285BI`, **115200 8N1**.
  Set `XM_SERIAL_PORT` if yours is different.
- **u-boot password:** `#Ux6@9V&4_Rz`. It is the generic one of these XM devices. `serlib.py` types it for you.
  To get in, send Ctrl+C during "Press Ctrl+C to stop autoboot" (it lasts only 1 s).
- **Linux root password:** `xmhdipc` (XM default).
- **Power watchdog:** the camera is plugged into a smart plug in Home Assistant
  (its entity in `XM_HA_SWITCH`, e.g. `switch.camera_plug`; token in `~/.config/ha/token`).
  `serlib.py` uses it to power-cycle the camera when u-boot hangs.
  It never cuts the power during a flash write (see `flash_lock` in `serlib.py`).

## Flash map (8 MB)

```
offset     size     mtd   content
0x000000   256K     0     u-boot            <- NEVER TOUCH
0x030000   (inside) -     u-boot env        <- NEVER TOUCH
0x040000   1536K    1     kernel (uImage)
0x1C0000   1280K    2     romfs  (cramfs, rootfs, root=/dev/mtdblock2)
0x300000   4544K    3     user   (cramfs, /usr: Sofia, libraries)
0x770000   256K     4     custom (cramfs, /mnt/custom: ProductDefinition, CustomConfig)
0x7B0000   320K     5     mtd    (WRITABLE jffs2, /mnt/mtd)  <- the device's own data: serial number,
                                   MAC, motor calibration, presets, Wi-Fi. Do not rewrite it.
```
- `bootargs`: `mem=22M console=ttyAMA0,115200 root=/dev/mtdblock2 rootfstype=cramfs mtdparts=xm_sfc:256K(boot),1536K(kernel),1280K(romfs),4544K(user),256K(custom),320K(mtd)`
- `bootcmd`: `sf probe 0;sf read 80007fc0 40000 180000;bootm 80007fc0`
- The Linux console stays **silent** on the serial port, even when Linux boots fine. This is normal for this firmware.

## Fast transfers (the trick)

u-boot has no command to SEND data over serial, and `md.b` (hex dump to the screen) is very slow.
The fix is a small ARM program that is loaded into RAM and started with `go`:

- `dump.S` / `dump.bin`: sends RAM over the UART in **binary** at 1.5 Mbaud. Downloads the whole 8 MB flash in about 56 s.
- `recv.S` / `recv.bin`: receives binary data at 1.5 Mbaud. About 8x faster than `loady`.
- UART: PL011 at `0x10030000`, 24 MHz clock. Safe RAM for code and data: `0x80008000`–`0x81A00000`
  (u-boot's stack is at `0x81B85F30`). `dump.bin` runs at `0x80F00000`, `recv.bin` at `0x80F01000`.
- The Mac changes its port speed with the `IOSSIOSPEED` ioctl at the same moment as the program.
  So these scripts are macOS-only.

To rebuild the programs (only needed if you change the `.S` files), with `brew install arm-linux-gnueabihf-binutils`:

```sh
for n in dump recv; do
  arm-linux-gnueabihf-as -o $n.o $n.S
  arm-linux-gnueabihf-ld -Ttext=0 -o $n.elf $n.o
  arm-linux-gnueabihf-objcopy -O binary $n.elf $n.bin
done
```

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
as `stock-firmware/` (see the warning at the top). Then, for each part, it does this: upload to RAM and check the CRC → (with `flash_lock`, so the plug
never cuts the power) `sf erase` + `sf write` → read the flash back and check the CRC.
If anything fails, it stops. u-boot stays intact.

Make a backup with `fastdump.py` before the first write. Keep it outside the repo (`this-camera-backup/` is
ignored by git): it holds the camera's accounts, Wi-Fi and serial number.

## Undo

To go back to a full backup, upload it to RAM in pieces with `fastload.upload()` and write it with `sf write`,
the same way `flash.py` does it. Keep the lock: do not write below `0x40000`. Normally you only need to
restore the partitions you changed, between `0x40000` and `0x7B0000`.

## Files

- `serlib.py`: serial port, log to `log.log` (watch it with `tail -f log.log`), and `ensure_uboot_wd()`
  (gets into u-boot, power-cycles with the plug if it hangs).
- `fastdump.py` / `fastload.py`: fast transfers (download / upload) with `dump.bin` / `recv.bin`.
- `parts.py`: which part goes to which offset, and checks of the stock firmware's internal CRCs.
- `flash.py`: the safe flasher, with the address lock (`SAFE_LO=0x40000`, `SAFE_HI=0x7B0000`).
- `flash_user.py`: writes a `user` image: `../fw-addons/out/*.user`, built by [`../fw-addons/build.sh`](../fw-addons/README.md).
- `bin/`: `mkcramfs` and `cramfsck` built for macOS (arm64), to rebuild cramfs partitions.

## Optional: add-ons (telnet and more)

The stock firmware has no telnet. [`../fw-addons/build.sh`](../fw-addons/README.md) builds a `user` image with the
add-ons I pick; keep the [`telnet`](../fw-addons/shared/telnet/README.md) add-on in every image. `flash_user.py` writes
its `.user` file over serial. Most of the time I flash the `_all.bin` over the network instead, with
`../fw-addons/flash_ota.py`.
