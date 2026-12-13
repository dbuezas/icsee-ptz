# Firmware add-ons for XM/Sofia (iCSee) WiFi cameras

Add-ons for the firmware of cheap Xiongmai WiFi PTZ cameras (the ones used with the iCSee app): a root shell, a web
app, RTSP, ONVIF, MQTT events, a higher frame rate, a Wi-Fi repeater and more. `build.sh` builds an image with the
add-ons you pick, and `flash_ota.py` flashes it over the network with the camera's own upgrade path.

## Supported cameras

| Camera | Chip | What `build.sh` takes | Details |
|---|---|---|---|
| X2C-WR (`XM530V200_X2C-WR`) | XM530 | the official firmware, `all.bin` | [`xm530/README.md`](xm530/README.md) |
| R80X30-PQ (`XM530_R80X30-PQ_8M`) | XM530 | the official firmware, `all.bin` | [`xm530/README.md`](xm530/README.md) |
| G4-WR (`IPC_GK7202V300_G4-WR_S38`) | Goke GK7202V300 | a dump of its `/usr` partition | [`goke/README.md`](goke/README.md) |

### Recommended add-ons per camera

The add-ons I run on my own cameras. `telnet` is for developers: a way back in if an add-on misbehaves.

| Camera | Add-ons |
|---|---|
| X2C-WR | `rtsp` `onvif` `mqtt-onvif-events` `full-sensor-view` `digital-zoom` `webapp` `full-frame-rate` `wifi-repeater` `lights-only-when-watched`, `telnet` (for devs) |
| R80X30-PQ | `faster-wifi-reconnection` `mqtt-onvif-events` `webapp` `full-frame-rate` `wifi-repeater` `lights-only-when-watched`, `telnet` (for devs) |
| G4-WR | `full-frame-rate` `webapp` `wifi-repeater` `light-pins`, `telnet` (for devs) |

On the XM530 cameras I also build with `REPLACE_VOICE=male` (male voice prompts, see [`xm530/voices/`](xm530/voices/README.md)).

**Read the chip's README before the first flash.** On the XM530 cameras, an add-on image only goes on a camera after
one complete flash of the matching official firmware; anything else can leave a camera in a reboot loop.

## Folders

| Folder | What is in it |
|---|---|
| `build.sh` | builds an image for any supported camera (it finds the chip from the file it is given) |
| `flash_ota.py` | flashes an image over DVRIP, the camera's own upgrade path (every camera) |
| [`shared/`](shared) | add-ons for every camera, and the C headers they share (`shared/common/`) |
| [`xm530/`](xm530/README.md) | add-ons and tools for the XM530 cameras only |
| [`goke/`](goke/README.md) | add-ons and tools for the Goke G4-WR only, and its no-flash SD card route |
| `out/`, `work/` | build output and scratch (not in git) |

## Build and flash

```sh
export TELNET_PASS=my-telnet-password      # the telnet add-on has no default password

# XM530: from the official firmware the camera got its complete flash from (xm530/README.md)
./build.sh official_20231008_all.bin telnet webapp full-sensor-view full-frame-rate
# Goke G4-WR: from a dump of its /usr partition (goke/README.md)
./build.sh mtd2_usr.bin telnet full-frame-rate webapp

# -> out/<firmware>+<add-ons>_all.bin. Flash it; do not cut the power until a minute after it prints DONE.
./flash_ota.py out/official_20231008+telnet+webapp+full-sensor-view+full-frame-rate_all.bin 192.168.1.10 --pass CAMERA_PASSWORD
```

`build.sh` also writes `out/<firmware>+<add-ons>.user`, the bare `/usr` image, for a flash over serial
([`recovery-u-boot/`](../recovery-u-boot/README.md)). `flash_ota.py` exits 0 once the camera acknowledged the last
packet (the camera then writes the image and reboots by itself), 1 on failure.

**Keep `telnet` in every image.** If an add-on misbehaves after a flash, telnet is the way back in.

