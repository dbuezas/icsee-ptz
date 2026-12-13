# telnet-sd — telnet from an SD card, no flashing (Goke GK7202V300 cameras)

Starts a telnet root shell by copying files to the root of an SD card. Nothing is written to flash; pull the SD
and the camera is back to normal. For the Goke GK7202V300 cameras (`IPC_GK7202V300_G4-WR_S38`), not the XM530.

## What goes on the root of the SD

- `telnetd`       — telnet server, static ARM (built from the `shared/telnet` source)
- `xm_autorun.sh` — run at boot
- `Default.sh`    — run on hot-insert (telnet and dump only)
- `telnet.pass`   — ONE line: the password (create it by hand; it is not kept in the repo)

## Use

1. Copy the four files to the root of the SD.
2. Create `telnet.pass` with the password on one line.
3. Insert the SD and reboot the camera (the first time needs a reboot).
4. `telnet <camera-ip> 23`, password from `telnet.pass`, root shell.

The log is `sdtelnet.log` on the SD itself, so a boot that fails can be read after pulling the card.
To undo: pull the card and reboot.

**Keep `xm_autorun.sh` on a card that stays in the camera**: without it, `App` formats the card to its own format
([`../README.md`](../README.md#what-is-different-on-this-camera)).

Build `telnetd`:

```sh
arm-unknown-linux-musleabihf-gcc -static -Os -Wall -I../../shared/common -o telnetd ../../shared/telnet/telnetd.c -lm
```

## How it works

At boot the camera's `rcS` runs, as root, any `/var/tmp/mmcblock0/xm_autorun.sh` found on the SD. `automount.sh` runs
`Default.sh` when the SD is hot-inserted (but only after one boot with the card in, since it gates on
`/var/tmp/completion`, touched only then). Both copy `telnetd` into RAM (`/var`) and start it on port 23, reading its
password from `telnet.pass` on the SD. Both also dump every flash partition to `dump/` on the SD, once (read only;
`dump/.done` marks it done).

`xm_autorun.sh` does more, because its presence makes `rcS` skip its own network start:

- it starts the WiFi (`XmWlanDaemon`) the way `rcS` would;
- before that, it runs `usrflash/guard.sh` if present (the fallback flash, [`../README.md`](../README.md#flash-with-the-vendor-upgrader-from-the-sd-card-fallback));
- and `full-frame-rate/full-frame-rate-sd.sh` if present ([`full-frame-rate`](../../shared/full-frame-rate/README.md#goke-g4-wr)), before `App` starts.
