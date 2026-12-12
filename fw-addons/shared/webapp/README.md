# webapp — a small modern web app for XM/Sofia cameras, on port 80

A replacement for the stock web UI, which needs an ActiveX/NPAPI plugin that no browser runs any more. Open
`http://CAMERA/` for live video, joystick PTZ, digital zoom, settings and config export/import. The page speaks
DVRIP itself, through `wsdvrip`, a small WebSocket bridge that runs on the camera, so it works on any XM/Sofia camera
(tested on the X2C-WR, the R80X30-PQ and the Goke G4-WR).

## The add-on

```sh
TELNET_PASS=... ../../build.sh FIRMWARE telnet webapp      # WEBAPP_PORT=... changes the port
```

`install.sh` rebuilds the page with `bun` when its sources are newer than `dist/index.htm`, builds `wsdvrip`, and puts
both into `/usr`: about 17 KB (`/usr/bin/wsdvrip`) plus the 66 KB page (`/usr/share/webapp/index.htm`, 26 KB gzip).
`wsdvrip` serves the page and its WebSocket on port 80 (`WEBAPP_PORT`). On the Goke, the page that `build_web.sh` puts
in the web partition always sends the browser to port 80, whatever `WEBAPP_PORT` is.

`wsdvrip` starts before Sofia (the Goke: `App`), so it takes port 80 first. Move the camera's own web server to
port 81 once: set `HttpPort` in the `NetWork.NetCommon` config to 81, over DVRIP (any DVRIP client; in this repo:
`set_info("NetWork.NetCommon", ...)` of `custom_components/icsee_ptz/asyncio_dvrip.py`). Nothing is lost: the stock web UI needs a browser plugin that no
browser runs any more. The X2C-WR's Sofia has no web server.

## The page

It behaves like an app, not a page: the layout fills the visible viewport exactly and never scrolls. The picture
takes the space that is left (scaled, `object-fit: contain`), with a compact toolbar under it; the settings open in
a side panel on wide or landscape screens and in a bottom sheet in portrait, and only that panel scrolls. Safe areas
(notch) are kept free, and the layout follows the visual viewport, so it also shrinks above an on-screen keyboard.
"Add to Home Screen" opens it full screen: the manifest is made by the page itself (a data URL with an inline SVG
icon; no extra file on the camera), plus the Apple meta tags. iOS ignores SVG icons, so there the icon is a
screenshot.

What it does:

- Login with the camera's user and password (the same as in the iCSee app; an eye button shows the password while
  typing). The page keeps only the Sofia hash of the password (sessionStorage, or
  localStorage with "Remember me"), never the password itself.
