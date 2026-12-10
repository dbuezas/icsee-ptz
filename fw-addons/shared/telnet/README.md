# Telnet add-on

A root shell over telnet on port 23, always on, protected by its own password. No SSH (too big for the partition).

For every supported camera (XM530 R80X30-PQ and X2C-WR, Goke G4-WR): `../../build.sh FIRMWARE telnet`. On a stock
Goke, [`../../goke/telnet-sd/`](../../goke/telnet-sd/README.md) starts the same server from an SD card, with no flashing.

## Build

The add-on has no default password. `build.sh` refuses to build it without one:

```sh
TELNET_PASS=my-telnet-password ./build.sh OFFICIAL_all.bin telnet
```

The password is stored in the image as `/usr/telnet.pass`, in plain text: keep the built images private.

## Use

```sh
telnet <camera-ip>      # "camera telnet", then "Password: "
```

You get a `/bin/sh` root shell. busybox is minimal: no `id`, `uname`, `head`, `tr` or `nc`.

## Change the password without reflashing

```sh
echo new-password > /mnt/mtd/telnet.pass
```

This file wins over the one in the image and survives a reboot. It applies to the next connection. An empty file turns
telnet off (no login accepted, and it does not start after a reboot): the only way back in is then a reflash.
`rm /mnt/mtd/telnet.pass` goes back to the password in the image.

It is independent of the iCSee password and of the RTSP/ONVIF password (`addons.pass`).

## How it works

`telnetd.c` is a small static server, started at boot before the camera's main program (XM530: from `app.sh`;
Goke: from `AppRun.sh`). It does **not** call `/bin/login`, because the camera's own one rejects the correct root
password (its `crypt()` does not reproduce the stored hash). With no password set it does not start. A wrong password
costs 2 seconds, three of them close the connection.

The camera's own telnet switch (DVRIP `OPTelnetControl`) does nothing: the stock firmware has no `telnetd` and no
telnet applet in busybox, and the R80X30-PQ answers `Ret 607` to a `get` of it. So this server is always on.

## Security notes

- Telnet is plain text: the password and the whole session can be read by anyone who can sniff the network. Home LAN only.
- Port 23 is always open. Anyone on the network who knows (or guesses) the password has full control of the camera.

## File transfer: `xfer`

`telnetd` is also a tiny file transfer, for cameras whose busybox has no `nc`, `tftp`, `wget` or `base64` (the Goke
G4-WR). Run it from the telnet shell as `xfer ...` (the add-on installs the symlink `/usr/bin/xfer`), or as
`telnetd xfer ...` where there is no symlink (the SD card):

```sh
# on the camera                               # on the Mac
xfer recv 5000 /var/tmp/f.bin                  nc -w 3 CAMERA_IP 5000 < f.bin
xfer send 5001 /var/tmp/f.bin                  nc -w 3 CAMERA_IP 5001 > f.bin
xfer sum /var/tmp/f.bin                        crc32 f.bin
```

Each waits up to 60 s for ONE connection, then prints the size and CRC32 (the same as the Mac's `crc32`). `recv`
writes `FILE.part` and renames it at the end. The port is open only while it waits: start it, then connect at once.
About 4 KB more binary (1.4 KB compressed).
