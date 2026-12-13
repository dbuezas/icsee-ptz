# Developing the firmware add-ons

For users: [README.md](README.md). The Home Assistant integration has its own notes:
[../DEVELOPMENT.md](../DEVELOPMENT.md).

- [Toolchain](#toolchain) · [Writing an add-on](#writing-an-add-on) · [Shared C helpers](#shared-c-helpers) ·
  [The add-ons' camera account](#the-add-ons-camera-account)
- Chips: [xm530](#xm530) · [goke](#goke)
- Add-ons: [telnet](#telnet) · [webapp](#webapp) · [wifi-repeater](#wifi-repeater) ·
  [full-frame-rate](#full-frame-rate) · [lights-only-when-watched](#lights-only-when-watched) · [local-only](#local-only) ·
  [light-pins](#light-pins) · [telnet-sd](#telnet-sd) · [digital-zoom](#digital-zoom) ·
  [faster-wifi-reconnection](#faster-wifi-reconnection) · [full-sensor-view](#full-sensor-view) ·
  [mqtt-onvif-events](#mqtt-onvif-events) · [onvif](#onvif) · [rtsp](#rtsp) · [voices](#voices)
- [recovery-u-boot](#recovery-u-boot)

## Toolchain

On the Mac, once:

```sh
brew tap messense/macos-cross-toolchains
brew install messense/macos-cross-toolchains/arm-unknown-linux-musleabihf
brew install messense/macos-cross-toolchains/arm-unknown-linux-gnueabi   # only for the local-only add-on
brew install squashfs        # mksquashfs / unsquashfs
```

The binaries are built **static** against musl, so they run on the cameras' uClibc systems without extra libraries.
The one exception is the `local-only` add-on's preload library, built with the soft-float compiler (see
[local-only](#local-only)).
For the XM530 cameras with a cramfs `/usr`, `mkcramfs` and `cramfsck` (prebuilt for macOS arm64) are in
[`../recovery-u-boot/bin/`](../recovery-u-boot/README.md). The `webapp` add-on needs [`bun`](https://bun.sh) to build
the page.

## Writing an add-on

An add-on is a folder with an `install.sh`, in `shared/` (every camera) or in a chip folder. `build.sh` sources it in
a subshell, from that folder, with:

- `CHIP`: `xm530` or `goke`
- `TREE`: the unpacked `/usr` to change; `WORK`: a scratch folder
- `CC`, `STRIP`: the static musl ARM toolchain; `COMMON`: `shared/common/` (the [shared C helpers](#shared-c-helpers))
- `boot_line "CMD"`: adds `CMD` to the boot script that starts the camera's main program (XM530: `/usr/bin/app.sh`,
  before Sofia; Goke: `/usr/sbin/AppRun.sh`, before App)

An add-on with settings keeps them in a `key=value` file in `/mnt/mtd` (kept across reboots and reflashes) and
installs `/usr/share/addon-conf/NAME` holding that file's path. The web app and Home Assistant then read and write it
through `wsdvrip`'s [add-on settings API](#add-on-settings-api).

The XM530 add-ons stay in `xm530/` until they are tested on the Goke; then they move to `shared/`.

## Shared C helpers

`shared/common/`, header-only, used by the add-ons that talk to the local Sofia (`127.0.0.1:34567`):

- `sofia.h`: the Sofia password hash (`sofia_hash`), the stored hash of an account (`sofia_account_hash`, from
  `/mnt/mtd/Config/Account1`), the logins the add-ons try (`sofia_logins`, best first: the one that last worked, kept
  in `/var/sofia_ok_login`; the add-ons account; admin with the stored hash; admin with the add-ons password), and the
  add-on passwords (`/mnt/mtd/Config/NAME` wins over `/usr/NAME`). Needs `-lm`. `$ACCT_FILE` replaces the account file (tests).
- `dvrip.h`: a small DVRIP client: `dvrip_open` (connect and log in with `sofia_logins`), `dvrip_send`, `dvrip_recv`,
  `dvrip_call` (send and wait for the reply, skipping other messages such as alarms), `dvrip_ret`, `dvrip_close`.
  `%S` in `dvrip_fmt` becomes the session id. Same protocol as `custom_components/icsee_ptz/asyncio_dvrip.py`.

## The add-ons' camera account

Once the admin password is changed, these firmwares (X2C-WR 2023, R80X30-PQ 2022) keep the old hash in `Password`
and the new one only encrypted (`PasswordV2` in `/mnt/mtd/Config/Account1`), so no add-on can read a login that
works. `addons_account.py` (also run by `flash_ota.py` before each flash) makes a user `addons` in the admin group
over DVRIP, with a random password, and writes its login hash into the user's own *Memo*: `add-ons key XXXXXXXX`.
`sofia.h` reads it from there. Only root on the camera reads the account file, and over DVRIP only an admin sees the
users. After a factory reset (admin with no password) `eventd` (`mqtt-onvif-events`) logs in as admin and makes the
account again (`dvrip_open()` in `dvrip.h`); `rtspd` and `ptz_move` only use it.

## xm530

- `pack_ota.py` (called by `build.sh`) swaps only `user-x.cramfs.img` in the official `all.bin`, recomputes the XM
  `InstallDesc` CRC (XM's own algorithm, reversed from Sofia), and keeps every other member. With `--user-only` (the
  default of `build.sh`) the image's upgrade command burns only `user`.
- `make_room.sh` makes room in `/usr` (`KEEP_LANG`, `REPLACE_VOICE`, `CLEAN`; see the [README](xm530/README.md#making-room)).
  The stock `/usr` of the X2C-WR fills 4,512 of its 4,544 KB.

## goke

The G4-WR (`IPC_GK7202V300_G4-WR_S38`), Goke GK7202V300, ARM 32-bit; main program `App`.

- **The flash is locked.** The kernel lets anything write only the `mtd` (config) partition. Erasing `/usr` from a
  root shell fails with `XmSpiNor_verifyAndUnlock: <Invalid Password> <nor erase>`. The vendor upgrader
  `/bin/upgrader` (in romfs) unlocks it by itself; the DVRIP upgrade uses it too. In `file` mode it needs nothing from
  `/usr` (only romfs libraries, no video memory) and burns only the listed partitions.
- **The image format** is the XM all.bin: a zip with `InstallDesc` and one image per partition, each a 64-byte uImage
  header (load = flash start, entry = flash end) plus data. The upgrader refuses an `InstallDesc` without
  `SupportFlashType` holding this flash ID (`0x00204017`) and reboots without writing. `xmpack.py` builds it.
- **The stock SD upgrade does not work**: `XmServices_Mgr` copies `/usr/bin/upgrader`, which does not exist here
  (it is `/bin/upgrader`).
- **The watchdog** (HiSilicon WDT at 0x12030000, about 60 s, it resets on the second timeout) is fed by `App`. If `App`
  does not run, the camera resets after about 2 minutes. `devmem` can feed it: unlock `0x12030C00 = 0x1ACCE551`,
  reload `0x1203000C = 1`, lock `0x12030C00 = 0`.
- WiFi (`XmWlanDaemon`) and all kernel modules, the watchdog driver too, are in `/usr`. A broken `/usr` means no
  network, so the way back must work with no network: `guard.sh` on the SD card.
- `App`'s web server sends only about 16 KB of a file, too little for the web app page: hence the redirect page of
  `build_web.sh`.
- Partitions (`mtdparts=sfc:`): boot 0x0-0x40000, romfs -0x320000, usr -0x740000, web -0x780000, custom -0x7b0000,
  mtd -0x800000.

## telnet

`telnetd.c` is a small static server, started at boot before the camera's main program (XM530: from `app.sh`;
Goke: from `AppRun.sh`). It does **not** call `/bin/login`, because the camera's own one rejects the correct root
password (its `crypt()` does not reproduce the stored hash). With no password set it does not start. A wrong password
costs 2 seconds, three of them close the connection.

The camera's own telnet switch (DVRIP `OPTelnetControl`) does nothing: the stock firmware has no `telnetd` and no
telnet applet in busybox, and the R80X30-PQ answers `Ret 607` to a `get` of it.

`xfer` is part of the same binary (about 4 KB more, 1.4 KB compressed).

## webapp

### Build the page alone

```sh
cd shared/webapp
bun install
bun run build                      # type check (strict TypeScript), then -> dist/index.htm
bun run dev                        # dev server; open http://localhost:5173/?ws=CAMERA
```

`?ws=HOST:PORT` points the page at a bridge on another host; by default it uses the host and port the page came from.
`?mse` forces the MSE player where WebCodecs exists (for testing).

`install.sh` rebuilds the page with `bun` when its sources are newer than `dist/index.htm`, builds `wsdvrip`, and puts
`/usr/bin/wsdvrip` (about 17 KB) and `/usr/share/webapp/index.htm` (66 KB, 26 KB gzip) into `/usr`. Solid.js, bundled
by Vite into one self-contained `index.htm`; no images (inline SVG icons), no fonts. The home screen manifest is a
data URL made by the page itself (on iOS, which ignores SVG icons, the icon is a screenshot).

### Files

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

### wsdvrip

Browsers cannot open raw TCP, so `wsdvrip` accepts WebSocket connections and forwards the binary frames 1:1 to
`127.0.0.1:34567` and back. It knows nothing about DVRIP: the page does the login, configs and video.

```sh
wsdvrip [PORT [PAGE]]     # default port 80
wsdvrip 80 /usr/share/webapp/index.htm
```

- A plain `GET` (no `Upgrade`) gets `PAGE`; without `PAGE` it answers 404. `GET /addons`, `GET /ports` and
  `GET`/`PUT /addon/NAME` are handled too (below).
- One process, no threads, `poll()`. Up to 6 connections (two pages open use two each: commands and video; plus room
  for short HTTP requests from Home Assistant); more get `503`.
- Minimal RFC 6455: handshake, masked client frames up to 16 KB, binary out, ping/pong, close. A viewer that stops
  reading for 10 s is dropped.
- No login of its own for the bridge: it only reaches what DVRIP already offers, and DVRIP asks for the password.
- About 60 KB RAM, under 1 % CPU.

```sh
arm-unknown-linux-musleabihf-gcc -static -Os -Wall -ffunction-sections -fdata-sections -Wl,--gc-sections \
  -o wsdvrip wsdvrip.c && arm-unknown-linux-musleabihf-strip wsdvrip
cc -O2 -o wsdvrip wsdvrip.c        # for the Mac (forwards to the Mac's own 127.0.0.1:34567)
```

### Add-on settings API

- `GET /addon/NAME` returns an add-on's config file; `PUT /addon/NAME` with `key=value` lines sets those keys, keeps
  the others, and returns the whole new file. An empty value (`key=`) means the add-on's default, so a client can
  reset a key without deleting its line.
- Both need HTTP Basic `admin:<Sofia hash of the admin password>`. `wsdvrip` checks it with a real login to the
  camera's own DVRIP server, so only the admin login works (another user's hash would count as a failed admin login).
- Only add-ons that install `/usr/share/addon-conf/NAME` (it holds the file's path) are reachable. See the top of
  `wsdvrip.c`.

### Open ports API

`GET /ports` returns every port open to the network, as the camera's own kernel lists them, one `proto port program`
line per port (`tcp 554 rtspd`), TCP first then by port. `wsdvrip` reads the listening TCP sockets and the
unconnected UDP ones from `/proc/net/{tcp,tcp6,udp,udp6}` (skipping loopback), finds each socket's inode among the
`/proc/PID/fd/*` links (`socket:[INODE]`), and names it from `/proc/PID/comm` (`?` for a kernel socket with no
process). No login: it lists only port numbers and program names, no payload. The Device tab shows it grouped by
owner (`src/ports.ts`, the same file as in the CareCam page): the group title is always the add-on or app, from the
program name, and each row is always `program: use`, the use from the port number (or, for a program's random port,
from the program). Nothing is hidden: a port of an unknown program goes in the "Unknown" group, listed first, and a
port with no known use shows "unknown use".

### Video

- **Fast start.** The stream starts with `OPForceIframe` (msg 1562, in-band on the video connection), so the first
  picture does not wait for the next key frame. The players ask for one again when they have to skip ahead.
- **Sound** (`src/audio.ts`). The video connection also carries G.711 audio frames (`0x1FA`, codec byte `0x0E` =
  A-law, 8 kHz) when "Audio" is on for the stream; `monitor` passes them to `onSound`. The speaker button makes a
  `SoundPlayer` that decodes A-law and plays it with the Web Audio API, scheduling each frame 0.15 s ahead and
  resetting if it falls behind or too far ahead. Off at each page load: a browser starts audio only after a click.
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
  sends one `setconfig` per chosen section. Counters and status sections are left out of the comparison. Reading
  every section on its own (about 110 reads in a row) crashed the G4-WR's `App`, so the page reads only the 18 groups,
  one at a time.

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
- The zoom buttons send `ZoomTile` / `ZoomWide`.

## wifi-repeater

"Route" mode:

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
- One `reconcile()` every 5 s (`repeaterd.sh`) compares what is wanted (config, link, memory) with what runs and
  changes only what differs. It forks almost nothing: on the X2C-WR a shell monitor running `ps`, `awk` and `iw`
  every 2 s crashes the camera within minutes.
- No NAT (the kernel has no netfilter). A true bridge would need the router to accept "4-address" frames from a
  client, which home routers allow only for their own repeaters; routing with proxy ARP gives the same result.

Three small C helpers make one code path for every camera:

| Helper | Does | Instead of |
|---|---|---|
| `wifictl freq` | the channel of the camera's link (wireless-extensions ioctl) | `iw` (the G4-WR has none); the R80X30-PQ's kernel has no wireless extensions, so there `repeaterd` falls back to its `iw` |
| `wifictl stations` | the associated clients (hostapd's control socket) | `iw` |
| `wifictl garp` | the gratuitous ARPs | busybox `arping`, which refuses addresses the camera does not own |
| `dhcpfwd` | the DHCP relay | busybox `dhcprelay` (the G4-WR has none) |

`install.sh` stops if the firmware has no `hostapd`, builds `mdnsrelay`, `dhcpfwd` and `wifictl`, installs
`repeaterd` and adds `/usr/bin/repeaterd &` to the boot script.

## full-frame-rate

`install.sh` runs the fix for the camera's chip (`goke/` or `xm530/`), as `build.sh` found it from the firmware.

### XM530

The sensor and the encoder run at 25 fps, but the video input gives the main stream **one** frame buffer: while the
encoder reads it, the next frame has nowhere to go and is dropped. The fix gives it a second buffer and makes room
for it in the video memory. Each firmware has its own knob for it:

| | R80X30-PQ (2022 firmware) | X2C-WR (2023 firmware) |
|---|---|---|
| Video drivers | older (`xm530_vi.ko`) | newer (`vi`, `vb`) |
| Where the buffer count is set | the driver's `buffer` parameter (`/usr/lib/modules/loadxm530`: `VI_BUFF=1,1,1` → `2,2,1`, main and sub stream) | `Encode.json` `Vi.ViX` `"VbBlk": 1` → `2`, main and sub stream (Sofia's setting; this driver has no `buffer` parameter) |
| Room in the video memory | the main stream is captured straight at 720p (the same whole picture, scaled by the video input) instead of at 3M (2288x1288) and scaled later: two 720p buffers take less than one 3M buffer | 1 MB more video memory (`mem=21M`), set by `full-sensor-view` in its modes `720` and `crop720` |
| Measured (frames counted by the clock) | main 12.5 → 24.8 fps, sub ~19 → 25 | main 12.6 → 25 fps, sub 12.6 → 25 |

On the R80X30-PQ, 12 MB of video memory stay free afterwards (452 KB before).

`xm530/full-frame-rate.sh` holds every rule, for both cameras; `xm530/install.sh` only hooks it in:

- `loadxm530` (run by `rcS` before the app, on firmwares that have it) takes `VI_BUFF` from
  `full-frame-rate.sh vi_buff`: `2,2,1` on an R80X30-PQ with the stock `Encode.json`, else the stock `1,1,1`.
- `app.sh` runs `full-frame-rate.sh` just before Sofia, so after `full-sensor-view.sh`. It writes an edited copy of
  `Encode.json` (read-only custom partition) and mounts it over the real one, in RAM only, and only if every line it
  edits is exactly the stock one (on the X2C-WR: as `full-sensor-view.sh` left it). Log: `/var/full-frame-rate.log`.

### Goke

The G4-WR's product config, `/usr/jsons/GK7202V300_IPC_G4-WR_LIBXMCAP.json`, makes the main stream's encode mode force
the sensor to `"ispFrameRate": [12, 12]` (PAL, NTSC), while the same file lets the encoder go up to `"DstFpsMax":
{"3M": 20, "4M": 18}`. The main stream has one frame buffer (`VbParams` `MAX` `"VbCount": 1`) written in a wrap
(`"bOneBufWrap": 1`); the fix keeps it, so it needs no extra memory.

The files in `/usr/jsons` are obfuscated (`XMFV1001`): after the 8-byte header, byte k is rotated left by `(k+1) & 7`
bits. `libXmComm.so` `LibXmComm_Json_parseBuffer` undoes it, and also takes plain JSON, so the add-on writes plain JSON.

The sensor is 1920x1080 (`/proc/umap/isp`: `SnsW 1920 SnsH 1080`), so the stock 3M (2304x1296) and 4M (2560x1440)
main streams are that picture scaled up. The edited file raises `ispFrameRate` and adds 1080P (`CaptureSizes`,
`EncCapSizeSrcs`, `DstFpsMax`, `Main2SecondMappings`). `goke/make_sd.py` writes the same file for the SD card;
`full-frame-rate-sd.sh` bind-mounts it over the stock one in RAM.

## lights-only-when-watched

- **Watched:** Sofia says so itself. It writes `First Monitor Video` to its output when the first viewer starts a
  stream, and `None Monitor Video` when the last one leaves. That covers the main and the sub stream, over DVRIP and
  over Sofia's own RTSP server (checked on the X2C-WR and the R80X30-PQ). Snapshots and traffic do not count.
- **Recording:** the sectors written to an SD card (`/proc/diskstats`) went up; checked every 100 ms.

`install.sh` changes the `/usr/bin/Sofia` line of `app.sh` to `/usr/bin/lightsd -- /usr/bin/Sofia`. `lightsd`
starts Sofia with its output on a pseudo-terminal: on a pipe Sofia's text waits in a 4 KB buffer for minutes; on a
terminal each line comes out at once. `lightsd` passes every byte on unchanged to `dvrHelper` (which logs it to
`/var/sofia.log`), and Sofia's input (its console) stays `dvrHelper`'s, so nothing else changes. When Sofia ends,
`lightsd` gives the pins back and exits, and `app.sh` goes on as before. If `lightsd` dies, Sofia keeps running; only
its log stops until the next boot.

The lights are kept off from `idle_s` seconds after the last viewer left or the last SD write. A viewer turns them
on within 0.1 s of Sofia's message.

The camera's main program stays the single source of truth for the lights: it still decides day or night and
writes each light's on/off value. `lightsd` never changes that value. It only takes a lit pin away from the main
program (the pin becomes an input, so the light goes off) and gives it back (an output again, with the value the
main program last wrote). A white LED dimmed by PWM (on as `0x002`) is taken as `0x000`, a plain input the main
program never writes, and given back as `0x002`. It checks every 100 ms, so a light the main program turns on while
no one watches is off again within 0.1 s. On both XM530 cameras the `isp` program writes the light pins, and only
when day/night or the mode changes.

Light pins panel: the page writes one command to `/var/run/light-pins` (through `/addon/light-pins`; `cmd=ir_on`,
`ir_off`, `white_on`, `white_off`, `cut_night`, `cut_day`); `lightsd` runs it within 0.1 s and writes the pins' state
back without it.

The pins are in [`gpio.h`](shared/lights-only-when-watched/gpio.h), per board (the `Hardware` name in
`/mnt/custom/ProductDefinition`), or in `pins=` in the config file, which wins. On a board with no known pins
`lightsd` only keeps its log.

To find a light's pin on a new board: cover the lens until the lights come on, then read `/var/run/lightsd.log`.
It has every output pin that changed level and kept it for 2 s or more (`123 gpio 86 on`). The IR-cut filter's
pins only pulse for about 0.2 s and the PTZ motors' pins switch every few tens of ms, so they rarely show up.

On the G4-WR no output pin changes when the infrared comes on (only GPIO 57, the light sensor input), its two PWM
outputs do not drive the LEDs, and App's GPIO 16 (`IR_CTRL`) does not turn them off: they follow their own light
sensor in hardware.

## local-only

The cameras have no netfilter (no `iptables`, no firewall in the kernel) and no policy routing, and a route change
would also cut the [wifi-repeater](#wifi-repeater)'s clients, whose traffic the camera routes. So the add-on works
inside the camera's own programs instead: a preload library.

- `install.sh` adds one line to the boot script, before the main program starts. On the XM530 cameras it is
  `export LD_PRELOAD=/usr/lib/localonly.so`. The G4-WR's loader was built without the `LD_PRELOAD` variable and
  reads only `/etc/ld.so.preload`, on the read-only root, so the line copies `/etc` to `/var/etc` (RAM), adds that
  file and bind-mounts the copy over `/etc`, once (guarded). Nothing ever wrote to `/etc` there, and its links into
  `/mnt/mtd` stay links. Either way the main program (Sofia, App) and every dynamic program started after it load
  [`localonly.c`](shared/local-only/localonly.c) first, so its `connect()`, `sendto()` and `sendmsg()` replace the
  C library's. All the cameras' programs are dynamic, against uClibc 0.9.33.
- Each call to an address outside the local network (list in `localonly.c`) reads
  `/mnt/mtd/Config/local-only.conf` and fails with `ENETUNREACH` while the switch is on. Local calls never read the
  file. The file is the only state: no daemon, no cache, so a change applies to the next call.
- The library reads the file with the web app's and Home Assistant's rule: the last `enabled=` line wins, on unless
  it is `0`; no line, an empty or a missing file mean on. The boot line writes `enabled=0` when the file is missing
  (first boot, after a factory reset), so the switch starts off.
- IPv6: the XM530 and G4-WR kernels have none. The library still treats the camera's own global prefixes
  (`/proc/net/if_inet6`) as local, so it stays right on a kernel that has IPv6.
- A factory reset empties `/mnt/mtd/Config` (Sofia's reset paths delete everything in it, files and folders), so
  the switch goes off.
- The library uses no C library: it calls the kernel directly (`svc 0`) and takes `errno` from the camera's
  `__errno_location()`. So one 2.4 KB build fits every camera. It needs the soft-float EABI flags of the cameras'
  programs and a SysV hash table (`--hash-style=sysv`), since uClibc's loader does not read GNU hash tables.

Not covered: the C library's resolver calls the kernel without going through `sendto()`, so DNS questions still go
out (to the DNS servers in `/etc/resolv.conf`); static programs (only my own add-ons, which talk to the local
network only); connections opened before the switch.

Test it without flashing: copy a build made with `-DCONF='"/var/lo-test.conf"'` to `/var/lotest.so`, write
`enabled=1` to that file, then `LD_PRELOAD=/var/lotest.so ping -c1 1.1.1.1` answers `Network is unreachable` at
once, and a ping to the router still works. On the G4-WR, whose loader ignores `LD_PRELOAD`, bind-mount a copy of
`/etc` with an `ld.so.preload` naming the test build instead, and unmount it afterwards.

## light-pins

| Panel row | GPIO | What App does with it |
|---|---|---|
| IR-cut filter | 56 (night), 58 (day) | a 0.2 s pulse on one of them moves the filter: 56 takes it out (night), 58 puts it in (day) |
| (light sensor) | 57, input | read every 0.1 s; high = dark |

`lightpins` is a small static program (about 25 KB), started from `AppRun.sh` before App. Every 0.1 s it reads
`/var/run/light-pins` (in RAM; the web app reaches it through `/addon/light-pins`). The page writes one command into
it (`cmd=cut_night`, `cut_day`); `lightpins` runs it and writes the pins' state back without it:

```
cut_pins=56,58
cut=night|day|input|-
sensor_pin=57
sensor=high|low
```

`cut` is the last pulse sent from the panel (`-`: none yet). `input` means the pin is not an output, so
`lightpins` left it alone (App sets the pins up a few seconds after boot).

App writes these pins through `/dev/xm_gpio` (the `XmGpio.ko` driver), which gives each pin to one owner name.
`lightpins` does not ask the driver for the pins: it writes the GPIO registers through `/dev/mem`. On this chip
each pin's data register is its own address, so a write changes only that pin. `XmGpio.ko` keeps no copy of the
levels and runs no timer; when App writes a pin, the driver reads the register and changes it only if the level
differs. So a level set from the panel stays until App's next write to that pin. `lightpins` never changes a pin's
direction or its pin mux. The IR-cut pulse is App's own: the other pin low, this pin high for 0.2 s, then low.

Test without the web app, over telnet:

```sh
cat /var/run/light-pins
echo cmd=cut_night > /var/run/light-pins; sleep 1; cat /var/run/light-pins
```

## telnet-sd

At boot the camera's `rcS` runs, as root, any `/var/tmp/mmcblock0/xm_autorun.sh` found on the SD. `automount.sh` runs
`Default.sh` when the SD is hot-inserted (but only after one boot with the card in, since it gates on
`/var/tmp/completion`, touched only then). Both copy `telnetd` into RAM (`/var`) and start it on port 23, reading its
password from `telnet.pass` on the SD. Both also dump every flash partition to `dump/` on the SD, once (read only;
`dump/.done` marks it done).

`xm_autorun.sh` does more, because its presence makes `rcS` skip its own network start:

- it starts the WiFi (`XmWlanDaemon`) the way `rcS` would;
- before that, it runs `usrflash/guard.sh` if present (the [fallback flash](goke/README.md#flash-with-the-vendor-upgrader-from-the-sd-card-fallback));
- and `full-frame-rate/full-frame-rate-sd.sh` if present, before `App` starts.

## digital-zoom

- The daemon (`digital-zoom -d`, started at boot) watches the DVRIP requests that reach Sofia on port 34567, with a
  read-only packet socket and a kernel filter, so other traffic never wakes it. `ZoomTile` / `ZoomWide` zoom until
  the next PTZ command (the stop); a move that never gets its stop ends by itself after 20 s.
  `ZOOM_DEBUG=1 digital-zoom -d` prints every PTZ command it sees.
- **One truth:** `/var/digital-zoom` (RAM) holds the wanted zoom. The daemon puts the chip back to it every 0.5 s, so
  if Sofia ever rewrites the scaler, the zoom comes back.
- **Hands off elsewhere:** before every write it checks that the chip gets the whole sensor (1920x1088) and crops
  1280x720 for the main stream. Otherwise it writes nothing (`/var/digital-zoom.log` says so).
- It writes the VI registers through `/dev/mem`: chn 0 scaler at `0x34080004` (per axis: size-1 out and in, ratio,
  remainder, reciprocal and a flag, as `vi.ko`'s `vi_set_chn_attr` computes them) and crop at `0x34081000`.

## faster-wifi-reconnection

- The R80X30-PQ's `wpa_supplicant` v2.6 has no `-f` log file option, so a script takes the place of
  `/usr/sbin/wpa_supplicant` and the real program moves to `/usr/lib/faster-wifi-reconnection/wpa_supplicant`. Each
  start runs it with `-d -t` and appends its output to the log.
- `wpa_supplicant` 2.6 waits a fixed 10 s for the router's first key message after joining, then adds a growing
  penalty (10, 20, 30 s ...). `wpawatch.sh` sends `SIGHUP` (reload: drop the try, forget the penalty, scan and join
  again) when a join gets no key message within 1 s, or when the network is temp-disabled.
- It runs on a copy of its config in RAM (`/var/tmp/wpa.run.conf`, root only, as it holds the WiFi key); the
  channel limit is `scan_freq` in that copy.
- Only one copy ever runs. `wlandaemon` restarts `wpa_supplicant` on every WiFi retry and stops the old one by its
  command name, so the script starts the real program under the plain name `wpa_supplicant` (through `PATH`), with
  no shell of its own left around it. It also kills the copy it started before (the only ones ending in `-d -t`).

## full-sensor-view

- **The isp:** in mode `1080`, a copy patched in RAM is mounted over `/usr/bin/isp` at boot (`isp_nr_off`, from
  `isp_nr_off.c`). 9 instructions force the isp's own "memory saver" path, so it does not reserve its four `isp_nr_*`
  buffers (3.6 MB of MMZ) and keeps the noise reduction off. The tool checks every original instruction first;
  `build.sh` runs it on the image's isp too and stops on any difference.
- **The config**, at each boot (`full-sensor-view.sh`, before Sofia starts): copies `Encode.json` and `Isp.json` from
  the read-only custom partition to `/var/full-sensor-view/`, edits them, and mounts the copies over the originals
  (RAM only):

  | Setting | `crop720up1080` (stock) | `1080` | `720` | `crop720` |
  |---|---|---|---|---|
  | `Isp.json` `ResolutionSns` (sensor mode) | `"1M"` | `"2M"` | `"2M"` | `"1M"` |
  | `Encode.json` `Vi.CapWHXY` (capture) | `[1280, 720, 0, 0]` | `[1920, 1080, 0, 0]` | `[1920, 1080, 0, 0]` | `[1280, 720, 0, 0]` |
  | `Encode.json` main `CapSize`, `MaxSize` | `"1080P"` | `"1080P"` | `"720P"` | `"720P"` |
  | `Encode.json` main `CapSizeSrc` | `["1080P"]` | `["1080P", "720P"]` | `["720P"]` | `["720P"]` |
  | `Encode.json` `Mem` | `"1080P": [-1, 22]` | `"1080P": [-1, 21]` | `"720P": [-1, 21]` | `"720P": [-1, 21]` |
  | `Encode.json` `Vi.ViX` `VbBlk`, main and sub (set by `full-frame-rate`) | `1` | `1` | `2` | `2` |

  Mode `crop720up1080` mounts nothing; it only sets `mem=22M` back. It changes nothing unless the camera is an
  X2C-WR and every original line is exactly the stock one. Log: `/var/full-sensor-view.log`.
- **The memory split** (`mem=`) is a kernel boot argument. Sofia sets it from `Mem` and reboots, but its own reboot
  can hang the camera, so `full-sensor-view.sh` writes it first (`armbenv`) and reboots before Sofia starts. One try
  per value (`/mnt/mtd/full-sensor-view.memtry`): if it does not take, it goes on and leaves it to Sofia. `mem=18M` is
  too small: Linux runs out of memory and kills Sofia as soon as a client connects.
- **No live noise reduction switch:** the memory split is fixed when the kernel boots, the isp reserves the noise
  reduction buffers when it starts, and restarting the isp alone hangs the video.

## mqtt-onvif-events

- `eventd` subscribes to the local Sofia's alarms over DVRIP (message 1500; events arrive as 1504 `AlarmInfo`), with
  the [add-ons' camera account](#the-add-ons-camera-account). `install.sh` builds `eventd.c` and starts it from
  `app.sh`, before Sofia (it retries until Sofia answers).
- The X2C-WR reports a person as a pulse: `appEventHumanDetectAlarm` Start and Stop in the same second. So an alarm
  stays on until 10 s after its last event. An event with a Start and no Stop yet stays on.
- One timestamp per alarm kind is the only state. `reconcile()` derives from it what MQTT and the ONVIF files must
  show, and changes only what differs. Every event, reconnection and one-second tick just calls it.
- ONVIF: while an alarm is on, the file `/tmp/onvif_notify_server/human_detection` (or `motion_alarm`) exists. The
  onvif add-on's `onvif_notify_server` watches that folder and sends the events. Without the onvif add-on the folder
  does not exist and `eventd` writes nothing there.
- On the first moment of each person alarm, `eventd` takes one snapshot (its own short DVRIP session) and publishes
  it as the *Last person* picture.

## onvif

What it installs in `/usr/onvif`, started from `app.sh` before Sofia:

| File | Role |
|---|---|
| `onvif_simple_server` | [roleoroleo/onvif_simple_server](https://github.com/roleoroleo/onvif_simple_server) (pinned commit), run as a CGI. Device, media, PTZ and events services. |
| `onvif_notify_server` | Same project. Turns files in `/tmp/onvif_notify_server` into ONVIF events (PullPoint and Base Subscription). `mqtt-onvif-events` creates and deletes those files. |
| `wsd_simple_server` | WS-Discovery, so the NVR finds the camera. |
| `onvif_httpd` | Tiny HTTP server on port 8080 that runs the CGI (the camera's busybox has no httpd). |
| `ptz_move` | Turns each ONVIF PTZ call into a DVRIP command to Sofia, with the [add-ons' camera account](#the-add-ons-camera-account). |
| `onvif.conf` | Streams, events and PTZ commands; `@PASS@` in the stream `url=` lines becomes the add-on password. |

`install.sh` runs the folder's `build.sh` (one static ARM binary → `./out/onvif`, dependencies cached in `./work`).
The five programs are one 358 KB busybox-style binary, `/usr/onvif/onvif`: each name is a symlink to it, and
`onvif_multi.c` runs the program the symlink names. `start.sh` starts WS-Discovery and the event server on the
interface of the default route, and restarts them when that route moves (at boot it moves from the wired port to the
WiFi once DHCP is done).

## rtsp

- `rtspd` reads the camera's own video from Sofia over DVRIP (`127.0.0.1:34567`) with the
  [add-ons' camera account](#the-add-ons-camera-account), and serves it as RTSP. `install.sh` builds `rtspd.c` and
  starts it from `app.sh`, before Sofia.
- Audio: G.711 A-law at 8 kHz in the DVRIP stream (320-byte packets on the X2C-WR) is offered as `trackID=1`
  (`PCMA/8000`, payload type 8). `DESCRIBE` waits up to 1.5 s after the first key frame to see whether audio is there.
- A client that joins a running stream gets a key frame at once: `rtspd` sends DVRIP 1562 `OPForceIframe` on the video
  connection (about 0.1 s instead of the rest of the GOP).
- 72 KB binary (40 KB compressed), no library needed.

## voices

`make.py` makes the prompts, offline on the Mac. For each text: Kokoro speech, silence trimmed (50 ms kept), 150 Hz
high-pass (small speaker), 8 kHz resample, light compression, peak at -1 dBFS, then A-law. Change the wording in its
`TEXTS`.

```sh
cd xm530/voices
python3.13 -m venv venv && venv/bin/pip install kokoro-onnx piper-tts numpy scipy soundfile audioop-lts
# voices/: kokoro-v1.0.int8.onnx and voices-v1.0.bin from the thewh1teagle/kokoro-onnx GitHub releases
ORIG_MUSIC=<unpacked stock /usr/share/music> venv/bin/python make.py kokoro_af_heart kokoro_am_michael
```

It writes `out/<voice>/pcm/` (copy those into `female/` or `male/`), the decoded `.wav` files and a preview of all
prompts.

## recovery-u-boot

For the X2C-WR ([README](../recovery-u-boot/README.md)).

### Flash map (8 MB)

```
offset     size     mtd   content
0x000000   256K     0     u-boot            <- NEVER TOUCH
0x030000   (inside) -     u-boot env        <- NEVER TOUCH
0x040000   1536K    1     kernel (uImage)
0x1C0000   1280K    2     romfs  (cramfs, rootfs, root=/dev/mtdblock2)
0x300000   4544K    3     user   (cramfs, /usr: Sofia, libraries)
0x770000   256K     4     custom (cramfs, /mnt/custom: ProductDefinition, CustomConfig)
0x7B0000   320K     5     mtd    (WRITABLE jffs2, /mnt/mtd)  <- the device's own data: serial number,
                                   MAC, motor calibration, presets, Wi-Fi. Do not rewrite it.
```

- `bootargs`: `mem=22M console=ttyAMA0,115200 root=/dev/mtdblock2 rootfstype=cramfs mtdparts=xm_sfc:256K(boot),1536K(kernel),1280K(romfs),4544K(user),256K(custom),320K(mtd)`
- `bootcmd`: `sf probe 0;sf read 80007fc0 40000 180000;bootm 80007fc0`
- Camera: 8 MB SPI flash (`xm_sfc` controller), Linux kernel 3.10.103+.

### Fast transfers

u-boot has no command to send data over serial, and `md.b` (hex dump to the screen) is very slow. So a small ARM
program is loaded into RAM and started with `go`:

- `dump.S` / `dump.bin`: sends RAM over the UART in binary at 1.5 Mbaud. The whole 8 MB flash in about 56 s.
- `recv.S` / `recv.bin`: receives binary data at 1.5 Mbaud. About 8x faster than `loady`.
- UART: PL011 at `0x10030000`, 24 MHz clock. Safe RAM for code and data: `0x80008000`–`0x81A00000`
  (u-boot's stack is at `0x81B85F30`). `dump.bin` runs at `0x80F00000`, `recv.bin` at `0x80F01000`.
- The Mac changes its port speed with the `IOSSIOSPEED` ioctl at the same moment as the program, so these scripts
  are macOS-only.

To rebuild the programs (only after changing the `.S` files), with `brew install arm-linux-gnueabihf-binutils`:

```sh
for n in dump recv; do
  arm-linux-gnueabihf-as -o $n.o $n.S
  arm-linux-gnueabihf-ld -Ttext=0 -o $n.elf $n.o
  arm-linux-gnueabihf-objcopy -O binary $n.elf $n.bin
done
```

### Files

- `serlib.py`: serial port, log to `log.log` (watch it with `tail -f log.log`), and `ensure_uboot_wd()`
  (gets into u-boot, asks for a power cycle if it hangs).
- `fastdump.py` / `fastload.py`: fast transfers (download / upload) with `dump.bin` / `recv.bin`.
- `parts.py`: which part goes to which offset, and checks of the stock firmware's internal CRCs.
- `flash.py`: the safe flasher, with the address lock (`SAFE_LO=0x40000`, `SAFE_HI=0x7B0000`). Per part: upload to
  RAM and check the CRC, `sf erase` + `sf write`, read the flash back and check the CRC; it stops on any failure.
- `flash_user.py`: writes a `user` image (`out/*.user`, built by `build.sh`).
- `bin/`: `mkcramfs` and `cramfsck` built for macOS (arm64), to rebuild cramfs partitions.