- Live view, main or sub stream: WebCodecs where the browser offers it (https or localhost pages), else Media Source
  Extensions, which also works on the plain-http page a camera serves. H.264 and H.265. If the browser cannot play
  the codec, the page says so (and that H.264 can be chosen under Video). Paused while the tab is hidden (the stream
  stops, which also spares the camera). Save JPEG, full screen (where a page cannot go full screen, as on the
  iPhone, the picture fills the window instead). The picture appears in 0.1-0.4 s. The stats line shows the lag.
  `?mse` in the page's URL forces the MSE player where WebCodecs exists (for testing). How the players work:
  [Internals](#internals).
- A format change mid-stream (a key frame with other SPS/PPS: resolution or codec changed from this page, another
  app or Home Assistant) sets the same player up again (`reformat` in `src/sinks.ts`: MSE gets a new init segment in
  the same SourceBuffer, after `changeType()` when the codec string changes; WebCodecs configures the same decoder).
  A new player each time asks for a new hardware decoder, and a phone has very few: Chrome on Android hung the whole
  tab after a few quick changes.
- Self-healing: the command connection and the live pipeline each have one wanted state (logged in while signed in;
  playing the chosen stream while visible) and are rebuilt when they die: the connection closes (wsdvrip restarted,
  the camera ended the session because a hidden tab's keepalive timers were throttled, a refused keepalive), no
  frame for 3 s, the MSE playhead more than 5 s behind, or a decoder/MSE error. Retries back off 1, 2, 4 ... 10 s
  (reset by the first picture) and happen at once when the page becomes visible; the picture says
  "... reconnecting...". A refused login is not retried (it signs out with the camera's message), so a changed
  password cannot lock the account.
- Digital zoom on the picture, with my `digital-ptz.ts` gestures (wheel or pinch to zoom, drag to pan, double click
  to zoom in or back out, double tap and drag on touch screens), also in full screen; kept per camera.
- PTZ, when the camera reports any PTZ flag in `SystemFunction.OtherFunction` (`SupportPTZDirectionControl`, the
  horizontal/vertical variants, `SupportPTZTour` or `SupportSetPTZPresetAttribute`; my XM530 R80X30-PQ has a motor
  but no `SupportPTZDirectionControl`): a thumb joystick, a semi-transparent overlay in
  the picture's corner (also in full screen; sized to the picture, bigger on touch screens). The angle picks one of
  the 8 DVRIP directions, the distance from the center one of 4 speeds. The bands are one table
  (`LEVELS` in `src/Ptz.tsx`), as fractions of the thumb's range, which starts at the 4 px needed for a stable
  angle: up to 0.30 Step 1 (the slowest the camera allows), 0.55 Step 3, 0.80 Step 5, 1.0 Step 8. There is no
  dead zone: any movement past the 4 px moves at Step 1, and releasing the thumb stops. The hysteresis at each edge
  is 15 % of the narrower band there. A thin ring marks each band's outer edge (drawn from the same table, so
  tuning it moves the rings); the thumb is 85 % opaque (`--thumb` in `src/style.css`), so they show faintly through it; while dragging the ring of
  the active band is brighter and thicker. A speed change in the same direction is sent as a stop plus a new start,
  at most every 300 ms ([Internals](#internals)). One wanted state, at most one command per 100 ms; a stop at once on release, pointer cancel, window blur or hidden page. The PTZ tab has per-camera options (localStorage, keyed by
  the serial number, all off by default): invert left/right, invert up/down, and zoom buttons (`ZoomTile` /
  `ZoomWide`, press and hold; no camera reports zoom, so this is a switch; the X2C-WR `digital-zoom` add-on answers to them).
- Settings apply live, no Save button: each section keeps one wanted value and drives the camera toward it, one
  request at a time, always sending the latest value (a slider 1 s after it is let go; while it is dragged only the
  number beside it moves). Each field shows saving,
  saved or failed; after a failure the section is read again, so the form shows what the camera really has.
  Built from what the camera reports: Image (`Camera.Param`: flip, mirror, day/night, anti-flicker,
  backlight, AE sensitivity, noise reduction), Video (`Simplify.Encode`: codec, resolution, FPS, CBR/VBR, quality,
  bitrate, I-frame interval, audio, sub stream on/off; options from `EncodeCapability`), Overlay (time and name on
  the picture, the name), Device (model, firmware, serial, total run time, camera time, network; set the time
  from the computer, reboot). The network shown is the one in use: on WiFi the SSID, signal (`WifiRouteInfo`), IP,
  mask and gateway (`NetWork.Wifi`; its key is never shown); the wired address only when eth0 is up or WiFi is off.
  Without `WifiRouteInfo`, WiFi counts as the link in use when it is enabled and has the address the page connected
  to. On the XM530 cameras the `Auth` field of `NetWork.Wifi` is binary junk with raw control characters, which
  `JSON.parse` refuses; the DVRIP client drops control characters from every reply before parsing.
  `DeviceRunTime` is Sofia's total run time in minutes over all boots, not the time since the last boot.
- Wi-Fi repeater (Device tab), only for the admin login and when the firmware has the `wifi-repeater` add-on
  (`GET /addon/wifi-repeater` answers 200): on/off, network name (up to 32 bytes) and password (8 to 63 bytes, same
  eye button as the login), through `wsdvrip`'s add-on settings API (`GET`/`PUT /addon/NAME`, see the top of
  `wsdvrip.c`) with the admin password hash the page keeps; the camera applies changes within 5 s.
- Configuration backup (Device tab), with plain DVRIP config commands, so it works across my cameras: Export reads
  each config group (`getconfig` of `General`, `Camera`, `AVEnc`, `NetWork`, ...: one request returns all the
  group's sections) and saves one JSON file with every section plus model, serial and firmware (108 sections,
  41 KB, 4 s on the G4-WR). The file includes the WiFi key and other passwords. Import shows which sections differ
  from the camera now (counters and status sections are left out) and applies the chosen ones, one `setconfig`
  each, with the result per section. Network, WiFi and user sections are off unless "Include network, WiFi and
  user sections" is ticked (with a warning). A file from another model gets a warning.

No images (the icons are inline SVG), no fonts. Solid.js, bundled by Vite into ONE self-contained `index.htm`:
66 KB raw (67,638 bytes), 26 KB gzip. `digital-ptz.ts` is minified and trimmed into the same file.

## Files

| File | What |
|---|---|
| `src/dvrip.ts` | DVRIP client: 20-byte header + JSON, login, keepalive, replies matched to requests, media frames |
| `src/md5.ts` | MD5 and the Sofia password hash |
| `src/codec.ts`, `src/mp4.ts`, `src/sinks.ts` | Annex B parsing, codec strings, fMP4 muxer, WebCodecs and MSE players |
| `src/state.ts` | the one source of truth (`auth`), and the command connection derived from it |
| `src/digital-ptz.ts` | gesture zoom/pan, my module from AlexxIT/WebRTC, trimmed (see its header) |
| `src/Backup.tsx` | configuration export / import |
| `src/ui.tsx` | toast, form rows (`Check`, `Num`, `Pick`), `Button`, the live `Editor` of a config section, icons |
| `src/json.ts` | safe reads of the JSON the camera sends (its shape varies by model and firmware) |
| `src/Live.tsx`, `Ptz.tsx`, `Settings.tsx`, `Login.tsx`, `main.tsx` | the app |
| `wsdvrip.c` | the WebSocket-to-DVRIP bridge (below) |
| `install.sh` | the add-on |

## Build the page alone

```sh
bun install
bun run build                      # type check (strict TypeScript), then -> dist/index.htm
bun run dev                        # dev server; open http://localhost:5173/?ws=CAMERA
```

`?ws=HOST:PORT` points the page at a bridge on another host; by default it uses the host and port the page came from.

## The bridge: wsdvrip

Browsers cannot open raw TCP, so a web page cannot talk to the DVRIP port (34567) by itself. `wsdvrip` accepts
WebSocket connections and forwards the binary frames 1:1 to `127.0.0.1:34567` and back. It knows nothing about
DVRIP: the page does the login, configs and video itself.

```sh
wsdvrip [PORT [PAGE]]     # default port 80
wsdvrip 80 /usr/share/webapp/index.htm
```

- A plain `GET` (no `Upgrade`) gets `PAGE`, so `http://CAMERA/` opens the page; without `PAGE` it answers 404.
- One process, no threads, `poll()`. Up to 4 connections (the page uses 2: commands and video). More get `503`.
- Minimal RFC 6455: handshake (SHA-1 + base64 in the file), masked client frames up to 16 KB, binary out, ping/pong,
  close. A viewer that stops reading for 10 s is dropped.
- No login of its own: it only reaches what DVRIP already offers on the network, and DVRIP asks for the password.
- 17 KB, about 60 KB RAM, under 1 % CPU, no frame loss.

### Build

```sh
arm-unknown-linux-musleabihf-gcc -static -Os -Wall -ffunction-sections -fdata-sections -Wl,--gc-sections \
  -o wsdvrip wsdvrip.c && arm-unknown-linux-musleabihf-strip wsdvrip
```

`cc -O2 -o wsdvrip wsdvrip.c` builds it for the Mac too (it then forwards to the Mac's own 127.0.0.1:34567).

## Limits

- Firmware that wants the encrypted DVRIP transport (AES, newer XM firmware): the page shows a message. My three
  cameras speak plain DVRIP.
- iPhone: MSE only as `ManagedMediaSource` (iOS 17.1 and later; the page uses it when present), H.265 only where the
  device decodes it in hardware; no WebCodecs on a plain-http page (it needs https), and no Fullscreen API for a page
  (the CSS full screen is used).
- Careful with config reads: while I compared every section of every group with its own `getconfig` (about 110
  reads in a row, all read-only), Sofia on the G4-WR died and the watchdog rebooted the camera about 3 minutes
  later. I don't know which read did it and did not try again. The page reads only the 18 groups, one at a time,
  which worked several times.

## Internals

- **Fast start.** The stream starts with `OPForceIframe` (msg 1562, in-band on the video connection), so the first
  picture does not wait for the next key frame (the R80X30-PQ's GOP is 10 s). The players ask for one again when they
  have to skip ahead.
- **WebCodecs player** (`src/sinks.ts`): `VideoDecoder` onto a canvas. It draws each frame as soon as it is decoded
  and skips to a key frame when more than 3 frames wait in the decoder. Lag: frames waiting x frame time.
- **MSE player** (`src/mp4.ts`, `src/sinks.ts`): one fragmented-MP4 fragment per frame, appended at once; the codec
  string comes from the stream's SPS. For H.264 that cannot reorder (Baseline/Main, `pic_order_cnt_type` 2, what my
  cameras send) the init segment gets a VUI `bitstream_restriction` with `max_num_reorder_frames = 0`; without it
  Chrome holds a full DPB, 1.3 s at 12.5 fps. It chases the live edge: 1.1x while more than 0.5 s behind (until under
  0.25 s), 0.9x under 0.15 s, a jump only past 3 s. Old data is removed only up to a key frame the playhead has
  passed. Lag: buffered end minus playhead.
- **Frame duration:** a running average of the real arrival interval, not the fps byte in the I-frame header (the
  R80X30-PQ says 25 and sends 12.5).
- **PTZ speed:** the camera keeps the speed of the first command of a move (`XmMotor.ko` `motor_cmd_parse` ignores a
  repeated direction with another `Step` until a stop), hence the stop plus new start. On the G4-WR, DVRIP `Step`
  goes through the `PELCOD` Squirrel script (speed bytes kept only if 1..63) and `libXmDvr.so` `pelco_parse` (speed
  byte / 7, at most 8) to the motor driver.
