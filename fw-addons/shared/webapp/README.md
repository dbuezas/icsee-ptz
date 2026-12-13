# webapp: a small web app for XM/Sofia cameras, on port 80

A replacement for the stock web UI, which needs an ActiveX/NPAPI plugin that no browser runs any more: live video,
PTZ joystick, digital zoom, settings and config backup, in any browser. The page speaks DVRIP itself, through
`wsdvrip`, a small WebSocket bridge on the camera, so it works on any XM/Sofia camera (tested on the X2C-WR, the
R80X30-PQ and the G4-WR).

## Use

Open `http://CAMERA_IP/` (e.g. `http://192.168.1.10/`) and log in with the camera's user and password, the same as in the
iCSee app. The page keeps only the Sofia hash of the password (for the tab, or in the browser with "Remember me"),
never the password itself. "Add to Home Screen" opens it full screen, like an app.

The picture fills the window, with a toolbar under it. Settings open in a side panel (wide screens) or a bottom sheet
(phones).

- **Live view**, main or sub stream, H.264 or H.265. The picture appears in under half a second; the stats line shows
  the lag. **Sound** (speaker button): the stream's audio, if "Audio" is on for the stream in the Video tab; off at
  each page load, because a browser plays sound only after a click. Save JPEG, full screen. The stream stops while the tab is hidden. If the connection or the stream dies,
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
| Audio | Speaker volume, microphone volume (the level of the sound in the video), voice prompts on / off. |
| Overlay | Time and name on the picture, and the name. |
| PTZ | Only on PTZ cameras. Per camera, stored in the browser, all off by default: invert left/right, invert up/down, zoom buttons (press and hold; no camera reports zoom, so this is a switch; the X2C-WR's [`digital-zoom`](../../xm530/digital-zoom/README.md) add-on answers to them). |
| Device | Model, firmware, serial, total run time, camera time, the network in use (WiFi name, signal, addresses; never the WiFi key). **Open ports**: every port open to the network, as the camera's own kernel lists them, with the program that opened each and, in brackets, what it is believed to be. Set the time from the computer, reboot. Add-on panels, below. Configuration backup, below. |

Settings already seen stay in memory for the login (RAM only, nothing stored in the browser), so a tab shown again
starts from what the camera last said, with no "Loading...", and is read again from the camera at once.

**Add-on panels** (Device tab), only for the `admin` login and only when the firmware has the add-on:

- *Wi-Fi repeater* ([`wifi-repeater`](../wifi-repeater/README.md)): on / off, network name (up to 32 bytes) and
  password (8 to 63 bytes). The camera applies changes within 5 s.
- *Lights only when watched* ([`lights-only-when-watched`](../lights-only-when-watched/README.md)): on / off.
- *Light pins* (from `lights-only-when-watched` on the XM530 cameras, [`light-pins`](../../goke/light-pins/README.md)
  on the G4-WR): the infrared LEDs, the white LED and the IR-cut filter by hand, and the pins' state.

**Configuration backup** (Device tab): *Export* saves every config section, plus model, serial and firmware, in one
JSON file. With the `admin` login it also saves the settings of the wifi-repeater, lights-only-when-watched and
local-only add-ons, as `addon:NAME` sections. **The file includes the WiFi key and other passwords.** *Import* shows
which sections differ from the camera now and applies the ones you pick, with the result per section. An add-on's
keys the file does not have go back to their default, so the add-on ends up as the file says. Sections the
camera does not have (an add-on its firmware lacks) are skipped. Network, WiFi and user sections, and the repeater's,
are left out unless "Include network, WiFi and user sections" is ticked. A file from another model gets a warning.

## Install

```sh
TELNET_PASS=... ../../build.sh FIRMWARE telnet webapp      # WEBAPP_PORT=... changes the port (default 80)
```

`wsdvrip` starts before the camera's main program, so it takes port 80 first. Move the camera's own web server to
port 81 once: set `HttpPort` in the `NetWork.NetCommon` config to 81 over DVRIP (any DVRIP client; in this repo:
`set_config("NetWork.NetCommon", ...)` of `custom_components/icsee_ptz/asyncio_dvrip.py`). Nothing is lost: the stock web
UI needs a plugin no browser runs. The X2C-WR has no web server of its own.

On the G4-WR, the page that `../../goke/build_web.sh` puts in the web partition always sends the browser to port 80,
whatever `WEBAPP_PORT` is.

## Limits

- Firmware that wants the encrypted DVRIP transport (newer XM firmware): the page shows a message. My three cameras
  speak plain DVRIP.
- iPhone: MSE only as `ManagedMediaSource` (iOS 17.1 and later), H.265 only where the device decodes it in hardware,
  no WebCodecs on a plain-http page, and no Fullscreen API (the picture fills the window instead).
- Do not read every config section one by one with another DVRIP tool: about 110 reads in a row crashed the G4-WR's
  main program (the watchdog rebooted it). The page's backup reads only the 18 config groups, one at a time.

How it works, building the page alone, and the add-on settings API: [DEVELOPMENT.md](../../DEVELOPMENT.md#webapp).
