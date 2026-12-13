# ONVIF PTZ add-on for the XM530 cameras

Lets an NVR find the camera by ONVIF and move its PTZ. Stock firmware has no ONVIF server.
Video is not served by this: ONVIF only hands the NVR an RTSP URL. On builds with no RTSP server of their own
(the X2C-WR), add the [`rtsp`](../rtsp/README.md) add-on, which serves the URL that `onvif.conf` points at.

It runs an ONVIF server on port 8080 (device, media, PTZ and events) and WS-Discovery, so the NVR finds the camera.

## Build

```sh
cd ../.. && TELNET_PASS=... ./build.sh <official_all.bin> telnet onvif      # -> out/<official>+telnet+onvif_all.bin
```

## Set up on the camera

- Video: the stream `url=` lines point at port 554. The X2C-WR build has no RTSP server, so build with the
  `rtsp` add-on too (`TELNET_PASS=... ./build.sh <all.bin> telnet onvif rtsp`); without it the NVR gets PTZ only.
- `onvif.conf` (in this folder, before the build): a template. `@PASS@` in the stream `url=` lines becomes the add-on password (empty when there is none). Set `width`/`height` to the real stream sizes.
- **Login:** see *Password* below. PTZ works with any iCSee password: the add-on logs in to the camera with the add-ons' own camera account ([`../../README.md`](../../README.md#the-add-ons-own-camera-account)).
- In the NVR, add the camera by ONVIF at `http://<camera-ip>:8080/onvif/device_service`.
- Discovery and events follow the camera's network: they move from the wired port to the WiFi once it is up.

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

How it works: [DEVELOPMENT.md](../../DEVELOPMENT.md#onvif).
