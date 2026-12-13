# local-only add-on: a switch that cuts the camera off from the internet

One switch, off by default. While it is on, the camera's own programs cannot reach the internet at all: no cloud,
no P2P relay, no phone-home, no firmware update check, no internet time. Everything on the local network keeps
working: the video, the iCSee app on the same network, Home Assistant, the web app, RTSP, ONVIF, MQTT, and the
[`wifi-repeater`](../wifi-repeater/README.md) add-on (its clients still reach the internet).

It works in every case, whatever the router, and with nothing else installed. It does not change any of the
camera's own cloud switches: they keep their values, and this switch is on top of them.

## Setup

```sh
TELNET_PASS=... ../../build.sh FIRMWARE telnet webapp local-only
```

The build also needs the soft-float ARM compiler (see [DEVELOPMENT.md](../../DEVELOPMENT.md#toolchain)).

With the [`webapp`](../webapp/README.md) add-on, the web page's settings and the Home Assistant integration show a
*Local-only mode* switch. Or write `/mnt/mtd/Config/local-only.conf` over telnet: `enabled=0` is off, anything
else is on (the same rule the web app and Home Assistant use). A change applies to the next connection, with no
restart.

A **factory reset turns it off**: the reset empties `/mnt/mtd/Config`, and the camera is stock again. Turn the
switch on again to go back.

## Good to know

- **Time.** The camera cannot reach the internet time servers. Set its clock from Home Assistant (the
  *Clock synchronize* button), or let an automation press it once a day.
- **DNS questions still leave the camera.** The C library looks names up on its own, so the camera still asks your
  DNS server for its cloud names. No connection follows: the camera gets the address and cannot use it.
- **Connections that were open before the switch** stay open until they close. A reboot closes them all.
- **Check that it is active:** over telnet, `grep -c localonly /proc/$(pidof Sofia)/maps` (G4-WR: `pidof App`)
  answers 1 or more. If the library is not loaded, the switch still shows on but nothing is blocked.
- **It stops what the camera starts, not what comes in.** To keep the camera unreachable from the internet,
  do not forward router ports to it.

## Cameras

X2C-WR, R80X30-PQ, G4-WR.

How it works: [DEVELOPMENT.md](../../DEVELOPMENT.md#local-only).
