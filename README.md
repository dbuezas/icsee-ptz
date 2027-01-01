[!["Buy Me A Coffee"](https://www.buymeacoffee.com/assets/img/custom_images/orange_img.png)](https://www.buymeacoffee.com/dbuezas)

# ICSee PTZ control integration for Home Assistant

Home Assistant integration for ICSee/XMEye/DVR-IP/NetSurveillance/Sofia cameras.

- Live video (main and sub stream), played by Home Assistant's built-in go2rtc
- Motion alarm
- PTZ: move, zoom, presets
- Camera settings as entities: infrared / day-night mode, white light, frame rate, resolution, quality, image flip and colors, motion detection and tracking, volume, status LED, privacy mode and more
- Camera speaker as a media player (e.g. for text-to-speech)
- Security: cloud (P2P) access and status, cloud push, password reset options, camera accounts
- Finds cameras on your network by itself

Each camera only gets the entities it supports. Requires Home Assistant 2025.10 or newer.

## Custom firmware for some of these cameras

If you have one of these cameras, [`fw-addons/`](fw-addons) has add-ons for its firmware:

| Camera | Chip |
|---|---|
| X2C-WR | XM530 |
| R80X30-PQ | XM530 |
| G4-WR | Goke GK7202V300 |

The add-ons include a root shell (telnet), RTSP, ONVIF, MQTT events, a web app, a higher frame rate, the full sensor
view, digital zoom, faster Wi-Fi reconnection, a Wi-Fi repeater and night lights only while someone watches. You pick
the ones you want; one script builds the image and another flashes it over the network, with the camera's own upgrade
path. This integration works with or without them.

A wrong flash can brick a camera, so read [the add-ons README](fw-addons/README.md) first.
[`recovery-u-boot/`](recovery-u-boot) brings an X2C-WR back over its serial port.

## Wi-Fi setup without the app

The [Wi-Fi QR page](https://dbuezas.github.io/icsee-ptz/) makes the QR code that iCSee cameras scan to join your Wi-Fi,
so a camera can be set up without the iCSee app. The QR is made in your browser and nothing is sent anywhere.

## Waking battery cameras

Battery cameras sleep most of the time. With a redirect in your router, Home Assistant can wake them without the cloud:
see [Local wake-up](LOCAL-WAKEUP.md).

## Installation

### Option 1: HACS link

1. Click [![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=dbuezas&repository=icsee-ptz&category=integration)
2. Restart Home Assistant

### Option 2: HACS by hand

1. In [HACS](https://hacs.xyz/): `⋮` > `Custom repositories`
2. `Repository`: paste the URL of this repo; `Category`: Integration; click `Add`
3. Search for `icsee` and click `Download`
4. Restart Home Assistant

### Option 3: Manual copy

1. Copy the `custom_components/icsee_ptz` folder of this repo to `/config/custom_components` in your Home Assistant instance
2. Restart Home Assistant

## Configuration

Cameras on your network are found automatically and show up under
`Settings -> Devices & services -> Discovered`. You can also add one by hand.
You only need the camera password (the one set in the ICSee/XMEye app).
The 8-character hash of the password, which some cameras show in their ONVIF stream address, works too, together with
the username next to it. Such a login can't play DVRIP through go2rtc, only RTSP.

The port is usually 34567. Only change it if your camera uses a different one (e.g. behind port forwarding).

[![Open your Home Assistant instance and show an integration.](https://my.home-assistant.io/badges/integration.svg)](https://my.home-assistant.io/redirect/integration/?domain=icsee_ptz)

<img width="350" alt="image" src="https://github.com/dbuezas/icsee-ptz/assets/777196/1853de8a-85c1-4578-8932-11a0923d4dd8">

The options set the default PTZ step (speed), preset and channel, whether PTZ buttons are made for every channel,
the motion alarm filter (see *Motion alarm* in [Entities](#entities)), and the
[local wake-up](LOCAL-WAKEUP.md) of battery cameras.

## Usage

This integration creates a device per camera with a motion alarm, camera entities, PTZ buttons, settings, and three
actions: `icsee_ptz.move`, `icsee_ptz.synchronize_clock` and `icsee_ptz.force_frame`. The actions target the
camera's motion alarm entity.

### Motion alarm

Motion or human detection must be enabled on the camera. You can do that with the detection switches of this integration.
Then, you can use the motion alarm entity in your automations.

<img width="350" alt="image" src="https://github.com/dbuezas/icsee-ptz/assets/777196/06ef6fd4-e04c-4c06-83e1-724db6d65b05">

### Pan, tilt, zoom (PTZ)

`icsee_ptz.move`: move, zoom, and set / go to / clear presets.
Test it from [![Developer Tools / Services.](https://my.home-assistant.io/badges/developer_services.svg)](https://my.home-assistant.io/redirect/developer_services/).

<img width="350" alt="image" src="https://github.com/dbuezas/icsee-ptz/assets/777196/18941eed-c370-428d-b2fd-31db13a21bc7">

### Example automation

```yaml
alias: Notify camera motion alarm
trigger:
  - platform: state
    entity_id:
      - binary_sensor.front_camera_motion_alarm
    to: "on"
action:
  - service: notify.mobile_app_my_phone
    data:
      message: TTS
      data:
        tts_text: "Attention: motion detected at the front camera"
        ttl: 0
        priority: high
mode: single
```

### PTZ in the WebRTC card

<img src="https://github.com/dbuezas/icsee-ptz/assets/777196/36674140-11bf-438c-ba68-159a9d422158" width="350">

With the [WebRTC card](https://github.com/AlexxIT/WebRTC), its PTZ pad can call `icsee_ptz.move`. Each direction
sends its `Direction...` command on press and `Stop` on release:

```yaml
type: custom:webrtc-camera
url: front_camera_dvrip   # a stream of your go2rtc (see Video)
ptz:
  service: icsee_ptz.move
  data_home:
    entity_id: binary_sensor.front_camera_motion_alarm
    cmd: GotoPreset
    preset: 0
  data_left_start:
    entity_id: binary_sensor.front_camera_motion_alarm
    cmd: DirectionLeft
  data_left_end:
    entity_id: binary_sensor.front_camera_motion_alarm
    cmd: Stop
  # the same for right, up and down (DirectionRight, DirectionUp, DirectionDown)
```

## Video

Each camera gets a `camera.*_main_stream` and a `camera.*_sub_stream` entity. Home Assistant plays them through its
built-in go2rtc; you don't need to configure go2rtc. Snapshots come from the stream too. Live video starts muted: tap
the speaker icon in the camera's player to hear it.

The built-in go2rtc has no DVRIP support, so the video comes from the camera's RTSP server. If it is off, a repair
message tells you to turn on the camera's **RTSP server** switch, or to use a full go2rtc, which plays DVRIP and lets
RTSP stay off.

A full go2rtc (the go2rtc add-on, or [WebRTC Camera](https://github.com/AlexxIT/WebRTC) from HACS) is needed for:

- Cameras with no RTSP server at all (no **RTSP server** switch): their streams use DVRIP.
- Cameras with several lenses: over RTSP they send the first lens to every viewer as soon as two are open
  ([#79](https://github.com/dbuezas/icsee-ptz/issues/79)). Over DVRIP each lens shows its own picture. If only the
  first lens has sound (one microphone), the other lenses get its sound.
- Recordings with sound: with a full go2rtc, `camera.record` gets the stream with AAC sound from go2rtc, which needs
  its RTSP server on the default port 8554. Without it, recordings of RTSP cameras have no sound (Home Assistant's
  recorder drops the cameras' G.711 sound).

Point Home Assistant to it in `configuration.yaml`, then restart Home Assistant. Opening the address in a browser
should show the go2rtc page:

```yaml
go2rtc:
  url: http://localhost:1984   # localhost for the add-on; else the IP of the go2rtc host
```

Some recent firmware only answers encrypted DVRIP, which go2rtc can't play yet
([#77](https://github.com/dbuezas/icsee-ptz/issues/77)).

These streams also work in your own go2rtc:

```yaml
# go2rtc.yaml
streams:
  front_camera_dvrip:
    - dvrip://admin:CAMERA_PASSWORD@192.168.1.10:34567
  front_camera_dvrip_sub:
    - dvrip://admin:CAMERA_PASSWORD@192.168.1.10:34567?channel=0&subtype=1
  front_camera: # try this if the video is choppy or the audio is out of sync
    - ffmpeg:front_camera_dvrip#audio=copy#async#video=copy#async
```

## Entities

Entities only appear if the camera supports them.

| Entity | Type | What it does |
| --- | --- | --- |
| **Alarm and video** | | |
| Motion alarm | binary_sensor | On while the camera reports an alarm. Motion or human detection must be enabled on the camera, e.g. with the detection switches below. Also the target of the actions. Alarms shorter than the *minimum motion time* option (default 150 ms) are ignored, and the *motion stick time* option (default 0) keeps it on after the alarm stops. |
| Main stream / Sub stream | camera | Live video in high / low quality; snapshots come from the stream. Needs the RTSP server switch on, or a full go2rtc ([Video](#video)). |
| **PTZ** | | |
| PTZ up / down / left / right / stop | button | Move the camera. Speed = the Step option. |
| PTZ left up / left down / right up / right down | button | Move diagonally. |
| PTZ zoom in / PTZ zoom out | button | Zoom. |
| PTZ home go to / PTZ home set current position | button | Go to / save the preset from the options (default 0). |
| PTZ home clear | button | Delete that preset. |
| PTZ go to preset | select | Move to one of the positions saved on the camera. |
| Restart returns to last position | switch | After a restart the camera moves back to where it was. |
| **Lights and night vision** | | |
| Day/night mode | select | When the camera uses infrared (IR). **Auto**: IR at night. **Always color**: IR never turns on (dark at night). **Always black & white**: IR always on. Cameras with a white light also offer *White light on motion*, *Auto, full color with white light* and *Auto, infrared light*; on these, *Starlight infrared* replaces *Auto* and does not turn on the IR light. |
| White light | switch | Turn the white light on / off by hand (sets the white light mode to *Always on* / *Off*). |
| White light (manual) | switch | The camera's one-key white light switch (`OneKeyOpenWL`). |
| Night vision light | select | Battery cameras: infrared (black & white) or white light (color) at night. Set *Day/night mode* to *Auto*, otherwise it may have no effect. The picture takes 10-15 seconds to change. |
| White light mode | select | *Off*, *Always on*, *Auto* (at night), *Schedule*, *On motion*. On IR + white light cameras this is also the night vision mode: *Auto* = full color, *Off* = infrared. |
| White light brightness / White light motion duration / White light motion sensitivity | number/select | Brightness, and how long and how easily the light turns on in *On motion* mode. |
| Day/night switch sensitivity | number | 0-10. How early the camera switches to night mode. |
| Day/night switch | select | Force day or night mode, switch automatically, or use a schedule. |
| Night vision | switch | Main switch for the night lights (IR and white light). |
| Night vision enhancement | switch | Brighter night image. |
| Low light fill | switch | The app's "low light control": use the fill light in low light. |
| Light sensor threshold | number | 1-5. How dark it must get before the night lights turn on. |
| Starlight mode | switch | Brighter image in very low light: the sensor boosts its signal and exposes each frame longer. Keeps color longer, but adds grain, blurs movement and can lower the real frame rate. |
| IR filter reversed | switch | For cameras whose day/night filter works the wrong way round (pink image by day, grey by night). |
| IR filter switching | select | Whether the IR filter switches together with the IR light, or by itself. |
| **Video settings** | | |
| Main stream resolution / Sub stream resolution | select | Picture size, e.g. 1080P, 3M, 4M. |
| Main stream frame rate / Sub stream frame rate | number | The maximum follows the camera's encoding limit and the video standard (25 PAL / 30 NTSC). |
| Main stream quality / Sub stream quality | select | *Bad* ... *Best*. Higher = better picture, more data. |
| Main stream codec / Sub stream codec | select | H.264 / H.265. H.265 uses less data but not every player supports it. |
| Main stream smart encoding | select | H.264, H.264+ or H.265X (smarter compression, less data). When the main stream codec is H.265: H.265, H.265+ or H.265AI. |
| Main stream bitrate / Sub stream bitrate | number | Target data rate in kbit/s. |
| Main stream bitrate control / Sub stream bitrate control | select | *Constant* (steady data rate) or *Variable* (more data for busy scenes). |
| Main stream key frame interval / Sub stream key frame interval | number | Seconds between full frames. Lower = faster video start, more data. |
| Sub stream / Main stream audio / Sub stream audio | switch | Turn the sub stream, or the audio in a stream, off. |
| Video standard | sensor | PAL (up to 25 fps) or NTSC (up to 30 fps). |
| **Image** | | |
| Image flip / Image mirror | switch | For cameras mounted upside down or reversed. |
| Video time shown / Video name shown / Video logo shown | switch | Text and logo burned into the video. |
| Video time position / Video name position | select | The corner of the picture where the time / camera name is shown. |
| Video name text | text | The camera name shown on the video (see Video name shown). |
| Image brightness / Image contrast / Image saturation / Image hue | number | Picture colors, 0-100 % (default 50). |
| Image sharpness | number | 0-15. Higher = sharper, but more grain. |
| Image white balance | select | *Auto*, *Indoor* or *Outdoor*. |
| Image target brightness | number | 0-100 (factory 50). The brightness the auto exposure aims for. |
| Image backlight compensation | switch | Backlight compensation (`BLCMode`): for a subject in front of a bright background. |
| Image style | select | Three color and sharpness presets of the camera. |
| Image anti-flicker | switch | Removes flicker from lamps on 50/60 Hz power. |
| Image corridor mode | select | Turns the image to portrait, for long narrow views like hallways. |
| Image noise reduction (day) / Image noise reduction (night) | number | 0 = off, 1-5 = stronger filtering. More filtering gives a cleaner night image and fewer false motion alarms, but less detail. |
| Image stabilization / Image lens distortion correction | switch | Electronic stabilization; straightens the curved edges of wide lenses. |
| Slow shutter | switch | In low light the sensor halves its frame rate (e.g. 25 to 12.5 fps) to expose each frame longer. Off keeps the full frame rate, with a darker, noisier image in low light. The apps do not show it. |
| Gain (automatic) / Gain | switch/number | With automatic gain on, Gain is the maximum amplification; with it off, a fixed amplification. Less gain means less noise but a darker image. |
| Exposure sensitivity | number | How quickly the exposure reacts. The range is a best guess. |
| Exposure metering | select | Measure the brightness over the whole image or only the center. |
| Exposure time | sensor | The exposure time the camera uses right now. |
| Exposure time (maximum) | number | The longest exposure the camera uses in the dark. Shorter gives less motion blur, but a darker and noisier image. |
| Wide dynamic range / Wide dynamic range level | switch/number | Shows detail in bright and dark parts at the same time, e.g. a door with sunlight behind it; and its strength. |
| Anti-fog / Anti-fog level | switch/number | Adds contrast to hazy or foggy images. |
| Prevent overexposure | switch | Stops close, bright objects (e.g. a face lit by IR) from turning white. |
| **Detection** | | |
| Motion detection / Human detection / Vehicle detection | switch | Turn the camera's detection on / off. These trigger the motion alarm. |
| Motion sensitivity | number | 1 (low) - 6 (high). |
| Motion tracking / Motion tracking sensitivity / Motion tracking return time | switch/select/number | The camera turns to follow moving people, and returns to its start position after the set time. |
| Tamper detection / Video loss detection | switch | Alarm when the camera is covered / loses video. |
| Tamper detection sensitivity | number | 1 (low) - 6 (high). |
| Human detection sensitivity / Human detection box | select/switch | How easily people are detected / draw a box around them in the video. |
| Human detection targets | select | Detect people, vehicles or both. Only on cameras that can detect vehicles. |
| Motion push notification / Motion record / Motion snapshot / Motion beep | switch | What the camera itself does when it detects motion. |
| Motion warning light / Motion warning light duration | switch/number | Turn on the camera's light when it detects motion, and for how long. |
| Motion recording duration | number | How long the camera records after motion (needs an SD card). |
| Motion alarm hold time | number | How long an alarm stays active after the last motion. |
| Motion PIR detection / Motion PIR sensitivity | switch/number | For cameras with a PIR (body heat) sensor. The switch is for battery cameras. |
| SD card recording / SD card pre-recording / SD card file length | select/number | Record always, by the schedule set in the app, or never; seconds kept from before an event; minutes per video file. |
| **Audio** | | |
| Speaker | media_player | Play text-to-speech, sounds or internet radio (also .m3u / .pls playlists) on the camera speaker. |
| Speaker volume | number | Volume of the camera speaker (TTS, voice prompts, alarm sounds). |
| Microphone volume | number | Sensitivity of the camera microphone (the sound in the video). |
| Siren | siren | The camera's built-in alarm siren. |
| **Other** | | |
| Status LED / Voice prompts | switch | The LED and the spoken messages of the camera ("device connected", ...). |
| Privacy mode | switch | Blacks out the video. |
| Sleep schedule | switch | The camera's own sleep schedule (set times in the app). |
| Restart / Clock synchronize | button | Restart the camera / set its clock to the Home Assistant time. |
| Wake up | button | Battery cameras: wake the camera and connect to it. Only with the *Local wake-up* option, which needs a [redirect in your router](LOCAL-WAKEUP.md). |
| Refresh settings | button | Read every setting from the camera once (most settings are not polled). |
| Restart automatically / Restart automatically hour | select/number | Weekly or daily restart of the camera. |
| Restart when network is lost | switch | The camera restarts itself when the network is gone for a while. |
| Clock internet time (NTP) | switch | The camera sets its own clock from the internet. |
| Clock time format / Clock date format | select | How the time and date are shown on the video. |
| Clock daylight saving time | switch | The camera changes its clock by one hour. Turning it on uses the dates of the Home Assistant time zone. |
| Restarts (abnormal) | sensor | How often the camera restarted because its video stopped. |
| Restarts (network loss) | sensor | How often the camera restarted because the network was lost. |
| Battery | sensor | Charge of battery cameras, in percent. While the camera sleeps, this and *WiFi signal* keep their last value, and the `last_read` attribute says when it was read. |
| WiFi signal / SD card size / SD card free | sensor | WiFi strength; SD card sensors only appear when a card is inserted. |
| **Firmware add-ons** | | |
| Wi-Fi repeater / Wi-Fi repeater name / Wi-Fi repeater password | switch/text | On / off, network name and WPA2 password of the [Wi-Fi repeater add-on](fw-addons/shared/wifi-repeater/README.md). The password's state is a mask (`********`), never the password. |
| Lights only when watched | switch | On / off of the [lights-only-when-watched add-on](fw-addons/shared/lights-only-when-watched/README.md): at night the IR and white lights stay off while no one watches the video. On when the add-on is installed; a factory reset turns it off. |
| Local-only mode (blocks the internet) | switch | On / off of the [local-only add-on](fw-addons/shared/local-only/README.md): the camera's own programs cannot reach the internet (cloud, P2P, internet time); everything local keeps working. Off by default; a factory reset turns it off. While on, set the clock with *Clock synchronize*. |
| **Security** | | |
| RTSP server | switch | The camera's RTSP video server (port 554). Needed for the camera entities without a full go2rtc. |
| Cloud access (P2P) | switch | The XMEye/ICSee cloud connection that lets the apps reach the camera from anywhere. Turn it off if you only use it at home. |
| Cloud status | sensor | Whether the camera is connected to the XMEye/ICSee cloud right now. |
| Cloud push notifications | switch | Alarm messages to the phone app. |
| Cloud push notification interval | number | The minimum time between two alarm messages to the phone app. |
| Cloud block all servers / Cloud block P2P server / Cloud block relay server / Cloud block streaming server | switch | Meant to cut the camera off from the Xiongmai cloud servers. **These do nothing on these cameras:** the camera stores the setting and ignores it ([why](DVRIP-MANUAL.md#2-security-review-backdoors-phone-home-and-debug-paths)). To stay off the cloud, turn **Cloud access (P2P)** and **Cloud push notifications** off (those two do work), and block the camera in your router. |
| Cloud access server (DAS) | switch | Another cloud connection. **Also ignored on these cameras** (stored, never used); leave it off. |
| ONVIF password required | switch | Whether NVRs and other ONVIF clients must log in with the password. May need a camera restart. |
| UPnP port forwarding | switch | Lets the camera open ports on your router by itself. Usually best off. |
| UPnP router ports open | binary_sensor | On if UPnP has opened ports on your router. |
| Firmware updates online / Firmware updates install automatically | switch | Firmware updates from the cloud. New firmware can block this integration (see issue #65), so consider turning automatic installs off. |
| Telnet debug access | binary_sensor | On if a debug login (telnet) is open on the camera. |
| Linked to app account | binary_sensor | On if the camera is linked to an ICSee/XMEye account. |
| Password reset by security questions / Password reset email or phone set | binary_sensor | On if someone can reset the camera password with security answers / a code sent by email or phone. |
| Password reset by code | switch | Allow resetting the camera password with a code from the app (QR code). |
| Users / Logged in as | sensor | Number of camera accounts (names and groups in the `users` attribute) / the account this integration uses. |

The frame rate and resolution are checked against the camera's encoding limit before they are saved.

The add-on entities only appear on a camera with that add-on and the [`webapp`](fw-addons/shared/webapp/README.md)
add-on (on port 80), for an entry that logs in as `admin`. They are polled every minute. If the web app does not
answer at setup, the integration asks again every 5 minutes and adds the entities once it answers.

## Newer firmware (encrypted DVRIP)

Some recent firmware only answers the "encrypted" transport that the official apps use. The integration detects it
at login and switches to it by itself; cameras with the plain protocol are unaffected. It does not change or bypass
your camera password.

## Upgrading from 4.x

- Entity IDs stay the same.
- The "experimental entities" option is gone: all supported entities are created.
- The options of the day/night and white light selects changed names (e.g. `KeepOpen` -> `keep_open`).
  Update automations that use `select.select_option` with the old names.
- The `move`, `synchronize_clock` and `force_frame` actions still target the motion alarm entity.

How it works: [DEVELOPMENT.md](DEVELOPMENT.md).
