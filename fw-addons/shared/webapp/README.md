# webapp: a small web app for XM/Sofia cameras, on port 80

A replacement for the stock web UI, which needs an ActiveX/NPAPI plugin that no browser runs any more: live video,
PTZ joystick, digital zoom, settings and config backup, in any browser. The page speaks DVRIP itself, through
`wsdvrip`, a small WebSocket bridge on the camera, so it works on any XM/Sofia camera (tested on the X2C-WR, the
R80X30-PQ and the G4-WR).

## Use

Open `http://CAMERA/` (e.g. `http://192.168.1.10/`) and log in with the camera's user and password, the same as in the
iCSee app. The page keeps only the Sofia hash of the password (for the tab, or in the browser with "Remember me"),
never the password itself. "Add to Home Screen" opens it full screen, like an app.

The picture fills the window, with a toolbar under it. Settings open in a side panel (wide screens) or a bottom sheet
(phones).

- **Live view**, main or sub stream, H.264 or H.265. The picture appears in under half a second; the stats line shows
  the lag. Save JPEG, full screen. The stream stops while the tab is hidden. If the connection or the stream dies,
  the page reconnects by itself ("... reconnecting..."); a refused login signs out instead, so a changed password
  cannot lock the account.
- **Digital zoom** on the picture: wheel or pinch to zoom, drag to pan, double click (or double tap and drag) to zoom
  in or back out. Kept per camera.
- **PTZ joystick**, on cameras that report PTZ: a thumb in the picture's corner. The direction picks one of 8 moves,
  the distance from the center one of 4 speeds; releasing stops.

### Settings

Settings apply live, with no Save button. Each field shows saving, saved or failed; after a failure the section is
read again, so the form shows what the camera really has. A slider is sent 1 s after it is let go. Each tab shows only
what the camera reports.

