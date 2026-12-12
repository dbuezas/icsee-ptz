# lights-only-when-watched add-on: night lights only while someone watches

At night the camera turns on its infrared LEDs (and the white light, on cameras that have one). With this add-on
they stay off while no one watches the video and nothing is recorded to the SD card, and come on as soon as
someone starts watching. Useful when the glow bothers someone, or draws insects to the camera.

Without the lights the night image is black, so motion and person detection see nothing at night.

## How it works

- **Watched:** Sofia (the camera's main program) says so itself. It writes `First Monitor Video` to its output
  when the first viewer starts a stream, and `None Monitor Video` when the last one leaves. That covers the main
  and the sub stream, over DVRIP (Home Assistant, the phone app on the LAN, the [`rtsp`](../../xm530/rtsp/README.md)
  add-on) and over Sofia's own RTSP server (checked on the X2C-WR and the R80X30-PQ). Snapshots do not count, and
  neither does the amount of traffic. Not checked: the phone app over the cloud.
- **Recording:** the sectors written to an SD card (`/proc/diskstats`) went up; checked every 100 ms.

`install.sh` changes the `/usr/bin/Sofia` line of `app.sh` to `/usr/bin/lightsd -- /usr/bin/Sofia`. `lightsd`
starts Sofia with its output on a pseudo-terminal, because on a pipe Sofia's text waits in a 4 KB buffer for
minutes (on the X2C-WR the message had not come out 30 s into a stream); on a terminal each line comes out at once.
`lightsd` passes every byte on unchanged to `dvrHelper` (which logs it to `/var/sofia.log`), and Sofia's input (its
console) stays `dvrHelper`'s, so nothing else changes. When Sofia ends, `lightsd` gives the pins back and exits,
and `app.sh` goes on as before. If `lightsd` dies, Sofia keeps running; only its log stops until the next boot.

The lights are kept off from `idle_s` seconds after the last viewer left or the last SD write. A viewer turns them
on within 0.1 s of Sofia's message.

The camera's main program stays the single source of truth for the lights: it still decides day or night and
writes each light's on/off value. `lightsd` never changes that value. It only takes a lit pin away from the main
program (the pin becomes an input, so the light goes off) and gives it back (an output again, with the value the
main program last wrote). It checks every 100 ms, so a light the main program turns on while no one watches is
off again within 0.1 s.

## Setup

With the [`webapp`](../webapp/README.md) add-on, the web page's settings and the Home Assistant integration show a
*Lights only when watched* switch. Or write `/mnt/mtd/lights-only-when-watched.conf` over telnet:

- `enabled` (default 1): `0` turns the add-on off; the lights work as stock.
- `idle_s` (default 3): how long the lights stay on after the last viewer leaves, so a stream that stalls for a
  moment does not turn them off.

A missing file means the defaults. `lightsd` rereads the file every second, through the same `/addon/` API as
the [`wifi-repeater`](../wifi-repeater/README.md#setup) add-on.

## Cameras

| Camera | Lights | Pins |
|---|---|---|
| X2C-WR | infrared | GPIO 86 |
| G4-WR | infrared | not possible: the LEDs switch on by themselves, from their own light sensor |

On the G4-WR no output pin changes when the infrared comes on (only an input, GPIO 57, the light sensor that App
reads), its two PWM outputs do not drive the LEDs, colour mode (IR-cut filter in) leaves them on, and App has no code for
an infrared LED, only for the IR-cut
filter. So `build.sh` refuses the add-on for the Goke.

The pins are in [`gpio.h`](gpio.h), per board (the `Hardware` name in `/mnt/custom/ProductDefinition`), or in
`pins=` in the config file (for example `pins=86`), which wins. On a board with no known pins `lightsd` only keeps
its log.

To find a light's pin on a new board: cover the lens until the lights come on, then read `/var/run/lightsd.log`.
It has every output pin that changed level and kept it for 2 s or more (`123 gpio 86 on`). The IR-cut filter's
pins only pulse for about 0.2 s and the PTZ motors' pins switch every few tens of ms, so they rarely show up.
