# wifi-repeater add-on: the camera repeats its Wi-Fi

The camera opens a second Wi-Fi network next to its own link, on the same radio and channel. Devices that join it
are on the **same network** as everything else: they get their address from the home router, Home Assistant and
other devices reach them and they reach everything, and `.local` names (`homeassistant.local`) work.

I use it to bring Wi-Fi to a spot the router does not reach but a camera does: web pages, Home Assistant and camera
video work through it, at a few Mbit/s ([Speed](#speed)).

For the X2C-WR, the R80X30-PQ and the G4-WR. It also runs on my CareCam
([carecam-ptz](https://github.com/dbuezas/carecam-ptz), `addons/wifi-repeater`).

## Setup

The easy way: with the [`webapp`](../webapp/README.md) add-on, the web page's Device tab and the Home Assistant
integration both show a *Wi-Fi repeater* switch, a network name and a password (admin login only).

Or by hand: write `/mnt/mtd/Config/repeater.conf` on the camera (over telnet). It stays across reboots and
reflashes; a factory reset deletes it, so a reset camera keeps neither the network's name nor its password:

```sh
cat > /mnt/mtd/Config/repeater.conf <<'EOF'
ssid=Camera-Wi-Fi
pass=a-long-password
EOF
chmod 600 /mnt/mtd/Config/repeater.conf
```

- `ssid`, `pass` (WPA2, at least 8 characters): the new network. Without them the add-on does nothing.
- `enabled` (default 1): `0` turns the access point off and keeps the name and password.
- `max_clients` (default 4): more clients take more of the camera's little free memory.
- `guard_kb` (default 2500): see [Memory guard](#memory-guard).
- `dhcp_server` (default: the gateway): where client DHCP requests go.

The file is the single source of truth: `repeaterd` rereads it every 5 s and turns the access point on or off to
match. No restart. The log is `/var/run/repeater/log` (RAM). The web page and Home Assistant change the file through
the [`webapp`](../webapp/README.md) add-on.

Repeaters can be chained: a repeater can be the client of another one.

## Memory guard

The X2C-WR has about 1 MB free with the camera running. The guard turns the access point off for 10 minutes
when free memory (MemFree + Cached) stays under `guard_kb` for 15 s, or when the kernel's unreclaimable memory
grows by more than 1 MB while it is on. It then turns back on by itself.

## Speed

A download from a computer on the home network to a CareCam (which gets 28 to 31 Mbit/s straight from the router):

| Through | Mbit/s | Ping (average) |
|---|---|---|
| X2C-WR | 4.5 to 5 | 52 ms |
| R80X30-PQ | 3.5 to 3.9 | 66 ms |
| G4-WR | 2.4 to 2.5 | 65 ms |
| R80X30-PQ, then X2C-WR (chain) | 4.1 to 4.7 | 77 ms |

The radio is the limit: it sends each packet twice on one channel (in, then out), while the CPU stays about half idle.

## Build

```sh
./build.sh FIRMWARE.bin telnet wifi-repeater [other add-ons]
```

The build stops if the firmware has no `hostapd`.

How it works: [DEVELOPMENT.md](../../DEVELOPMENT.md#wifi-repeater).
