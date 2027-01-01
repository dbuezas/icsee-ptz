# Developing the Home Assistant integration

For users: [README.md](README.md). The firmware add-ons have their own developer notes:
[fw-addons/DEVELOPMENT.md](fw-addons/DEVELOPMENT.md).

## Tests and lint

Home Assistant needs Python 3.13, so the tests run in a Python 3.13 venv (`.venv313`, not in git):

```sh
python3.13 -m venv .venv313
.venv313/bin/pip install pytest-homeassistant-custom-component black \
  getmac==0.9.5 ha-ffmpeg PyTurboJPEG     # deps the test harness does not pull in (PyTurboJPEG needs jpeg-turbo)
.venv313/bin/python -m pytest -q
.venv313/bin/python -m black --check custom_components tests
```

The tests (`tests/`) run against `FakeDevice` in `tests/conftest.py`, a fake camera built from real, redacted camera
answers in `tests/fixtures/*.json`. They also fake the add-ons' HTTP config files.

CI (`.github/workflows/`): `lint.yaml` runs black only (`pyproject.toml`: line length 88). `hassfest.yaml` and
`hacs.yaml` validate the integration. `release.yaml` attaches the zip HACS installs to a release (the tag must match
the version in `manifest.json`). `wifi-qr.yaml` publishes [`wifi-qr/`](wifi-qr/README.md) to GitHub Pages.

Before shipping, import every module for real (a Home Assistant start, or the tests): compile checks and hassfest miss
load-time errors.

## Code layout (`custom_components/icsee_ptz/`)

| Module | What |
|---|---|
| `__init__.py` | Entry setup: connects the device, first refresh, probes the add-ons, the actions (`move`, `synchronize_clock`, `force_frame`) |
| `asyncio_dvrip.py` | DVRIP client (`DVRIPCam`): packets, login, Sofia hash, encrypted transport, configs, users, PTZ, media |
| `device.py` | `ICSeeDevice`: keeps a command, an alarm and a PTZ connection alive; reconnects; login errors |
| `wakeup.py`, `wake_protocol.py` | Server on TCP 6612 that wakes sleeping battery cameras; runs while a camera has the option on ([protocol](LOCAL-WAKEUP.md#protocol)) |
| `coordinator.py` | `ICSeeCoordinator`: the list of configs (`CONFIGS`), abilities read once, polling, `async_update_config` |
| `entity.py` | Base entities, `ICSeeConfigEntityDescription` (one config field), `config_entities()` |
| `addon.py` | Firmware add-ons with settings, over the web app's `/addon/NAME` HTTP API |
| `config_flow.py` | Discovery pick, manual entry, reauth, reconfigure, options |
| `discovery.py` | Finds cameras with a UDP broadcast on port 34569, like go2rtc |
| `encode.py` | Resolution names and sizes, FPS limits, the encode power budget |
| `camera.py` | Main / sub stream cameras through go2rtc (RTSP, or DVRIP with a full go2rtc); repair issues |
| `media_player.py` | The camera speaker: ffmpeg converts the audio, which is sent as talk audio |
| `binary_sensor.py`, `button.py`, `number.py`, `select.py`, `sensor.py`, `siren.py`, `switch.py`, `text.py` | Entities per platform |
| `diagnostics.py` | Diagnostics download, passwords and identifiers hidden |
| `const.py` | Domain, option names, poll interval (5 min) |
| `strings.json`, `translations/en.json` | All user-facing names: entity names, options, errors, repair issues |

## DVRIP

DVRIP (port 34567) is TCP: a 20-byte header (`0xFF`, version, session id, sequence number, message id, body length;
`struct` format `BB2xII2xHI`) and a JSON body ending in `\n\0`. The login sends the Sofia hash of the password
(`sofia_hash`: MD5, then one of 62 characters per pair of bytes, 8 in all), not the password. If the user enters that
hash instead of the password, the config flow notices it and stores `password_is_hash`. The camera answers `Ret` codes:
100 OK, 603 saved but applies after a reboot (`RET_NEEDS_REBOOT`), 103 / 607 not supported, 106 / 203 wrong login.

Every config option and command, what each one really does (from the firmware, not the names), and a security
review of the cameras' phone-home and debug paths: [`DVRIP-MANUAL.md`](DVRIP-MANUAL.md).

`ICSeeDevice` keeps three connections: commands (polls and writes), alarms (the camera pushes them after a subscribe),
and PTZ (connected on first use, so a move never waits behind a poll). One login at a time: some firmware answers
`Ret 105` to the second of two logins that arrive together.

### Encrypted transport

Newer XM firmware logs a plain client in, but sends empty replies until the transport is encrypted. Only when a plain
request after the login gets an empty body, `_negotiate_encryption` sends message 1413 (the negotiation claims a video
stream on the connection, and plain cameras then refuse talk audio); a camera that wants encryption answers
(1414) with `NotEncryptMsgID`, the message ids that stay plain. From then on every other message body is
AES-128-CBC with the fixed key and zero IV the official apps ship, base64 with a trailing NUL, and header version 1.
It is not a secret per camera and does not replace the password login. Plain cameras never answer with
`NotEncryptMsgID`, so nothing changes for them.

## How entities are declared

Most entities are one field of one camera config, declared as a description, not a class:

```python
ICSeeSwitchEntityDescription(
    key="anti_flicker",                 # unique id part, and translation_key
    translation_key="anti_flicker",     # name in strings.json / translations/en.json
    config="Camera.Param",              # a config in coordinator.CONFIGS
    path=("RejectFlicker",),            # the field inside the channel's config
    on_value="0x00000001", off_value="0x00000000",
    ability=None,                       # e.g. "SystemFunction.OtherFunction.SupportCameraWhiteLight"
    entity_category=EntityCategory.CONFIG,
)
```

- `config_entities()` makes an entity only if the ability (if any) is set, the config answered, and the field exists
  (and `exists_fn`, if any, agrees). Per-channel configs get one entity per channel.
- Numbers have `to_value` / `to_raw` for packed or hex fields; selects have a `value_map` from camera values to
  option keys. Helpers in each platform (`_param`, `_param_ex`, `_alarm`, `_event`, `_color`) cover the common shapes.
- A new config goes into `CONFIGS` with its `ConfigSpec`: per channel or not, read command (1042 config, 1020 status,
  1472 users), and `live` if it changes on its own.
- Every new entity needs its name in `strings.json` and `translations/en.json`, and a row in the README's entity table.

Polling: at setup the coordinator tries every config and keeps the ones that answer; then every 5 minutes it reads
only the `live` ones (and configs that have not answered yet, a few times). The *Refresh settings* button reads them
all again.

Writing (`async_update_config`): read the config fresh, change the fields, write it, read it back. `Ret 603` raises
a "needs a restart" repair issue; a write the camera says OK to but does not apply raises an error.

Add-on entities (`addon.py`): an `AddonCoordinator` per add-on polls `GET http://CAMERA/addon/NAME` every minute
(HTTP Basic `admin:<Sofia hash>`), and writes with `PUT` (`key=value` lines). The add-on is probed at setup, only
for an entry that logs in as `admin`; if the web app does not answer, it probes again every 5 minutes and reloads
the entry once the add-on is found.
