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

Or by hand: write `/mnt/mtd/repeater.conf` on the camera (over telnet). `/mnt/mtd` keeps it across reboots and
reflashes:

```sh
cat > /mnt/mtd/repeater.conf <<'EOF'
ssid=Camera-Wi-Fi
pass=a-long-password
EOF
chmod 600 /mnt/mtd/repeater.conf
```

- `ssid`, `pass` (WPA2, at least 8 characters): the new network. Without them the add-on does nothing.
- `enabled` (default 1): `0` turns the access point off and keeps the name and password.
- `max_clients` (default 4): more clients take more of the camera's little free memory.
- `guard_kb` (default 2500): see [Memory guard](#memory-guard).
- `dhcp_server` (default: the gateway): where client DHCP requests go.

The file is the single source of truth: `repeaterd` rereads it every 5 s and turns the access point on or off to
match. No restart. The log is `/var/run/repeater/log` (RAM). The web page and Home Assistant change the file through
the web app's add-on settings API ([`wsdvrip`](../webapp/README.md#wsdvrip)).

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

`install.sh` stops if the firmware has no `hostapd`, builds `mdnsrelay`, `dhcpfwd` and `wifictl`, installs
`repeaterd` and adds `/usr/bin/repeaterd &` to the boot script.

## Internals ("route" mode)

- `hostapd` (part of the stock firmware) runs the access point on `p2p0`, the radio's spare interface, on the
  channel of the camera's own link (`eth2` or `eth3`, the interface of the default route). If the router changes
  channel, the access point follows.
- Clients send DHCP to `dhcpfwd`, which passes it to the router, so they get normal home addresses.
- `p2p0` has the camera's own address as a /32. With forwarding and proxy ARP on both sides, the camera answers
  ARP for its clients on the home side and for the home network on the client side, and routes between them.
  Each client gets a /32 route while it is associated (hostapd's client list + the ARP table); a client that
  leaves loses it at once, so it works again when it joins the home Wi-Fi directly.
- When a client joins, gratuitous ARPs tell the home network that its address is here now, and tell the client
  that the home hosts are behind the camera. Without them, devices keep sending to the old MACs for a minute or more.
- In a chain, the gratuitous ARPs reach the upstream repeater, which takes them in (`arp_accept` on its access point
  side) and routes those clients too.
- `mdnsrelay` repeats mDNS between both sides:
  - Toward the clients it sends a unicast copy to each one, never multicast: multicast to a sleeping phone hangs
    the X2C-WR's Wi-Fi driver (atbm), and with it the whole camera.
  - Android looks up `homeassistant.local` with a plain DNS query from a random port, which takes only a unicast
    answer to that port. The relay asks the home side from its own port, and sends the answer back to the client.
- One `reconcile()` every 5 s compares what is wanted (config, link, memory) with what runs and changes only what
  differs. It forks almost nothing: on the X2C-WR a shell monitor running `ps`, `awk` and `iw` every 2 s crashes
  the camera within minutes.
- No NAT (the kernel has no netfilter). A true bridge would need the router to accept "4-address" frames from a
  client, which home routers allow only for their own repeaters; routing with proxy ARP gives the same result.

Three small C helpers make one code path for every camera:

| Helper | Does | Instead of |
|---|---|---|
| `wifictl freq` | the channel of the camera's link (wireless-extensions ioctl) | `iw` (the G4-WR has none); the R80X30-PQ's kernel has no wireless extensions, so there `repeaterd` falls back to its `iw` |
| `wifictl stations` | the associated clients (hostapd's control socket) | `iw` |
| `wifictl garp` | the gratuitous ARPs | busybox `arping`, which refuses addresses the camera does not own |
| `dhcpfwd` | the DHCP relay | busybox `dhcprelay` (the G4-WR has none) |