To go back to stock: on the XM530 cameras, flash the official `all.bin`; on the G4-WR, the original `/usr` dump
packed with `goke/xmpack.py` ([`goke/README.md`](goke/README.md#flash-with-the-vendor-upgrader-from-the-sd-card-fallback)).

## Add-ons

| Add-on | Cameras | What it does |
|---|---|---|
| [`telnet`](shared/telnet/README.md) | all | Root shell over telnet, with its own password, and `xfer`, a file transfer through it. |
| [`webapp`](shared/webapp/README.md) | all | A web app on port 80: live video, PTZ joystick, digital zoom, settings, config backup. No plugin. |
| [`faster-wifi-reconnection`](xm530/faster-wifi-reconnection/README.md) | XM530 | Retries a WiFi join that gets no key message within 1 s, instead of waiting out `wpa_supplicant`'s timeouts and penalties; logs the joins. |
| [`onvif`](xm530/onvif/README.md) | XM530 | ONVIF server with PTZ, so an NVR can find and move the camera. |
| [`rtsp`](xm530/rtsp/README.md) | XM530 | RTSP server that relays the camera's own video and audio, for firmware that has none. |
| [`mqtt-onvif-events`](xm530/mqtt-onvif-events/README.md) | XM530 | Motion and person alarms to MQTT (with Home Assistant discovery) and to ONVIF events. |
| [`full-sensor-view`](xm530/full-sensor-view/README.md) | X2C-WR | The whole sensor instead of a 720p window scaled up: 720p with 3D noise reduction (default), or real 1080p. |
| [`digital-zoom`](xm530/digital-zoom/README.md) | X2C-WR | Live digital zoom up to 1.5x, done in the chip's scaler, driven by the PTZ zoom buttons of any app. |
| [`wifi-repeater`](shared/wifi-repeater/README.md) | all | The camera repeats its Wi-Fi as a second network, on the same LAN: clients get home addresses, `.local` names work. |
| [`full-frame-rate`](shared/full-frame-rate/README.md) | all | 25 fps instead of about 12 on the main stream; on the G4-WR also a real 1080P main stream size. |
| [`lights-only-when-watched`](shared/lights-only-when-watched/README.md) | X2C-WR, R80X30-PQ | At night the infrared and white lights stay off while no one watches the video and nothing is recorded to the SD card. |
| [`light-pins`](goke/light-pins/README.md) | G4-WR | The web app's light pins panel (the XM530 cameras get it from `lights-only-when-watched`): the IR-cut filter by hand. |

`build.sh` refuses the XM530 add-ons on the Goke. Most of them only speak DVRIP to the camera's main program, so they
may work there too, but they are untested on it.

Passwords:

- The camera's own DVRIP password (the one in the iCSee app): the web app, Home Assistant, the stock RTSP.
- `TELNET_PASS`: telnet only.
- `ADDONS_PASS` (optional): the `rtsp` and `onvif` add-ons. Without it they are open ([`xm530/rtsp/README.md`](xm530/rtsp/README.md#password-optional)).

### The add-ons' own camera account

The add-ons that talk to the camera's main program (`mqtt-onvif-events`, `rtsp`, `onvif`) log in to it over DVRIP as
the user `addons`. They do not use admin: once the admin password is changed, these firmwares keep the new one
only encrypted (`PasswordV2` in `/mnt/mtd/Config/Account1`), so the add-ons cannot read a login that works.

- The account is in the admin group, with a random login. Its login is in the account's own *Memo* field
  (`add-ons key XXXXXXXX`), where the add-ons read it. Only root on the camera reads that file, and over DVRIP only an
  admin sees the users.
- It stays when the admin password changes, and when a firmware is flashed.
- `flash_ota.py` makes it before each flash. For a camera that is already flashed: `./addons_account.py CAMERA_IP --pass ...`.
- After a factory reset the account is gone and admin has no password. Then the add-ons log in as admin and make
  the account themselves, before anybody sets a password in the app.
- Without the account, they still try admin (the right login while the admin password was never changed).

## Writing an add-on

An add-on is a folder with an `install.sh`, in `shared/` (every camera) or in a chip folder. `build.sh` sources it in
a subshell, from that folder, with:

- `CHIP`: `xm530` or `goke`
- `TREE`: the unpacked `/usr` to change; `WORK`: a scratch folder
- `CC`, `STRIP`: the static musl ARM toolchain; `COMMON`: `shared/common/` (DVRIP, Sofia login and PTZ helpers in C)
- `boot_line "CMD"`: adds `CMD` to the boot script that starts the camera's main program (XM530: `/usr/bin/app.sh`,
  before Sofia; Goke: `/usr/sbin/AppRun.sh`, before App)

## Toolchain (Mac, once)

```sh
brew tap messense/macos-cross-toolchains
brew install messense/macos-cross-toolchains/arm-unknown-linux-musleabihf
brew install squashfs        # mksquashfs / unsquashfs
```

The binaries are built **static** against musl, so they run on the cameras' uClibc systems without extra libraries.
For the XM530 cameras with a cramfs `/usr`, `mkcramfs` and `cramfsck` (prebuilt for macOS arm64) are in
[`../recovery-u-boot/bin/`](../recovery-u-boot/README.md). The `webapp` add-on needs [`bun`](https://bun.sh) to build
the page.