| Tab | What it can change |
|---|---|
| Image | Flip, mirror, day/night mode (the modes this camera offers), anti-flicker, slow shutter, backlight compensation, white balance, target brightness, AE sensitivity, noise reduction (day, night). **White light** (cameras with a white light): mode, brightness. **Color**: brightness, contrast, saturation, hue, sharpness. |
| Video | Per stream: codec, resolution, FPS, bitrate control, quality, bitrate, I-frame interval, audio; the sub stream on / off. Options come from the camera's encode capabilities. |
| Overlay | Time and name on the picture, and the name. |
| PTZ | Only on PTZ cameras. Per camera, stored in the browser, all off by default: invert left/right, invert up/down, zoom buttons (press and hold; no camera reports zoom, so this is a switch; the X2C-WR's [`digital-zoom`](../../xm530/digital-zoom/README.md) add-on answers to them). |
| Device | Model, firmware, serial, total run time, camera time, the network in use (WiFi name, signal, addresses; never the WiFi key), ports. Set the time from the computer, reboot. Add-on panels, below. Configuration backup, below. |

Settings already seen stay in memory for the login (RAM only, nothing stored in the browser), so a tab shown again
starts from what the camera last said, with no "Loading...", and is read again from the camera at once.

**Add-on panels** (Device tab), only for the `admin` login and only when the firmware has the add-on:

- *Wi-Fi repeater* ([`wifi-repeater`](../wifi-repeater/README.md)): on / off, network name (up to 32 bytes) and
  password (8 to 63 bytes). The camera applies changes within 5 s.
- *Lights only when watched* ([`lights-only-when-watched`](../lights-only-when-watched/README.md)): on / off.
- *Light pins* (from `lights-only-when-watched` on the XM530 cameras, [`light-pins`](../../goke/light-pins/README.md)
  on the G4-WR): the infrared LEDs, the white LED and the IR-cut filter by hand, and the pins' state.

**Configuration backup** (Device tab): *Export* saves every config section, plus model, serial and firmware, in one
JSON file. **The file includes the WiFi key and other passwords.** *Import* shows which sections differ from the
camera now and applies the ones you pick, with the result per section. Network, WiFi and user sections are left out
unless "Include network, WiFi and user sections" is ticked. A file from another model gets a warning.

## Install

```sh
TELNET_PASS=... ../../build.sh FIRMWARE telnet webapp      # WEBAPP_PORT=... changes the port (default 80)
```

`wsdvrip` starts before the camera's main program, so it takes port 80 first. Move the camera's own web server to
port 81 once: set `HttpPort` in the `NetWork.NetCommon` config to 81 over DVRIP (any DVRIP client; in this repo:
`set_info("NetWork.NetCommon", ...)` of `custom_components/icsee_ptz/asyncio_dvrip.py`). Nothing is lost: the stock web
UI needs a plugin no browser runs. The X2C-WR has no web server of its own.

On the G4-WR, the page that `../../goke/build_web.sh` puts in the web partition always sends the browser to port 80,
whatever `WEBAPP_PORT` is.

`install.sh` rebuilds the page with `bun` when its sources are newer than `dist/index.htm`, builds `wsdvrip`, and puts
`/usr/bin/wsdvrip` (about 17 KB) and `/usr/share/webapp/index.htm` (66 KB, 26 KB gzip) into `/usr`.

## Limits

- Firmware that wants the encrypted DVRIP transport (newer XM firmware): the page shows a message. My three cameras
  speak plain DVRIP.
- iPhone: MSE only as `ManagedMediaSource` (iOS 17.1 and later), H.265 only where the device decodes it in hardware,
  no WebCodecs on a plain-http page, and no Fullscreen API (the picture fills the window instead).
- Do not read every config section one by one: about 110 `getconfig` reads in a row crashed the G4-WR's main program
  (the watchdog rebooted it). The page reads only the 18 config groups, one at a time.

## Build the page alone

```sh
bun install
bun run build                      # type check (strict TypeScript), then -> dist/index.htm
bun run dev                        # dev server; open http://localhost:5173/?ws=CAMERA
```

`?ws=HOST:PORT` points the page at a bridge on another host; by default it uses the host and port the page came from.
`?mse` forces the MSE player where WebCodecs exists (for testing).

## Files

| File | What |
|---|---|
| `src/dvrip.ts` | DVRIP client: 20-byte header + JSON, login, keepalive, replies matched to requests, media frames |
| `src/md5.ts` | MD5 and the Sofia password hash |
| `src/codec.ts`, `src/mp4.ts`, `src/sinks.ts` | Annex B parsing, codec strings, fMP4 muxer, WebCodecs and MSE players |
| `src/state.ts` | the one source of truth (`auth`), and the command connection derived from it |
| `src/digital-ptz.ts` | gesture zoom/pan, my module from AlexxIT/WebRTC, trimmed (see its header) |
| `src/Backup.tsx` | configuration export / import |
| `src/ui.tsx` | toast, form rows (`Check`, `Num`, `Pick`), `Button`, the live `Editor` of a config section, the per-login memory of what the camera said |
| `src/json.ts` | safe reads of the JSON the camera sends (its shape varies by model and firmware) |
| `src/Live.tsx`, `Ptz.tsx`, `Settings.tsx`, `Login.tsx`, `main.tsx` | the app |
| `wsdvrip.c` | the WebSocket-to-DVRIP bridge |
| `install.sh` | the add-on |

Solid.js, bundled by Vite into one self-contained `index.htm`. No images (inline SVG icons), no fonts. The home
screen manifest is a data URL made by the page itself (on iOS, which ignores SVG icons, the icon is a screenshot).

## Internals

### wsdvrip

Browsers cannot open raw TCP, so `wsdvrip` accepts WebSocket connections and forwards the binary frames 1:1 to
`127.0.0.1:34567` and back. It knows nothing about DVRIP: the page does the login, configs and video.

```sh
wsdvrip [PORT [PAGE]]     # default port 80
wsdvrip 80 /usr/share/webapp/index.htm
```

- A plain `GET` (no `Upgrade`) gets `PAGE`; without `PAGE` it answers 404.
- One process, no threads, `poll()`. Up to 4 connections (the page uses 2: commands and video); more get `503`.
- Minimal RFC 6455: handshake, masked client frames up to 16 KB, binary out, ping/pong, close. A viewer that stops
  reading for 10 s is dropped.
- No login of its own for the bridge: it only reaches what DVRIP already offers, and DVRIP asks for the password.
- Add-on settings API: `GET /addon/NAME` returns an add-on's config file, `PUT /addon/NAME` with `key=value` lines
  sets those keys. Both need HTTP Basic `admin:<Sofia hash of the admin password>`, checked with a real DVRIP login.
  Only add-ons that install `/usr/share/addon-conf/NAME` (it holds the file's path) are reachable. See the top of
  `wsdvrip.c`.
- About 60 KB RAM, under 1 % CPU.

Build:

```sh
arm-unknown-linux-musleabihf-gcc -static -Os -Wall -ffunction-sections -fdata-sections -Wl,--gc-sections \
  -o wsdvrip wsdvrip.c && arm-unknown-linux-musleabihf-strip wsdvrip
cc -O2 -o wsdvrip wsdvrip.c        # for the Mac (forwards to the Mac's own 127.0.0.1:34567)
```

### Video

- **Fast start.** The stream starts with `OPForceIframe` (msg 1562, in-band on the video connection), so the first
  picture does not wait for the next key frame. The players ask for one again when they have to skip ahead.
- **WebCodecs player** (`src/sinks.ts`), used where the browser offers it (https or localhost pages): `VideoDecoder`
  onto a canvas, each frame drawn as soon as it is decoded; skips to a key frame when more than 3 frames wait. Lag:
  frames waiting x frame time.
- **MSE player** (`src/mp4.ts`, `src/sinks.ts`), also on the plain-http page a camera serves: one fMP4 fragment per
  frame, appended at once; the codec string comes from the stream's SPS. For H.264 that cannot reorder (what my
  cameras send) the init segment gets a VUI `bitstream_restriction` with `max_num_reorder_frames = 0`; without it
  Chrome holds a full DPB (1.3 s at 12.5 fps). It chases the live edge: 1.1x while more than 0.5 s behind (until under
  0.25 s), 0.9x under 0.15 s, a jump only past 3 s. Old data is removed only up to a key frame the playhead has
  passed. Lag: buffered end minus playhead.
- **Format change mid-stream** (a key frame with other SPS/PPS, e.g. resolution or codec changed by another app):
  the same player is set up again (`reformat` in `src/sinks.ts`), never a new one. Each new player asks for a new
  hardware decoder, and a phone has very few (Chrome on Android hangs the tab).
- **Frame duration:** a running average of the real arrival interval, not the fps byte in the I-frame header (the
  R80X30-PQ says 25 and sends 12.5).
- **Self-healing:** the command connection and the live pipeline each have one wanted state (logged in while signed
  in; playing the chosen stream while visible) and are rebuilt when they die: the connection closes, no frame for
  3 s, the MSE playhead more than 5 s behind, or a decoder/MSE error. Retries back off 1, 2, 4 ... 10 s (reset by the
  first picture) and happen at once when the page becomes visible.

### Settings

- Each section (`Editor` in `src/ui.tsx`) keeps one wanted value and drives the camera toward it, one request at a
  time, always sending the latest value. A fresh read replaces the form only where no change is on its way.
- What the camera last said is kept per login in a `WeakMap` keyed by the login (`cached` / `remember` in
  `src/ui.tsx`); a new login starts empty.
- On the XM530 cameras the `Auth` field of `NetWork.Wifi` holds raw control characters that `JSON.parse` refuses; the
  DVRIP client drops control characters from every reply before parsing.
- The network shown: WiFi is the link in use if `WifiRouteInfo` says so, else if WiFi is enabled and has the address
  the page connected to; the wired address only when eth0 is up or WiFi is off.
- `DeviceRunTime` is Sofia's total run time in minutes over all boots, not the time since the last boot.
- Backup: Export reads each config group with one `getconfig` (one request returns all the group's sections); Import
  sends one `setconfig` per chosen section. Counters and status sections are left out of the comparison.

### PTZ

- Shown when the camera reports any PTZ flag in `SystemFunction.OtherFunction` (`SupportPTZDirectionControl`, the
  horizontal/vertical variants, `SupportPTZTour` or `SupportSetPTZPresetAttribute`). The R80X30-PQ has a motor but no
  `SupportPTZDirectionControl`.
- Speed bands are one table (`LEVELS` in `src/Ptz.tsx`), as fractions of the thumb's range, which starts at the 4 px
  needed for a stable angle: up to 0.30 Step 1, 0.55 Step 3, 0.80 Step 5, 1.0 Step 8. No dead zone. Hysteresis at each
  edge: 15 % of the narrower band. A thin ring marks each band's edge, drawn from the same table.
- One wanted state, at most one command per 100 ms; a stop at once on release, pointer cancel, window blur or hidden
  page.
- The camera keeps the speed of the first command of a move (`XmMotor.ko` `motor_cmd_parse` ignores a repeated
  direction with another `Step` until a stop), so a speed change in the same direction is sent as a stop plus a new
  start, at most every 300 ms. On the G4-WR, DVRIP `Step` goes through the `PELCOD` script (speed bytes kept only if
  1..63) and `libXmDvr.so` `pelco_parse` (speed byte / 7, at most 8) to the motor driver.
