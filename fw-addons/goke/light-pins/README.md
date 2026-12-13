# light-pins add-on (G4-WR): the light pins panel

With the [`webapp`](../../shared/webapp/README.md) add-on, the web page's *Device* tab gets a *Light pins* panel:
it moves the IR-cut filter by hand, whatever the day/night mode, and
shows the pins' state. It is the same panel the XM530 cameras get from
[`lights-only-when-watched`](../../shared/lights-only-when-watched/README.md#light-pins-panel), which does not work
on the G4-WR; this add-on is only the panel.

App (the camera's main program) changes the pins again at its next day/night switch or mode change.

```sh
TELNET_PASS=... ../../build.sh mtd2_usr.bin telnet webapp light-pins
```

`build.sh` refuses it on a `/usr` that is not the G4-WR's.

The panel has no infrared LED row: no pin turns the G4-WR's infrared LEDs off (they follow their own light sensor),
and the camera has no white LED.

How it works: [DEVELOPMENT.md](../../DEVELOPMENT.md#light-pins).
