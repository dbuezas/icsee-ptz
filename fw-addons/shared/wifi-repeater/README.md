# wifi-repeater add-on: the camera repeats its Wi-Fi

The camera opens a second Wi-Fi network next to its own link, on the same radio and channel. Devices that join it
are on the **same network** as everything else: they get their address from the home router, Home Assistant and
other devices reach them and they reach everything, and `.local` names (`homeassistant.local`) work.

I use it to bring Wi-Fi to a spot the router does not reach but a camera does. On the X2C-WR: a phone and a
CareCam on it at once, web browsing, YouTube, Home Assistant, and live video from both cameras through it, about
11 Mbit/s at best (one radio takes turns between the two networks).

## Setup

The easy way: with the [`webapp`](../webapp/README.md) add-on, the web page's settings and the Home
Assistant integration both show a *Wi-Fi repeater* switch, a network name and a password.

Or by hand: write `/mnt/mtd/repeater.conf` on the camera (over telnet). `/mnt/mtd` keeps it across reboots and
reflashes:

```sh
cat > /mnt/mtd/repeater.conf <<'EOF'
ssid=Garden-Wi-Fi
pass=a-long-password
EOF
chmod 600 /mnt/mtd/repeater.conf
```

- `ssid`, `pass` (WPA2, at least 8 characters): the new network. Without them the add-on does nothing.
- `enabled` (default 1): `0` turns the access point off and keeps the name and password.
- `max_clients` (default 4): more clients take more of the camera's little free memory.
- `guard_kb` (default 2500): see *Memory guard*.
- `dhcp_server` (default: the gateway): where client DHCP requests go.

The file is the single source of truth: `repeaterd` rereads it every 5 s and turns the access point on or off to
match. No restart. The log is `/var/run/repeater/log` (RAM).

The web page and Home Assistant change the file through the webapp's server, `wsdvrip`:

- `GET /addon/wifi-repeater` returns the file.
- `PUT /addon/wifi-repeater` with `key=value` lines sets those keys and keeps the others.
- Both need `Authorization: Basic` with `admin:` and the Sofia hash of the admin password. `wsdvrip` checks it with
  a real login to the camera's own DVRIP server, so the camera's password protects it like everything else.
- Only add-ons that install `/usr/share/addon-conf/NAME` (it holds the file's path) can be reached this way.

## How it works ("route" mode)

- `hostapd` (part of the stock firmware) runs the access point on `p2p0`, the radio's spare interface, on the
  channel of the camera's own link (`eth2` or `eth3`, the interface of the default route). If the router changes
  channel, the access point follows.
- Clients send DHCP to `dhcpfwd`, which passes it to the router, so they get normal home addresses.
- `p2p0` has the camera's own address as a /32. With forwarding and proxy ARP on both sides, the camera answers
  ARP for its clients on the home side and for the home network on the client side, and routes between them.
  Each client gets a /32 route while it is associated (hostapd's client list + the ARP table); a client that
  leaves loses it at once, so it works again when it joins the home Wi-Fi directly.
- When a client joins, gratuitous ARPs tell the home network that its address is here now, and tell the client
  that the home hosts are behind the camera. Without them, devices keep sending to MACs that are no longer
  reachable that way, for a minute or more.
- `mdnsrelay` repeats mDNS between both sides:
  - Toward the clients it sends a unicast copy to each one, never multicast: the X2C-WR's Wi-Fi driver (atbm)
    hung the whole camera after a few "Multicast delivery timeout"s on multicast to a sleeping phone.
  - Android looks up `homeassistant.local` with a plain DNS query from a random port, which takes only a unicast
    answer to that port. The relay asks the home side from its own port, and sends the answer back to the client.
- One `reconcile()` every 5 s compares what is wanted (config, link, memory) with what runs and changes only what
  differs. It forks almost nothing: on the X2C-WR, with about 1 MB free, a shell monitor that ran `ps`, `awk` and
  `iw` every 2 s was enough to crash the camera within minutes.

The three small C helpers make one code path for every camera, whatever its firmware has:

| Helper | Does | Instead of |
|---|---|---|
| `wifictl freq` | the channel of the camera's link (wireless-extensions ioctl) | `iw` (the G4-WR has none); the R80X30-PQ's kernel has no wireless extensions, so there `repeaterd` falls back to its `iw` |
| `wifictl stations` | the associated clients (hostapd's control socket) | `iw` |
| `wifictl garp` | the gratuitous ARPs | busybox `arping`, which refuses addresses the camera does not own |
| `dhcpfwd` | the DHCP relay | busybox `dhcprelay` (the G4-WR has none) |

There is no NAT (the kernel has no netfilter). A true bridge would need the router to accept "4-address" frames
from a client, which home routers allow only for their own repeaters; routing with proxy ARP gives the same
result: one network.

Tested 2026-12-11 on the X2C-WR, the R80X30-PQ and the G4-WR, with a phone and a CareCam as clients: DHCP,
reachability both ways, `.local` names (X2C-WR), client leaving and joining another repeater.

## Memory guard

The X2C-WR has about 1 MB free with the camera running. The guard turns the access point off for 10 minutes
when free memory (MemFree + Cached) stays under `guard_kb` for 15 s, or when the kernel's unreclaimable memory
grows by more than 1 MB while it is on. It then turns back on by itself.

## Build

```sh
./build.sh FIRMWARE.bin telnet wifi-repeater [other add-ons]
```

`install.sh` builds `mdnsrelay` and adds `/usr/bin/repeaterd &` to the boot script.
