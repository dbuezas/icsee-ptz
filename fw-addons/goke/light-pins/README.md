# light-pins add-on (G4-WR): the light pins panel

With the [`webapp`](../../shared/webapp/README.md) add-on, the web page's *Device* tab gets a *Light pins* panel:
it switches the infrared LED pin on and off and moves the IR-cut filter by hand, whatever the day/night mode, and
shows the pins' state. It is the same panel the XM530 cameras get from
[`lights-only-when-watched`](../../shared/lights-only-when-watched/README.md#light-pins-panel), which does not work
on the G4-WR; this add-on is only the panel.

App (the camera's main program) changes the pins again at its next day/night switch or mode change.

```sh
TELNET_PASS=... ../../build.sh mtd2_usr.bin telnet webapp light-pins
```

`build.sh` refuses it on a `/usr` that is not the G4-WR's.

## The pins

| Panel row | GPIO | What App does with it |
|---|---|---|
| Infrared LEDs | 16 (`IR_CTRL`) | high at night, low by day, but only in some day/night modes; in automatic mode (0) it holds it low |
| IR-cut filter | 56 (night), 58 (day) | a 0.2 s pulse on one of them moves the filter: 56 takes it out (night), 58 puts it in (day) |
| (light sensor) | 57, input | read every 0.1 s; high = dark |

The camera has no white LED, so the panel has no white LED row. The light sensor's level is in the file
(`sensor=high|low`), not on the panel.

From App's code, in automatic mode the infrared LEDs seem to follow the light sensor in hardware, and GPIO 16 may
not be wired to them at all. I have not tested it yet: the panel is the way to find out (cover the lens or not,
and switch GPIO 16).

## How it works

`lightpins` is a small static program (about 25 KB), started from `AppRun.sh` before App. Every 0.1 s it reads
`/var/run/light-pins` (in RAM; the web app reaches it through `/addon/light-pins`). The page writes one command
into it (`cmd=ir_on`, `ir_off`, `cut_night`, `cut_day`); `lightpins` runs it and writes the pins' state back
without it:

```
ir_pin=16
ir=on|off|input
cut_pins=56,58
cut=night|day|input|-
sensor_pin=57
sensor=high|low
```

`cut` is the last pulse sent from the panel (`-`: none yet). `input` means the pin is not an output, so
`lightpins` left it alone (App sets the pins up a few seconds after boot).

App writes these pins through `/dev/xm_gpio` (the `XmGpio.ko` driver), which gives each pin to one owner name.
`lightpins` does not ask the driver for the pins: it writes the GPIO registers through `/dev/mem`. On this chip
each pin's data register is its own address, so a write changes only that pin, never another pin of the same
group that App is using. From `XmGpio.ko`'s code: it keeps no copy of the levels and runs no timer; when App
writes a pin, the driver reads the register and changes it only if the level differs. So a level set from the
panel stays until App's next write to that pin. `lightpins` never changes a pin's direction or its pin mux.

The IR-cut pulse is App's own: the other pin low, this pin high for 0.2 s, then low.

To test without the web app, over telnet:

```sh
cat /var/run/light-pins
echo cmd=cut_night > /var/run/light-pins; sleep 1; cat /var/run/light-pins
```
