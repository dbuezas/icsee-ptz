# Goke G4-WR camera

For `IPC_GK7202V300_G4-WR_S38` (DVRIP `SystemInfo`), firmware `V5.00.R02.000759LJ`, BuildTime 2022-05-09. Not every
Xiongmai WiFi camera is an XM530: this one has a **Goke GK7202V300** (ARM EABI5 32-bit), another kernel, other
drivers, and its main program is `App`, not Sofia. The XM530 add-ons and tools in [`../xm530/`](../xm530/README.md) do
not apply to it; the ones in [`../shared/`](../shared) do.

## Add-ons and tools here

| | What |
|---|---|
| [`full-frame-rate`](../shared/full-frame-rate/README.md) | add-on (shared with the XM530 cameras): 25 fps instead of 12, and a real 1080P main stream size; also as an SD-card variant, no flashing |
| [`light-pins`](light-pins/README.md) | add-on: the web app's light pins panel (infrared LED pin, IR-cut filter by hand) |
| [`telnet-sd/`](telnet-sd/README.md) | the telnet add-on started from an SD card, with no flashing: the way in on a stock camera |
| `xmpack.py` | builds the `all.bin` for this camera (`../build.sh` uses it) |
| `build_web.sh` | the web partition without the old plugin UI, and a page that sends the browser to the web app |
| `guard.sh` | maintenance mode and a dead-man switch for a flash with the vendor upgrader from an SD card (below) |

## Build and flash

There is no official `all.bin` for this camera, so `../build.sh` starts from a dump of its `/usr` partition (`mtd2`,
4224 KB squashfs). The SD-card telnet ([`telnet-sd/`](telnet-sd/README.md)) dumps every partition to the card at its
first boot: the one to use is `dump/mtd2_usr.bin` on the SD.

```sh
TELNET_PASS=... ../build.sh mtd2_usr.bin telnet full-frame-rate webapp
../flash_ota.py "../out/mtd2_usr+telnet+full-frame-rate+webapp_all.bin" CAMERA_IP --pass CAMERA_PASSWORD
```

The image holds only `/usr`. The camera's own DVRIP upgrade takes it, writes it and reboots, as on the XM530
cameras. With these three add-ons it fits, with some room left.

The web app takes port 80; move `App`'s own web server to port 81 once ([`../shared/webapp/README.md`](../shared/webapp/README.md#the-add-on)).
The web partition can also lose the old plugin UI (optional), with a small page instead that sends the browser to the
web app on port 80. `App`'s web server sends only about 16 KB of a file, so it could not serve the 64 KB web app page
itself:

```sh
./build_web.sh STOCK_WEB_DIR web.sqfs     # STOCK_WEB_DIR = unsquashfs of the stock web partition (mtd3)
./xmpack.py web_all.bin web-x.squashfs.img:web.sqfs:0x740000:0x780000
../flash_ota.py web_all.bin CAMERA_IP --pass CAMERA_PASSWORD
```

It keeps `hostapd` (`/usr/bin/hostapd` links to `/mnt/web/hostapd`), `Fonts/` and `xm_version/`, and drops the old
plugin UI (about 1 MB of pictures and scripts).

## What is different on this camera

- **The flash is locked.** The kernel lets anything write only the `mtd` (config) partition. Erasing `/usr` from a
  root shell fails with `XmSpiNor_verifyAndUnlock: <Invalid Password> <nor erase>`. The vendor upgrader
  `/bin/upgrader` (in romfs) unlocks it by itself; the DVRIP upgrade uses it too.
- **The image format** is the XM all.bin: a zip with `InstallDesc` and one image per partition, each a 64-byte uImage
  header (load = flash start, entry = flash end) plus data. The upgrader refuses an `InstallDesc` without
  `SupportFlashType` holding this flash ID (`0x00204017`) and reboots without writing.
- **The stock SD upgrade does not work**: `XmServices_Mgr` copies `/usr/bin/upgrader`, which does not exist here
  (it is `/bin/upgrader`).
- **The watchdog** (HiSilicon WDT at 0x12030000, about 60 s, it resets on the second timeout) is fed by `App`. If `App`
  does not run, the camera resets after about 2 minutes. `devmem` can feed it: unlock `0x12030C00 = 0x1ACCE551`,
  reload `0x1203000C = 1`, lock `0x12030C00 = 0`.
- WiFi (`XmWlanDaemon`) and all kernel modules, the watchdog driver too, are in `/usr`. A broken `/usr` means no
  network, so a way back must work with no network: that is `guard.sh` on the SD card.
- **An SD card must keep `xm_autorun.sh`** while it stays in the camera: without the hook, `App` formats the card to
  its own `WFS` format.

Partitions (`mtdparts=sfc:`): boot 0x0-0x40000, romfs -0x320000, usr -0x740000, web -0x780000, custom -0x7b0000,
mtd -0x800000.

## Flash with the vendor upgrader from the SD card (fallback)

For a camera whose DVRIP upgrade does not work, or a `/usr` that may not boot. Needs the SD-card telnet.

1. Copy `guard.sh`, the new image and the original one to `usrflash/` on the SD (`xfer`), and call `guard.sh` from
   `xm_autorun.sh` before anything else: `[ -f "$SD/usrflash/guard.sh" ] && sh "$SD/usrflash/guard.sh"`. The original
   image is the dump packed as is: its last 64 bytes (all `0xff`) cut, then
   `./xmpack.py usr_orig.bin usr-x.squashfs.img:orig.img:0x320000:0x740000`. Set `ORIG_CRC` in `guard.sh` to the CRC
   of the dump (`xfer sum /dev/mtd2` on the camera).
2. `touch usrflash/maint`, reboot. **Maintenance mode**: `guard.sh` puts a sleeping stand-in over `/usr/bin/App` and
   feeds the watchdog, so nothing reads `/usr` while it is rewritten.
3. Over telnet: `rm usrflash/maint; touch usrflash/pending`, copy the new image to `/var`, run
   `cd /var && /bin/upgrader file /var/NEW_all.bin 1 1 1 1`. It reboots when done (about a minute).
4. The camera boots the new `/usr`. `pending` arms a **dead-man switch**: unless `pending` is deleted within 600 s,
   `guard.sh` burns the original back with the upgrader (no network needed), and the camera reboots stock. Check
   (CRC of `/dev/mtd2` with `xfer sum`, `App` running, fps in `/proc/umap/vi`, RTSP, telnet), then `rm pending`.

In `file` mode the upgrader needs nothing from `/usr` (only romfs libraries, no video memory), and it burns only the
listed partitions.
