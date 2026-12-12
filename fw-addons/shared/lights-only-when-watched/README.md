# lights-only-when-watched add-on: night lights only while someone watches

At night the camera turns on its infrared LEDs (and the white light, on cameras that have one). With this add-on
they stay off while no one watches the video and nothing is recorded to the SD card, and come on as soon as
someone starts watching. Useful when the glow bothers someone, or draws insects to the camera.

Without the lights the night image is black, so motion and person detection see nothing at night.

## How it works

`lightsd` checks every 100 ms:

- **Watched:** the camera itself sent at least 25 IP packets in the last second. Video is at least one packet a
  frame, so a stream sends 30 to 100 a second; with no viewer the camera sends 1 to 3, 12 at most (Home
  Assistant's polls, MQTT, NTP). Every way of watching counts: RTSP, DVRIP, the web app, the phone app (a telnet
  session too). Packets the camera forwards (the `wifi-repeater` add-on) and loopback packets do not count.
- **Recording:** the sectors written to an SD card (`/proc/diskstats`) went up.

The lights are kept off from `idle_s` seconds after the last of these, and during the first minute after boot they
work as stock. On the X2C-WR the infrared was on before `ffmpeg` got the first frame of the RTSP stream (1.8 s after
it opened it), and off 3 s after the stream ended. No false turn-on in 3 idle minutes.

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
