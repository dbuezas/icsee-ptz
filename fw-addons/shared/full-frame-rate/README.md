# full-frame-rate: 25 fps instead of about 12

Stock, these cameras stream about 12 fps on the main stream, although their sensor can do 25. The cause is different
on each chip, so the fix is too. This one add-on has both: `install.sh` runs the fix for the camera's chip
(`goke/` or `xm530/`), as `build.sh` found it from the firmware.

```sh
./build.sh FIRMWARE telnet full-frame-rate      # the same name for every camera
```

| Camera | Chip | Stock | Cause | Fix |
|---|---|---|---|---|
| R80X30-PQ, X2C-WR | XM530 | 12.5 fps | one video buffer for the main stream: every other frame is dropped | a second buffer ([XM530](#xm530-r80x30-pq-and-x2c-wr)) |
| G4-WR | Goke GK7202V300 | 12 fps | its product config sets the sensor to 12 fps | the sensor at 25 fps, and a real 1080P size ([Goke](#goke-g4-wr)) |

## XM530: R80X30-PQ and X2C-WR

The sensor and the encoder run at 25 fps, but the video input gives the main stream **one** frame buffer: while the
encoder reads it, the next frame has nowhere to go and is dropped, so every other frame is lost (at night, when the
sensor slows down, even more). This fix gives it a second buffer and makes room for it in the video memory.

The fix is the same on both cameras, but each firmware has its own knob for it, and neither understands the other's:

| | R80X30-PQ (2022 firmware) | X2C-WR (2023 firmware) |
|---|---|---|
| Video drivers | older (`xm530_vi.ko`) | newer (`vi`, `vb`) |
| Where the buffer count is set | the driver's `buffer` parameter (`/usr/lib/modules/loadxm530`: `VI_BUFF=1,1,1` → `2,2,1`, main and sub stream) | `Encode.json` `Vi.ViX` `"VbBlk": 1` → `2`, main and sub stream (Sofia's setting; this Sofia has it, the driver has no `buffer` parameter) |
| Room in the video memory | the main stream is captured straight at 720p (the same whole picture, scaled by the video input) instead of at 3M (2288x1288) and scaled later: two 720p buffers take less than one 3M buffer | 1 MB more video memory (`mem=21M`), set by the [`full-sensor-view`](../../xm530/full-sensor-view/README.md) add-on in its modes `720` (default) and `crop720` |
| Needs | nothing else | `full-sensor-view` in mode `720` or `crop720` (the main stream captured at 720p); otherwise it keeps 1 buffer |
| Measured (frames counted by the clock) | main 12.5 → 24.8 fps, sub ~19 → 25 | main 12.6 → 25 fps, sub 12.6 → 25 |

On the R80X30-PQ the main stream then offers 720P only (its 3M and 1080P were 720p-class pictures scaled up anyway),
and 12 MB of video memory stay free (452 KB before).

### How

`xm530/full-frame-rate.sh` holds every rule, for both cameras; `xm530/install.sh` only hooks it in:

- `loadxm530` (run by `rcS` before the app, on firmwares that have it) takes `VI_BUFF` from
  `full-frame-rate.sh vi_buff`: `2,2,1` on an R80X30-PQ with the stock `Encode.json`, else the stock `1,1,1`.
- `app.sh` runs `full-frame-rate.sh` just before Sofia, so after `full-sensor-view.sh`. It writes an edited copy of
  `Encode.json` (read-only custom partition) and mounts it over the real one, in RAM only, and only if every line it
  edits is exactly the stock one (on the X2C-WR: as `full-sensor-view.sh` left it). What it did is in `/var/full-frame-rate.log`.

Off: `touch /mnt/mtd/full-frame-rate.off; reboot`. On again: `rm /mnt/mtd/full-frame-rate.off; reboot`.

## Goke: G4-WR

For `IPC_GK7202V300_G4-WR_S38` (Goke GK7202V300). Two ways to use it:

- **The add-on**, in flash: `../../build.sh mtd2_usr.bin telnet full-frame-rate` (`GOKE_FPS=...` sets the rate, default 25)
  writes the edited file into `/usr` as plain JSON.
- **From the SD card**, no flashing, with the [`telnet-sd`](../../goke/telnet-sd/README.md) card: `goke/make_sd.py` (below).

The camera streams 12 fps whatever FPS is set in the app (main and sub stream, day and night). The cause is in its
product config, `/usr/jsons/GK7202V300_IPC_G4-WR_LIBXMCAP.json`: the main stream's encode mode forces the sensor to
`"ispFrameRate": [12, 12]` (PAL, NTSC), while the same file lets the encoder go up to `"DstFpsMax": {"3M": 20,
"4M": 18}`. The main stream has one frame buffer (`VbParams` `MAX` `"VbCount": 1`) written in a wrap
(`"bOneBufWrap": 1`).

The files in `/usr/jsons` are obfuscated (`XMFV1001`): after the 8-byte header, byte k is rotated left by `(k+1) & 7`
bits. `libXmComm.so` `LibXmComm_Json_parseBuffer` undoes it, and also takes plain JSON.

The sensor is 1920x1080 (`/proc/umap/isp`: `SnsW 1920 SnsH 1080`; VI channel 1920x1080), so the stock 3M
(2304x1296) and 4M (2560x1440) main streams are that picture scaled up, and 1080P is not offered at all.

`goke/make_sd.py` makes a plain copy of the file with `ispFrameRate` raised and **1080P added** as a main stream size (`CaptureSizes`, `EncCapSizeSrcs`, `DstFpsMax`,
`Main2SecondMappings`). Then pick 1080P in the app or over DVRIP. On the SD card, `full-frame-rate-sd.sh` (run by `xm_autorun.sh`
before `App` starts) bind-mounts it over the stock one, in RAM: nothing is written to flash, and removing `full-frame-rate/`
from the SD and rebooting undoes it.

| Main stream | Stock | With full-frame-rate (25) |
|---|---|---|
| 1080P (real sensor pixels) | not offered | **25 fps** |
| 3M / 4M (scaled up) | 12 fps | 4M: 18 fps (`DstFpsMax`) |

```sh
# the usr partition unpacked from a dump (../../goke/README.md): unsquashfs -d /tmp/usr mtd2_usr.bin
goke/make_sd.py /tmp/usr /Volumes/SDCARD 25     # -> /Volumes/SDCARD/full-frame-rate/{LIBXMCAP.json,full-frame-rate-sd.sh}
```

`sdtelnet.log` on the SD gets a `full-frame-rate:` line with the value in force after each boot.

On the G4-WR the fix needs no extra memory: the main stream keeps its stock single wrapped buffer.

## Measuring fps (every camera)

Count frames against a clock. Sofia's RTSP and DVRIP timestamps claim 25 fps even when it sends 12.5, so
timestamp-based rates (ffprobe) are wrong here. `cat /proc/umap/vi` twice, 10 s apart (`RecvCnt` per channel), and
`cat /proc/umap/venc` show the real rates.

The slow shutter (`Camera.Param` `EsShutter`, a switch in the integration and the web app) still halves the sensor's
frame rate in low light when it is on.
