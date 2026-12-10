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

Mode `720` is the default because it looks best overall: the whole view, and in the dark almost as clean as the
crops. Without noise reduction the dark picture is two to three times grainier. In the dark, from cleanest to
grainiest: `crop720`, `crop720up1080`, `720`, `1080` at 720P, `1080` at 1080P.

## How it works

- **The isp:** in mode `1080`, a copy patched in RAM is mounted over `/usr/bin/isp` at boot
  (`isp_nr_off`, from `isp_nr_off.c`). 9 instructions force the isp's own "memory saver" path, so it does not
  reserve its four `isp_nr_*` buffers (3.6 MB of MMZ) and keeps the noise reduction off. The tool checks every
  original instruction first; `build.sh` runs it on the image's isp too and stops on any difference.
- **The config**, at each boot (`full-sensor-view.sh`, before Sofia starts): copies `Encode.json` and `Isp.json` from the
  read-only custom partition to `/var/full-sensor-view/`, edits them, and mounts the copies over the originals (RAM only):

  | Setting | `crop720up1080` (stock) | `1080` | `720` | `crop720` |
  |---|---|---|---|---|
  | `Isp.json` `ResolutionSns` (sensor mode) | `"1M"` | `"2M"` | `"2M"` | `"1M"` |
  | `Encode.json` `Vi.CapWHXY` (capture) | `[1280, 720, 0, 0]` | `[1920, 1080, 0, 0]` | `[1920, 1080, 0, 0]` | `[1280, 720, 0, 0]` |
  | `Encode.json` main `CapSize`, `MaxSize` | `"1080P"` | `"1080P"` | `"720P"` | `"720P"` |
  | `Encode.json` main `CapSizeSrc` | `["1080P"]` | `["1080P", "720P"]` | `["720P"]` | `["720P"]` |
  | `Encode.json` `Mem` | `"1080P": [-1, 22]` | `"1080P": [-1, 21]` | `"720P": [-1, 21]` | `"720P": [-1, 21]` |
  | `Encode.json` `Vi.ViX` `VbBlk`, main and sub (set by `full-frame-rate`) | `1` | `1` | `2` | `2` |

  Mode `crop720up1080` mounts nothing; it only sets `mem=22M` back.

  It changes nothing unless the camera is an X2C-WR and every original line is exactly the stock one. What it did is
  in `/var/full-sensor-view.log`.
- **The memory split** (`mem=`) is a kernel boot argument. Sofia sets it from `Mem` and reboots, but its own reboot
  hung the camera once, so `full-sensor-view.sh` writes it first (`armbenv`) and reboots before Sofia starts. One try per value
  (`/mnt/mtd/full-sensor-view.memtry`): if it does not take, it goes on and leaves it to Sofia. A mode change costs one extra
  reboot. With `mem=18M` (14 MB video) Linux ran out of memory and killed Sofia as soon as a client connected.

## Why the noise reduction cannot be switched on and off live

The memory split (`mem=`) is fixed when the kernel boots, and the isp reserves the noise reduction buffers when it
starts. Restarting the isp alone hangs the video. So the noise reduction changes only with the mode, at a reboot.
