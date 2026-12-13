# ONVIF PTZ add-on for the XM530 cameras

Lets an NVR find the camera by ONVIF and move its PTZ. Stock firmware has no ONVIF server.
Video is not served by this: ONVIF only hands the NVR an RTSP URL. On builds with no RTSP server of their own
(the X2C-WR), add the [`rtsp`](../rtsp/README.md) add-on, which serves the URL that `onvif.conf` points at.

## What it installs (`/usr/onvif`, started from `app.sh` before Sofia)

| File | Role |
|---|---|
| `onvif_simple_server` | [roleoroleo/onvif_simple_server](https://github.com/roleoroleo/onvif_simple_server) (pinned commit), run as a CGI. Device, media, PTZ and events services. |
| `onvif_notify_server` | Same project. Turns files in `/tmp/onvif_notify_server` into ONVIF events (PullPoint and Base Subscription). The [mqtt-onvif-events add-on](../mqtt-onvif-events/README.md) creates and deletes those files. |
| `wsd_simple_server` | WS-Discovery, so the NVR finds the camera. |
| `onvif_httpd` | Tiny HTTP server on port 8080 that runs the CGI (the camera's busybox has no httpd). |
| `ptz_move` | Turns each ONVIF PTZ call into a DVRIP command to Sofia on `127.0.0.1:34567`. |
| `onvif.conf` | Streams, events and PTZ commands. |

## Build

```sh
cd ../.. && TELNET_PASS=... ./build.sh <official_all.bin> telnet onvif      # -> out/<official>+telnet+onvif_all.bin
```

`install.sh` runs this folder's `build.sh` (one static ARM binary → `./out/onvif`, dependencies cached in `./work`)
and installs it. The five programs above are one 358 KB busybox-style binary, `/usr/onvif/onvif`: each program
name is a symlink to it, and `onvif_multi.c` runs the program the symlink names.

## Set up on the camera

- Video: the stream `url=` lines point at port 554. The X2C-WR build has no RTSP server, so build with the
  `rtsp` add-on too (`TELNET_PASS=... ./build.sh <all.bin> telnet onvif rtsp`); without it the NVR gets PTZ only.
- `onvif.conf`: a template. `@PASS@` in the stream `url=` lines becomes the add-on password (empty when there is none). Set `width`/`height` to the real stream sizes.
- **Login:** see *Password* below. `ptz_move` logs in to Sofia with the add-ons' own camera account ([`../../README.md`](../../README.md#the-add-ons-own-camera-account)), so it works with any iCSee password.
- In the NVR, add the camera by ONVIF at `http://<camera-ip>:8080/onvif/device_service`.

`start.sh` starts WS-Discovery and the event server on the interface of the default route, and restarts them when
that route moves (at boot it moves from the wired port to the WiFi once DHCP is done).

## Limits

- About 180 KB of RAM (`onvif_httpd` and `wsd_simple_server`).
- Events (motion, person) need the [mqtt-onvif-events add-on](../mqtt-onvif-events/README.md); without it they answer
  but stay empty.
- No snapshot URL is given (`snapurl`): a client takes its pictures from the RTSP stream.
- Not implemented: `GetPresets`, `GetStatus`. Some NVRs need them.
- Not checked in a real NVR.

## Password (optional)

See the [`rtsp` add-on](../rtsp/README.md#password-optional): one optional password (`ADDONS_PASS`) covers both.
With it, ONVIF clients must use user `admin` and that password, and the stream URLs that ONVIF hands out carry it.
