# lights-only-when-watched add-on: night lights only while someone watches

At night the camera turns on its infrared LEDs (and the white light, on cameras that have one). With this add-on
they stay off while no one watches the video and nothing is recorded to the SD card, and come on as soon as
someone starts watching. Useful when the glow bothers someone, or draws insects to the camera.

Without the lights the night image is black, so motion and person detection see nothing at night.

## Setup

```sh
TELNET_PASS=... ../../build.sh FIRMWARE telnet webapp lights-only-when-watched
```


With the [`webapp`](../webapp/README.md) add-on, the web page's settings and the Home Assistant integration show a
*Lights only when watched* switch. Or write `/mnt/mtd/Config/lights-only-when-watched.conf` over telnet:

- `enabled` (default 1): `0` turns the add-on off; the lights work as stock.
- `idle_s` (default 3): how long the lights stay on after the last viewer leaves, so a stream that stalls for a
  moment does not turn them off.
- `pins` (default: the board's pins, from `gpio.h`): other light pins, e.g. `pins=86`; it wins over the default.

Flashing an image with the add-on turns it on. A factory reset turns it off (the file is in `/mnt/mtd/Config`, which
the reset empties; at the next boot the file is written with `enabled=0`); the switch turns it back on. `lightsd`
rereads the file every second, and an empty value or a missing file means the defaults. The web page and Home Assistant change it
through the [`webapp`](../webapp/README.md) add-on.

## Light pins panel

On a camera in the table below, the web page's *Device* tab also has a *Light pins* panel. It turns the infrared
LEDs and the white LED on and off and moves the IR-cut filter by hand, whatever the day/night mode, and shows the
pins' state. The camera changes them again at its next day/night switch or mode change, and while no one watches
the add-on still keeps the infrared and white lights off.

## Cameras

| Camera | Lights | Pins |
|---|---|---|
| X2C-WR | infrared | GPIO 86 (IR-cut filter: 164, 165) |
| R80X30-PQ | infrared, white | GPIO 39 (IR-cut filter: 1, 2); white LED GPIO 41 |
| G4-WR | infrared | not supported; the panel comes from the [`light-pins`](../../goke/light-pins/README.md) add-on |

On the R80X30-PQ, day/night mode 4 (colour with the white light) does not switch the white LED on by itself: the
camera's auto exposure dims it in steps from off, and turns it up only when the picture runs out of exposure. For
the white light as a plain night light, use mode 3 with the white light mode set to automatic.

On the G4-WR no pin turns the infrared LEDs off: they follow their own light sensor in hardware. So `build.sh`
refuses the add-on for the Goke.

How it works: [DEVELOPMENT.md](../../DEVELOPMENT.md#lights-only-when-watched).
