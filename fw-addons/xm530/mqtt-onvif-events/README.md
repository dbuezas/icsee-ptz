# mqtt-onvif-events add-on: motion and person alarms to MQTT and ONVIF

`eventd` listens to Sofia's alarms and passes them on the moment they happen:

- **MQTT, with Home Assistant discovery.** The camera shows up in Home Assistant by itself, as a device with a
  *Person* sensor, a *Motion* sensor and a *Last person* picture. Nothing to install but MQTT.
- **ONVIF events.** With the [`onvif`](../onvif/README.md) add-on, an NVR (or Home Assistant's ONVIF integration) gets
  `tns1:VideoSource/MotionAlarm` and `tns1:RuleEngine/MyRuleDetector/PeopleDetect` events.

## MQTT setup

Write `/mnt/mtd/mqtt.conf` on the camera (over telnet). `/mnt/mtd` keeps it across reboots and reflashes:

```sh
cat > /mnt/mtd/mqtt.conf <<'EOF'
host=192.168.1.20
user=camera
pass=secret
name=X2C-WR
EOF
```

- `host`: the broker's IP. A DNS name works if the camera's DNS resolves it, but `.local` (mDNS) names do not.
- `port` (default 1883), `user`, `pass`: optional.
- `name`: the device name in Home Assistant. Default: `Camera` and the last 4 characters of the serial number.

Restart `eventd` (or the camera) after a change. Without the file, `eventd` only does ONVIF.

### Topics

`<sn>` is the camera's serial number (`SystemInfo.SerialNo`).

| Topic | Payload |
|---|---|
| `icsee/<sn>/status` | `online` / `offline` (MQTT last will), retained |
| `icsee/<sn>/person`, `icsee/<sn>/motion` | `ON` / `OFF`, retained |
| `icsee/<sn>/person/image` | JPEG of the last person, retained |
| `homeassistant/binary_sensor/xm_<sn>/{person,motion}/config` | discovery, retained |
| `homeassistant/image/xm_<sn>/last_person/config` | discovery, retained |

When Home Assistant restarts (`homeassistant/status` = `online`), `eventd` sends discovery and states again. The
device's *Visit* link opens the camera's web app (the [`webapp`](../../shared/webapp/README.md) add-on, port 80).

## Build

```sh
cd .. && TELNET_PASS=... ./build.sh <official_all.bin> telnet mqtt-onvif-events onvif
```

`install.sh` builds `eventd.c` and starts it from `app.sh`, before Sofia (it retries until Sofia answers).

## Limits

- About 100 KB of RAM.
- On the X2C-WR, Sofia sends only person alarms (no `VideoMotion`) while human detection is on, so *Motion* stays off
  there.

## Internals

- `eventd` subscribes to the local Sofia's alarms over DVRIP (message 1500; events arrive as 1504 `AlarmInfo`), with
  the add-ons' own camera account ([`../../README.md`](../../README.md#the-add-ons-own-camera-account)).
- The X2C-WR reports a person as a pulse: `appEventHumanDetectAlarm` Start and Stop in the same second. So an alarm
  stays on until 10 s after its last event. An event with a Start and no Stop yet stays on.
- One timestamp per alarm kind is the only state. `reconcile()` derives from it what MQTT and the ONVIF files must
  show, and changes only what differs. Every event, reconnection and one-second tick just calls it.
- ONVIF: while an alarm is on, the file `/tmp/onvif_notify_server/human_detection` (or `motion_alarm`) exists. The
  onvif add-on's `onvif_notify_server` watches that folder and sends the events. Without the onvif add-on the folder
  does not exist and `eventd` writes nothing there.
- On the first moment of each person alarm, `eventd` takes one snapshot (its own short DVRIP session) and publishes
  it as the *Last person* picture.
