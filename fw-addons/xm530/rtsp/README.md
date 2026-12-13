# RTSP add-on for the XM530 cameras

Some XM530 builds (the X2C-WR `V5.00.R02.000807AF`) have no RTSP server: port 554 is closed and
`NetWork.RTSP` answers `Ret 607`. This add-on adds one. `rtspd` reads the camera's own video from Sofia
over DVRIP (`127.0.0.1:34567`, the stream the iCSee app and Home Assistant already use) and serves it as RTSP.

- Video: H.264 or H.265, whatever the camera is set to (the X2C-WR sends H.265).
- Audio: if the camera's stream carries G.711 A-law at 8 kHz (this camera's does, 320-byte packets), the SDP also offers it
  as `trackID=1` (`PCMA/8000`, payload type 8), over TCP or UDP like the video. Other audio formats are ignored. `DESCRIBE`
  waits up to 1.5 s after the first key frame to see whether audio is there.
- RTP over TCP (interleaved on the RTSP connection) or over UDP (server ports 5004 and 5005); the client picks one in
  `SETUP`. A UDP client that goes silent for 90 s (no request, no RTCP) is dropped.
- Same URL shape as the stock cameras:
  `rtsp://<ip>:554/user=<user>&password=<pass>&channel=1&stream=0.sdp?real_stream` (`stream=1` = sub stream).
- Login: open by default; see *Password* below. Towards Sofia, `rtspd` logs in with the add-ons' own camera account ([`../../README.md`](../../README.md#the-add-ons-own-camera-account)).
- The DVRIP stream opens on the first PLAY and closes 10 s after the last client leaves, so it costs nothing when
  nobody watches. Several clients share one stream. Up to 6 clients.
- A client that joins a stream already running (a 2nd viewer, or the same one reopening within those 10 s) gets a
  key frame at once: `rtspd` sends DVRIP 1562 `OPForceIframe` to Sofia on the video connection. Measured on the X2C-WR:
  first key frame after about 0.1 s, instead of 0.9-2 s (the rest of the GOP).
- 72 KB binary (40 KB compressed), no library needed. About 210 KB of RAM while streaming.

## Build

```sh
cd .. && TELNET_PASS=... ./build.sh <official_all.bin> telnet rtsp          # add onvif too if you want the NVR to find it
```

`install.sh` builds `rtspd.c` and starts it from `app.sh`, before Sofia.

## Limits

Not checked in a real NVR. If one refuses the stream, the first suspect is H.265 support.

Not implemented: multicast, Digest/Basic auth (only the user/password in the URL), restarting `rtspd` if it dies.

## Password (optional)

By default RTSP and ONVIF are **open**: nobody is asked for anything. To protect them, give them a password. It is
its own password, user `admin`, and has nothing to do with the iCSee password (they never have to match).
With a password, the URL needs `user=admin&password=<it>`; without one, any `user=` and `password=` are accepted.

- In the image: `TELNET_PASS=... ADDONS_PASS=mypassword ./build.sh OFFICIAL_all.bin telnet onvif rtsp` writes `/usr/addons.pass`.
- By hand, over telnet: `echo mypassword > /mnt/mtd/addons.pass`. This file wins over the one in the image, and it
  survives a reboot. An empty file (`: > /mnt/mtd/addons.pass`) makes the add-ons open again. Changes apply at once
  for ONVIF, and for RTSP on the next connection.

