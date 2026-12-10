# digital-zoom add-on (X2C-WR, with full-sensor-view mode 720)

Live digital zoom on the main stream, done in the chip, not in the viewer, with no reboot and no lost frames.

With [`full-sensor-view`](../full-sensor-view/README.md) in mode `720` (its default), the chip scales the whole 1920x1080 sensor down to
the 1280x720 main stream. This add-on makes it scale down less and keeps the 1280x720 in the middle (or anywhere):

| Zoom | The chip scales the sensor to | Picture |
|---|---|---|
| 1 | 1280x720 | the whole sensor (as without the add-on) |
| 1.25 | 1600x900 | the middle 80 % |
| 1.5 (max) | 1920x1080, no scaling | the middle 67 %, real sensor pixels |

Past 1.5 there is nothing more to gain: the scaler cannot scale up, and the sensor has no more detail. A viewer can
still enlarge the picture.

```sh
digital-zoom                 # what is wanted now, as JSON
digital-zoom 1.3             # zoom 1.3, same center as before
digital-zoom 1.5 0.2 0.5     # zoom 1.5, center at 20 % from the left, halfway down (0..1)
```

**The zoom buttons of every app work:** the daemon watches the DVRIP requests that reach Sofia (port 34567, a
read-only packet socket with a kernel filter, so other traffic never wakes it). PTZ `ZoomTile` zooms in and `ZoomWide`
zooms out, until the next PTZ command (the stop): from 1 to 1.5 in 2 s at speed 5 of 8. That covers the iCSee app,
the icsee-ptz integration, ONVIF (the [`onvif`](../onvif/README.md) add-on sends DVRIP to Sofia) and the
[`webapp`](../../shared/webapp/README.md) page's zoom buttons. Sofia itself ignores them, as it has no zoom lens. A move that never
gets its stop ends by itself after 20 s. `ZOOM_DEBUG=1 digital-zoom -d` prints every PTZ command it sees.

- **One truth:** `/var/digital-zoom` (RAM) holds the wanted zoom. `digital-zoom -d` (started at boot) puts the chip back to it every
  0.5 s, so if Sofia ever rewrites the scaler, the zoom comes back. After a reboot the zoom is 1 again.
- **Hands off elsewhere:** before every write it checks that the chip gets the whole sensor (1920x1088) and crops
  1280x720 for the main stream. In any other full-sensor-view mode, or on another camera, it writes nothing
  (`/var/digital-zoom.log` says so).
- Only the main stream zooms. The sub stream and snapshots keep the whole picture.
- It writes the VI registers through `/dev/mem`: chn 0 scaler at `0x34080004` (per axis: size-1 out and in, ratio,
  remainder, reciprocal and a flag, as `vi.ko`'s `vi_set_chn_attr` computes them) and crop at `0x34081000`.
