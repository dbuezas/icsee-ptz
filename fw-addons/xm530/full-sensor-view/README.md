# full-sensor-view add-on (X2C-WR only)

Makes the X2C-WR use its **whole sensor**. Stock, it reads a 720p window from the middle of its 1080p sensor and
scales it up to 1080p, because its 32 MB of RAM do not fit a 1080p encoder next to the 3D noise reduction. With this
add-on the camera has four modes:

| Mode | Picture | Main stream | 3D noise reduction | Video memory (MMZ) |
|---|---|---|---|---|
| `1080` | whole sensor | real 1080p; 720P selectable live over DVRIP, no reboot | off | 11 MB (`mem=21M`) |
| `720` (default) | whole sensor | the 1080p picture scaled down to 720p, room for 2 frame buffers | on | 11 MB (`mem=21M`) |
| `crop720` | 720p window from the middle | 720p, no upscale, room for 2 frame buffers | on | 11 MB (`mem=21M`) |
| `crop720up1080` | 720p window from the middle | scaled up to 1080p (stock, as the camera ships) | on | 10 MB (`mem=22M`) |

The whole sensor gives a wider view: the lens edges show.

Modes `720` and `crop720` leave room for a second frame buffer, which the
[`full-frame-rate`](../../shared/full-frame-rate/README.md) add-on uses for 25 fps instead of about 12.

```sh
echo 1080 > /mnt/mtd/full-sensor-view.mode; reboot   # mode 1080 (or crop720, crop720up1080)
rm /mnt/mtd/full-sensor-view.mode; reboot            # back to mode 720 (the default)
```

In the modes with a 720P main stream, choose 720P over DVRIP too, then reboot: a saved 1080P gives a broken stream.

A mode change costs one extra reboot (the camera sets its memory split first). The add-on changes nothing on another
camera, or if the camera's video config is not exactly the stock one; what it did is in `/var/full-sensor-view.log`.

```sh
TELNET_PASS=... ../build.sh OFFICIAL_all.bin telnet full-sensor-view full-frame-rate
```

Mode `720` is the default because it looks best overall: the whole view, and in the dark almost as clean as the
crops. Without noise reduction the dark picture is two to three times grainier. In the dark, from cleanest to
grainiest: `crop720`, `crop720up1080`, `720`, `1080` at 720P, `1080` at 1080P.

How it works: [DEVELOPMENT.md](../../DEVELOPMENT.md#full-sensor-view).
