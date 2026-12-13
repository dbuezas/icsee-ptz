# full-frame-rate: 25 fps instead of about 12

Stock, these cameras stream about 12 fps on the main stream, although their sensor can do 25. The cause is different
on each chip, so the fix is too; this one add-on picks the right one.

```sh
./build.sh FIRMWARE telnet full-frame-rate      # the same name for every camera
```

| Camera | Chip | Stock | With the add-on |
|---|---|---|---|
| R80X30-PQ, X2C-WR | XM530 | 12.5 fps | 25 fps, main and sub stream ([XM530](#xm530-r80x30-pq-and-x2c-wr)) |
| G4-WR | Goke GK7202V300 | 12 fps | 25 fps at a real 1080P main stream size ([Goke](#goke-g4-wr)) |

## XM530: R80X30-PQ and X2C-WR

The main stream gets a second frame buffer, so it stops dropping every other frame.

- **R80X30-PQ:** works by itself. The main stream then offers 720P only (its 3M and 1080P were 720p-class pictures
  scaled up anyway).
- **X2C-WR:** needs [`full-sensor-view`](../../xm530/full-sensor-view/README.md) in mode `720` (its default) or
  `crop720`, which makes room in the video memory. In other modes it keeps one buffer (about 12 fps).

The add-on changes nothing unless the camera's video config is exactly the stock one. What it did is in
`/var/full-frame-rate.log`.

Off: `touch /mnt/mtd/full-frame-rate.off; reboot`. On again: `rm /mnt/mtd/full-frame-rate.off; reboot`.

## Goke: G4-WR

The camera streams 12 fps whatever FPS is set in the app (main and sub stream, day and night): its product config
sets the sensor to 12 fps. Its sensor is 1080p, so the stock 3M and 4M main streams are that picture scaled up, and
1080P is not offered at all. The fix sets the sensor to 25 fps and adds 1080P as a main stream size. Pick 1080P in
the app or over DVRIP.

| Main stream | Stock | With full-frame-rate (25) |
|---|---|---|
| 1080P (real sensor pixels) | not offered | **25 fps** |
| 3M / 4M (scaled up) | 12 fps | 4M: 18 fps |

Two ways to use it:

- **The add-on**, in flash: `../../build.sh mtd2_usr.bin telnet full-frame-rate` (`GOKE_FPS=...` sets the rate,
  default 25).
- **From the SD card**, no flashing, with the [`telnet-sd`](../../goke/telnet-sd/README.md) card. Nothing is written
  to flash; removing `full-frame-rate/` from the SD and rebooting undoes it. `sdtelnet.log` on the SD gets a
  `full-frame-rate:` line with the value in force after each boot.

  ```sh
  # the usr partition unpacked from a dump (../../goke/README.md): unsquashfs -d /tmp/usr mtd2_usr.bin
  goke/make_sd.py /tmp/usr /Volumes/SDCARD 25     # -> /Volumes/SDCARD/full-frame-rate/{LIBXMCAP.json,full-frame-rate-sd.sh}
  ```

## Measuring fps (every camera)

Count frames against a clock. Sofia's RTSP and DVRIP timestamps claim 25 fps even when it sends 12.5, so
timestamp-based rates (ffprobe) are wrong here. `cat /proc/umap/vi` twice, 10 s apart (`RecvCnt` per channel), and
`cat /proc/umap/venc` show the real rates.

The slow shutter (`Camera.Param` `EsShutter`, a switch in the integration and the web app) still halves the sensor's
frame rate in low light when it is on.

How it works: [DEVELOPMENT.md](../../DEVELOPMENT.md#full-frame-rate).
