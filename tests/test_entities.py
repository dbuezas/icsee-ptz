"""Entities created from the fake Garten camera, and writing settings."""

from __future__ import annotations

import asyncio
import re
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

import aiohttp
import pytest

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed_exact,
)

from custom_components.icsee_ptz.switch import dst_period
from custom_components.icsee_ptz.addon import (
    format_conf,
    is_enabled,
    parse_conf,
)

from .conftest import SERIAL


async def test_legacy_unique_ids_kept(hass: HomeAssistant, setup_integration) -> None:
    """Entity IDs of 4.x users must keep working."""
    registry = er.async_get(hass)
    for platform, unique_id in [
        ("binary_sensor", f"{SERIAL}_alarm_0"),
        ("switch", f"{SERIAL}_MotionDetect_0"),
        ("switch", f"{SERIAL}_HumanDetection_0"),
        ("select", f"{SERIAL}_DayNightColorSelect_0"),
        ("select", f"{SERIAL}_WhiteLightSelect_0"),
        ("button", f"{SERIAL}_ptz_stop_0"),
        ("button", f"{SERIAL}_home_set_0"),
        ("button", f"{SERIAL}_reboot"),
    ]:
        assert registry.async_get_entity_id(platform, "icsee_ptz", unique_id), unique_id


async def test_entities_created(hass: HomeAssistant, setup_integration) -> None:
    states = {s.entity_id for s in hass.states.async_all()}
    for entity_id in [
        "binary_sensor.garten_motion_alarm",
        "camera.garten_main_stream",
        "camera.garten_sub_stream",
        "media_player.garten_speaker",
        "select.garten_day_night_mode",
        "select.garten_white_light_mode",
        "select.garten_main_stream_resolution",
        "select.garten_main_stream_quality",
        "switch.garten_white_light",
        "switch.garten_privacy_mode",
        "switch.garten_motion_tracking",
        "switch.garten_image_flip",
        "number.garten_main_stream_frame_rate",
        "number.garten_speaker_volume",
        "number.garten_white_light_brightness",
        "button.garten_clock_synchronize",
    ]:
        assert entity_id in states, entity_id
    # Garten has no manual siren ability
    assert not any(e.startswith("siren.") for e in states)


async def test_battery_camera(hass: HomeAssistant, mock_device, config_entry) -> None:
    """Values as sent by a G4-EA_GK7202V300_S38 (#107)."""
    mock_device.abilities["SystemFunction"]["OtherFunction"].update(
        SupportPirAlarm=True,
        SupportPirSensitive=True,
        LP4GSupportDoubleLightSwitch=True,
    )
    mock_device.configs |= {
        "Alarm.PIR": [{"Enable": False, "Level": 3, "PirSensitive": 5}],
        "Dev.LP4GLedParameter": {"Brightness": 0, "Type": 1},
        "Dev.ElectCapacity": {"electable": 0, "level": 96, "percent": 96},
        "WifiRouteInfo": {"SignalLevel": 67},
    }
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    for entity_id, state in {
        "sensor.garten_battery": "96",
        "sensor.garten_wifi_signal": "67",
        "switch.garten_motion_pir_detection": "off",
        "number.garten_motion_pir_sensitivity": "5.0",
        "select.garten_night_vision_light": "infrared",
    }.items():
        assert hass.states.get(entity_id).state == state, entity_id

    for domain, service, name, data in [
        ("switch", "turn_on", "motion_pir_detection", {}),
        ("number", "set_value", "motion_pir_sensitivity", {"value": 2}),
        ("select", "select_option", "night_vision_light", {"option": "white_light"}),
    ]:
        await hass.services.async_call(
            domain,
            service,
            {"entity_id": f"{domain}.garten_{name}", **data},
            blocking=True,
        )
    # only the changed fields differ, and Detect.MotionDetect is left alone
    assert mock_device.writes == [
        ("Alarm.PIR.[0]", {"Enable": True, "Level": 3, "PirSensitive": 5}),
        ("Alarm.PIR.[0]", {"Enable": True, "Level": 3, "PirSensitive": 2}),
        ("Dev.LP4GLedParameter", {"Brightness": 0, "Type": 2}),
    ]


async def test_battery_camera_asleep(
    hass: HomeAssistant, mock_device, config_entry, freezer
) -> None:
    """Battery and WiFi keep the last value (#107), the settings do not."""
    mock_device.configs |= {
        "Dev.ElectCapacity": {"electable": 0, "level": 96, "percent": 96},
        "WifiRouteInfo": {"SignalLevel": 67},
    }
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    coordinator = config_entry.runtime_data.coordinator
    kept = {"sensor.garten_battery": "96", "sensor.garten_wifi_signal": "67"}
    first_read = {e: hass.states.get(e).attributes["last_read"] for e in kept}

    mock_device.is_connected = False
    mock_device.offline = True
    freezer.tick(timedelta(hours=1))
    await coordinator.async_refresh()
    assert not coordinator.last_update_success
    for entity_id, value in kept.items():
        state = hass.states.get(entity_id)
        assert state.state == value, entity_id
        assert state.attributes["last_read"] == first_read[entity_id]
    for entity_id in ("sensor.garten_users", "switch.garten_rtsp_server"):
        assert hass.states.get(entity_id).state == "unavailable", entity_id

    mock_device.is_connected = True
    mock_device.offline = False
    mock_device.configs["Dev.ElectCapacity"]["percent"] = 90
    await coordinator.async_refresh()
    state = hass.states.get("sensor.garten_battery")
    assert state.state == "90"
    assert state.attributes["last_read"] == dt_util.utcnow()
    assert hass.states.get("sensor.garten_users").state == "1"


async def test_wired_camera_offline(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    """Without a battery, offline is a problem and must show."""
    assert "last_read" not in hass.states.get("sensor.garten_wifi_signal").attributes
    mock_device.is_connected = False
    mock_device.offline = True
    await setup_integration.runtime_data.coordinator.async_refresh()
    assert hass.states.get("sensor.garten_wifi_signal").state == "unavailable"


async def test_no_battery_entities_on_wired_camera(
    hass: HomeAssistant, setup_integration
) -> None:
    for entity_id in (
        "sensor.garten_battery",
        "switch.garten_motion_pir_detection",
        "select.garten_night_vision_light",
    ):
        assert hass.states.get(entity_id) is None


async def test_day_night_select(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    state = hass.states.get("select.garten_day_night_mode")
    assert state.state == "auto_infrared"  # 0x00000005
    assert "color" in state.attributes["options"]
    # with a white light, 0 is "starlight infrared" (the app's name), not "auto"
    assert "auto" not in state.attributes["options"]
    assert "starlight_infrared" in state.attributes["options"]
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.garten_day_night_mode", "option": "starlight_infrared"},
        blocking=True,
    )
    assert mock_device.writes[-1][1]["DayNightColor"] == "0x00000000"
    assert hass.states.get("select.garten_day_night_mode").state == "starlight_infrared"
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.garten_day_night_mode", "option": "color"},
        blocking=True,
    )
    assert mock_device.writes[-1][0] == "Camera.Param.[0]"
    assert mock_device.writes[-1][1]["DayNightColor"] == "0x00000001"
    assert hass.states.get("select.garten_day_night_mode").state == "color"


async def test_white_light_switch(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    assert hass.states.get("switch.garten_white_light").state == "off"  # WorkMode Auto
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.garten_white_light"}, blocking=True
    )
    name, value = mock_device.writes[-1]
    assert name == "Camera.WhiteLight"
    # the whole object is sent, not only WorkMode
    assert value["WorkMode"] == "KeepOpen" and "MoveTrigLight" in value
    assert hass.states.get("switch.garten_white_light").state == "on"


async def test_flip_hex_values(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    assert hass.states.get("switch.garten_image_flip").state == "on"
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.garten_image_flip"}, blocking=True
    )
    assert mock_device.writes[-1][1]["PictureFlip"] == "0x00000000"


async def test_fps_and_budget(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    entity_id = "number.garten_main_stream_frame_rate"
    assert float(hass.states.get(entity_id).state) == 25
    assert hass.states.get(entity_id).attributes["max"] == 25  # PAL
    await hass.services.async_call(
        "number", "set_value", {"entity_id": entity_id, "value": 15}, blocking=True
    )
    # Simplify.Encode has no per-channel name: the whole list is written
    name, value = mock_device.writes[-1]
    assert name == "Simplify.Encode"
    assert value[0]["MainFormat"]["Video"]["FPS"] == 15
    # Garten is exactly at its budget at 3M@25 + D1@25; 25 fps on the sub stream
    # plus a higher sub resolution would not fit
    await hass.services.async_call(
        "number", "set_value", {"entity_id": entity_id, "value": 25}, blocking=True
    )
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": "number.garten_sub_stream_frame_rate", "value": 30},
            blocking=True,
        )


async def test_sharpness_keeps_the_high_byte(
    hass: HomeAssistant, mock_device, config_entry
) -> None:
    """Acutance packs two bytes: the sharpness is the low one, the other stays."""
    color = mock_device.configs["AVEnc.VideoColor"][0][0]["VideoColorParam"]
    color["Acutance"] = 0x0A08
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    entity_id = "number.garten_image_sharpness"
    assert float(hass.states.get(entity_id).state) == 8
    await hass.services.async_call(
        "number", "set_value", {"entity_id": entity_id, "value": 3}, blocking=True
    )
    name, value = mock_device.writes[-1]
    assert value[0]["VideoColorParam"]["Acutance"] == 0x0A03


async def test_quality_select(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    assert hass.states.get("select.garten_main_stream_quality").state == "bad"
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.garten_main_stream_quality", "option": "best"},
        blocking=True,
    )
    assert mock_device.writes[-1][1][0]["MainFormat"]["Video"]["Quality"] == 6


async def test_ignored_write_raises(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    mock_device.ignore_writes = True
    with pytest.raises(HomeAssistantError, match="did not apply"):
        await hass.services.async_call(
            "switch",
            "turn_on",
            {"entity_id": "switch.garten_privacy_mode"},
            blocking=True,
        )


async def test_refused_write_raises(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    mock_device.set_ret = 102
    with pytest.raises(HomeAssistantError, match="error 102"):
        await hass.services.async_call(
            "switch",
            "turn_on",
            {"entity_id": "switch.garten_privacy_mode"},
            blocking=True,
        )


async def test_reboot_needed_creates_issue(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    from homeassistant.helpers import issue_registry as ir

    mock_device.set_ret = 603
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.garten_privacy_mode"}, blocking=True
    )
    assert ir.async_get(hass).async_get_issue(
        "icsee_ptz", f"reboot_required_{setup_integration.entry_id}"
    )


async def test_motion_alarm_push(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    mock_device.fire_alarm({"Channel": 0, "Status": "Start", "Event": "HumanDetect"})
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.garten_motion_alarm").state == "on"
    mock_device.fire_alarm({"Channel": 0, "Status": "Stop", "Event": "HumanDetect"})
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.garten_motion_alarm").state == "off"


async def test_motion_alarm_debounce(
    hass: HomeAssistant, mock_device, config_entry, freezer
) -> None:
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry, options={"motion_min_ms": 150, "motion_stick_ms": 2000}
    )
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    entity_id = "binary_sensor.garten_motion_alarm"
    start = {"Channel": 0, "Status": "Start"}
    stop = {"Channel": 0, "Status": "Stop"}

    async def after(seconds: float) -> str:
        """State once `seconds` more have passed."""
        freezer.tick(timedelta(seconds=seconds))
        async_fire_time_changed_exact(hass)
        await hass.async_block_till_done()
        return hass.states.get(entity_id).state

    # a 100 ms blip is ignored
    mock_device.fire_alarm(start)
    assert await after(0.1) == "off"
    mock_device.fire_alarm(stop)
    assert await after(1) == "off"
    # a longer alarm turns on after min_ms
    mock_device.fire_alarm(start)
    assert await after(0.1) == "off"
    assert await after(0.1) == "on"
    # it sticks after the stop, and a new start in that time keeps it on
    mock_device.fire_alarm(stop)
    assert await after(1) == "on"
    mock_device.fire_alarm(start)
    mock_device.fire_alarm(stop)
    assert await after(1) == "on"
    mock_device.fire_alarm(stop)  # a repeated stop keeps the running timer
    assert await after(0.9) == "on"
    assert await after(0.2) == "off"


async def test_move_action(hass: HomeAssistant, setup_integration, mock_device) -> None:
    await hass.services.async_call(
        "icsee_ptz",
        "move",
        {"entity_id": "binary_sensor.garten_motion_alarm", "cmd": "DirectionLeft"},
        blocking=True,
    )
    mock_device.async_ptz.assert_awaited_with("DirectionLeft", 2, 0, 0)


async def test_ptz_button(hass: HomeAssistant, setup_integration, mock_device) -> None:
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.garten_ptz_stop"}, blocking=True
    )
    mock_device.async_ptz.assert_awaited_with("Stop", 2, 0, 0)


async def test_camera_needs_rtsp(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    from homeassistant.components.camera import async_get_stream_source
    from homeassistant.helpers import issue_registry as ir

    issue = ("icsee_ptz", f"rtsp_disabled_{setup_integration.entry_id}")
    # RTSP server off: no video, and a repair issue explains it
    assert hass.states.get("camera.garten_sub_stream").state == "unavailable"
    assert ir.async_get(hass).async_get_issue(*issue)
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.garten_rtsp_server"}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get("camera.garten_sub_stream").state != "unavailable"
    assert not ir.async_get(hass).async_get_issue(*issue)
    assert await async_get_stream_source(hass, "camera.garten_sub_stream") == (
        "rtsp://192.0.2.10:554/user=admin&password=secret&channel=1&stream=1.sdp?real_stream"
    )
    # The camera does not decode %XX in the path, so the password goes in as is
    setup_integration.runtime_data.device.password = "pa$s@1"
    assert await async_get_stream_source(hass, "camera.garten_sub_stream") == (
        "rtsp://192.0.2.10:554/user=admin&password=pa$s@1&channel=1&stream=1.sdp?real_stream"
    )
    # Cameras (IPC) count lenses from 0: a 3-lens camera has channel 0, 1, 2 (#79)
    setup_integration.runtime_data.device.device_type = "IPC"
    assert await async_get_stream_source(hass, "camera.garten_sub_stream") == (
        "rtsp://192.0.2.10:554/user=admin&password=pa$s@1&channel=0&stream=1.sdp?real_stream"
    )
    # Only their first lens has a sub stream: the others play the main stream (#79)
    from custom_components.icsee_ptz.camera import ICSeeCamera

    lens = ICSeeCamera(setup_integration.runtime_data.coordinator, "sub", 1, 2)
    lens.hass = hass
    assert await lens.stream_source() == (
        "rtsp://192.0.2.10:554/user=admin&password=pa$s@1&channel=2&stream=0.sdp?real_stream"
    )
    # Recorders have a sub stream on every channel
    setup_integration.runtime_data.device.device_type = "DVR"
    assert await lens.stream_source() == (
        "rtsp://192.0.2.10:554/user=admin&password=pa$s@1&channel=3&stream=1.sdp?real_stream"
    )


async def test_speaker_volume(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    await hass.services.async_call(
        "media_player",
        "volume_set",
        {"entity_id": "media_player.garten_speaker", "volume_level": 0.4},
        blocking=True,
    )
    name, value = mock_device.writes[-1]
    assert name == "fVideo.Volume.[0]"
    assert value["LeftVolume"] == value["RightVolume"] == 40


async def test_security_entities(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    assert hass.states.get("switch.garten_cloud_access_p2p").state == "off"
    assert hass.states.get("switch.garten_cloud_push_notifications").state == "on"
    assert (
        hass.states.get(
            "binary_sensor.garten_password_reset_by_security_questions"
        ).state
        == "off"
    )
    assert (
        hass.states.get("binary_sensor.garten_password_reset_email_or_phone_set").state
        == "off"
    )
    users = hass.states.get("sensor.garten_users")
    assert users.state == "1"
    assert users.attributes["users"] == [{"name": "admin", "group": "admin"}]
    assert "hiddenpass" not in str(users.attributes)
    assert hass.states.get("sensor.garten_logged_in_as").state == "admin"
    assert hass.states.get("sensor.garten_wifi_signal").state == "61"
    assert hass.states.get("sensor.garten_cloud_status").state == "connected"
    # no SD card inserted
    assert hass.states.get("sensor.garten_sd_card_size") is None
    # the camera has no VerifyCodeRestorePwdType field
    assert hass.states.get("switch.garten_password_reset_by_code") is None
    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": "switch.garten_cloud_access_p2p"},
        blocking=True,
    )
    assert mock_device.writes[-1] == (
        "NetWork.Nat",
        {**mock_device.configs["NetWork.Nat"], "NatEnable": True},
    )


async def test_move_only_targets_motion_sensor(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    from homeassistant.exceptions import ServiceNotSupported

    with pytest.raises(ServiceNotSupported):
        await hass.services.async_call(
            "icsee_ptz",
            "move",
            {
                "entity_id": "binary_sensor.garten_password_reset_by_security_questions",
                "cmd": "Stop",
            },
            blocking=True,
        )
    mock_device.async_ptz.assert_not_awaited()


async def test_all_entities_enabled(hass: HomeAssistant, setup_integration) -> None:
    registry = er.async_get(hass)
    entries = er.async_entries_for_config_entry(registry, setup_integration.entry_id)
    assert entries
    assert [e.entity_id for e in entries if e.disabled_by] == []


async def test_camera_snapshots_from_stream(
    hass: HomeAssistant, setup_integration
) -> None:
    from homeassistant.components import camera

    cam = camera.get_camera_from_entity_id(hass, "camera.garten_main_stream")
    assert cam.use_stream_for_stills is True


async def test_more_settings(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    states = {s.entity_id: s.state for s in hass.states.async_all()}
    assert states["switch.garten_firmware_updates_install_automatically"] == "on"
    assert states["switch.garten_upnp_port_forwarding"] == "off"
    assert states["switch.garten_video_time_shown"] == "on"
    assert states["binary_sensor.garten_telnet_debug_access"] == "off"
    assert states["binary_sensor.garten_linked_to_app_account"] == "on"
    assert states["select.garten_restart_automatically"] == "tuesday"
    assert float(states["number.garten_restart_automatically_hour"]) == 3
    assert states["sensor.garten_restarts_abnormal"] == "3"
    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": "switch.garten_firmware_updates_install_automatically"},
        blocking=True,
    )
    assert mock_device.writes[-1][0] == "NetWork.OnlineUpgrade"
    assert mock_device.writes[-1][1]["AutoUpgradeImp"] is False
    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": "switch.garten_video_name_shown"},
        blocking=True,
    )
    assert mock_device.writes[-1][0] == "AVEnc.VideoWidget.[0]"
    assert mock_device.writes[-1][1]["ChannelTitleAttribute"]["EncodeBlend"] is True


async def test_ptz_preset_select(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    state = hass.states.get("select.garten_ptz_go_to_preset")
    assert state.attributes["options"] == ["Door", "Preset 250"]
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.garten_ptz_go_to_preset", "option": "Preset 250"},
        blocking=True,
    )
    mock_device.async_ptz.assert_awaited_with("GotoPreset", 2, 250, 0)


async def test_camera_refreshes_player_when_rtsp_turns_on(
    hass: HomeAssistant, setup_integration
) -> None:
    from unittest.mock import patch

    from custom_components.icsee_ptz.camera import ICSeeCamera

    with patch.object(ICSeeCamera, "async_refresh_providers") as refresh:
        await hass.services.async_call(
            "switch",
            "turn_on",
            {"entity_id": "switch.garten_rtsp_server"},
            blocking=True,
        )
        await hass.async_block_till_done()
    assert refresh.call_count == 2  # main and sub stream


async def test_reboot_issue_cleared_on_reconnect(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    from homeassistant.helpers import issue_registry as ir

    mock_device.set_ret = 603
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.garten_privacy_mode"}, blocking=True
    )
    issue = ("icsee_ptz", f"reboot_required_{setup_integration.entry_id}")
    assert ir.async_get(hass).async_get_issue(*issue)
    mock_device.connected = True
    for cb in list(mock_device._connection_callbacks):
        cb()
    assert not ir.async_get(hass).async_get_issue(*issue)


async def test_motion_alarm_polled(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    entity_id = "binary_sensor.garten_motion_alarm"
    # known at start, without waiting for an event
    assert hass.states.get(entity_id).state == "off"
    coordinator = setup_integration.runtime_data.coordinator
    # a pushed event wins for a while over the (older) polled state
    mock_device.fire_alarm({"Channel": 0, "Status": "Start"})
    await coordinator.async_refresh()
    assert hass.states.get(entity_id).state == "on"
    from custom_components.icsee_ptz import binary_sensor

    # camera that never reports motion in WorkState (like the tested Hiseeu):
    # a polled "off" must not end an ongoing alarm
    with patch.object(binary_sensor, "PUSH_GRACE", 0):
        await coordinator.async_refresh()
    assert hass.states.get(entity_id).state == "on"
    mock_device.fire_alarm({"Channel": 0, "Status": "Stop"})
    await hass.async_block_till_done()
    # camera that does report it: the poll is trusted in both directions,
    # e.g. to correct a missed "stop" event
    mock_device.configs["WorkState"]["AlarmState"]["VideoMotion"] = "0x00000001"
    with patch.object(binary_sensor, "PUSH_GRACE", 0):
        await coordinator.async_refresh()
    assert hass.states.get(entity_id).state == "on"
    mock_device.configs["WorkState"]["AlarmState"]["VideoMotion"] = "0x00000000"
    with patch.object(binary_sensor, "PUSH_GRACE", 0):
        await coordinator.async_refresh()
    assert hass.states.get(entity_id).state == "off"


async def test_image_and_alarm_settings(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    states = {s.entity_id: s.state for s in hass.states.async_all()}
    assert states["switch.garten_image_anti_flicker"] == "off"
    assert states["switch.garten_slow_shutter"] == "on"
    assert states["switch.garten_motion_push_notification"] == "on"
    assert states["switch.garten_motion_warning_light"] == "on"
    assert float(states["number.garten_image_noise_reduction_night"]) == 3
    assert float(states["number.garten_motion_alarm_hold_time"]) == 2
    assert states["select.garten_main_stream_smart_encoding"] == "h264"
    assert states["sensor.garten_video_standard"] == "PAL"
    # microphone: InVolume is missing, so VolumeIn is used
    assert float(states["number.garten_microphone_volume"]) == 50
    # the app also sets RecordMask when turning recording on
    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": "switch.garten_motion_record"},
        blocking=True,
    )
    name, value = mock_device.writes[-1]
    assert name == "Detect.MotionDetect.[0]"
    assert value["EventHandler"]["RecordEnable"] is True
    assert value["EventHandler"]["RecordMask"] == "0x00000001"
    # H.265X sets both SmartH264 and SmartH264Plus on the main stream
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.garten_main_stream_smart_encoding", "option": "h265x"},
        blocking=True,
    )
    name, value = mock_device.writes[-1]
    assert name == "AVEnc.SmartH264V2.[0]"
    assert value["Smart264V2"][0]["SmartH264"] is True
    assert value["Smart264PlusV2"][0]["SmartH264Plus"] == 1
    assert hass.states.get("select.garten_main_stream_smart_encoding").state == "h265x"


async def test_smart_encoding_names_follow_main_codec(
    hass: HomeAssistant, mock_device, config_entry
) -> None:
    """On H.265 the modes are H.265 / H.265+ / H.265AI, as in XMEye Pro (#81)."""
    mock_device.configs["Simplify.Encode"][0]["MainFormat"]["Video"][
        "Compression"
    ] = "H.265"
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    entity_id = "select.garten_main_stream_smart_encoding"
    state = hass.states.get(entity_id)
    assert state.state == "h265"
    assert set(state.attributes["options"]) <= {"h265", "h265_plus", "h265ai"}
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": entity_id, "option": "h265ai"},
        blocking=True,
    )
    _name, value = mock_device.writes[-1]
    assert value["Smart264V2"][0]["SmartH264"] is True
    assert value["Smart264PlusV2"][0]["SmartH264Plus"] == 1
    assert hass.states.get(entity_id).state == "h265ai"
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": entity_id, "option": "h265x"},
            blocking=True,
        )


async def test_sdk_header_settings(hass: HomeAssistant, setup_integration) -> None:
    states = {s.entity_id: s.state for s in hass.states.async_all()}
    assert states["switch.garten_image_stabilization"] == "off"
    assert states["switch.garten_image_lens_distortion_correction"] == "off"
    assert states["select.garten_exposure_metering"] == "average"
    assert states["select.garten_ir_filter_switching"] == "with_ir_light"
    assert float(states["sensor.garten_exposure_time"]) == 256  # 0x00000100
    assert float(states["number.garten_wide_dynamic_range_level"]) == 100


async def test_final_settings(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    states = {s.entity_id: s.state for s in hass.states.async_all()}
    assert states["select.garten_sd_card_recording"] == "schedule"
    assert float(states["number.garten_sd_card_pre_recording"]) == 5
    assert float(states["number.garten_sd_card_file_length"]) == 5
    assert float(states["number.garten_cloud_push_notification_interval"]) == 10
    assert float(states["number.garten_tamper_detection_sensitivity"]) == 3
    assert float(states["number.garten_exposure_time_maximum"]) == 65.536
    assert states["sensor.garten_restarts_network_loss"] == "0"
    assert states["binary_sensor.garten_upnp_router_ports_open"] == "off"
    assert states["switch.garten_clock_daylight_saving_time"] == "on"
    # time top right, name bottom left
    assert states["select.garten_video_time_position"] == "top_right"
    assert states["select.garten_video_name_position"] == "bottom_left"
    # the camera says: no human sensitivity, no vehicles
    assert "select.garten_human_detection_sensitivity" not in states
    assert "select.garten_human_detection_targets" not in states

    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": "number.garten_exposure_time_maximum", "value": 33},
        blocking=True,
    )
    name, value = mock_device.writes[-1]
    assert name == "Camera.Param.[0]"
    assert value["ExposureParam"]["MostTime"] == "0x000080E8"  # 33000 µs

    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.garten_video_name_position", "option": "top_left"},
        blocking=True,
    )
    name, value = mock_device.writes[-1]
    assert name == "AVEnc.VideoWidget.[0]"
    assert value["ChannelTitleAttribute"]["RelativePos"] == [76, 135, 255, 24]
    assert hass.states.get("select.garten_video_name_position").state == "top_left"

    # turning DST on also writes the dates of HA's time zone
    await hass.config.async_update(time_zone="Europe/Berlin")
    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": "switch.garten_clock_daylight_saving_time"},
        blocking=True,
    )
    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": "switch.garten_clock_daylight_saving_time"},
        blocking=True,
    )
    name, value = mock_device.writes[-1]
    assert name == "General.Location"
    assert value["DSTRule"] == "On"
    year = dt_util.now().year
    assert (value["DSTStart"]["Year"], value["DSTStart"]["Month"]) == (year, 3)
    assert (value["DSTEnd"]["Year"], value["DSTEnd"]["Month"]) == (year, 10)
    assert value["DSTStart"]["Week"] == 0

    await hass.config.async_update(time_zone="Asia/Tokyo")
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "switch",
            "turn_on",
            {"entity_id": "switch.garten_clock_daylight_saving_time"},
            blocking=True,
        )


def test_dst_period() -> None:
    berlin = dst_period(ZoneInfo("Europe/Berlin"), 2022)
    assert berlin == (date(2022, 3, 27), date(2022, 10, 30))  # what the app wrote
    sydney = dst_period(ZoneInfo("Australia/Sydney"), 2026)
    assert sydney == (date(2026, 10, 4), date(2027, 4, 4))
    assert dst_period(ZoneInfo("Asia/Tokyo"), 2026) is None


async def test_video_name(hass: HomeAssistant, setup_integration, mock_device) -> None:
    entity_id = "text.garten_video_name_text"
    assert hass.states.get(entity_id).state == "Garden"
    await hass.services.async_call(
        "text",
        "set_value",
        {"entity_id": entity_id, "value": "Back yard"},
        blocking=True,
    )
    # the camera only redraws the name after it also gets the channel titles
    assert mock_device.writes[-2][0] == "AVEnc.VideoWidget.[0]"
    assert mock_device.writes[-2][1]["ChannelTitle"]["Name"] == "Back yard"
    assert mock_device.writes[-1] == ("ChannelTitle", ["Back yard"])
    assert hass.states.get(entity_id).state == "Back yard"
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "text",
            "set_value",
            {"entity_id": entity_id, "value": "ä" * 22},
            blocking=True,
        )


async def test_multi_lens_camera_uses_dvrip_when_go2rtc_can(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    """Multi-lens cameras show the first lens on every RTSP viewer (#79)."""
    from homeassistant.components.camera import async_get_stream_source
    from homeassistant.components.camera.webrtc import DATA_WEBRTC_PROVIDERS
    from homeassistant.helpers import issue_registry as ir

    from custom_components.icsee_ptz.camera import ICSeeCamera

    entry = setup_integration
    coordinator = entry.runtime_data.coordinator
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.garten_rtsp_server"}, blocking=True
    )
    entry.runtime_data.device.device_type = "IPC"
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, "channel_count": 3}
    )
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    issue = ("icsee_ptz", f"multi_lens_needs_go2rtc_{entry.entry_id}")

    # Built-in go2rtc (no DVRIP): RTSP, and a repair issue says how to fix it
    assert ir.async_get(hass).async_get_issue(*issue)
    assert (
        await async_get_stream_source(hass, "camera.garten_main_stream")
    ).startswith("rtsp://")

    # A full go2rtc that plays DVRIP: every lens over DVRIP, the issue is gone
    class FullGo2rtc:
        def async_is_supported(self, stream_source: str) -> bool:
            return stream_source.partition(":")[0] in ("rtsp", "dvrip")

    hass.data.setdefault(DATA_WEBRTC_PROVIDERS, set()).add(FullGo2rtc())
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    assert not ir.async_get(hass).async_get_issue(*issue)
    assert await async_get_stream_source(hass, "camera.garten_sub_stream") == (
        "dvrip://admin:secret@192.0.2.10:34567?channel=0&subtype=1"
    )
    lens = ICSeeCamera(coordinator, "sub", 1, 2)
    lens.hass = hass
    assert await lens.stream_source() == (
        "dvrip://admin:secret@192.0.2.10:34567?channel=2&subtype=0"
    )
    # go2rtc would hash a hash again: back to RTSP
    mock_device.password_is_hash = True
    assert (await lens.stream_source()).startswith("rtsp://")
    mock_device.password_is_hash = False
    # The RTSP server is not needed for DVRIP
    assert not ir.async_get(hass).async_get_issue(
        "icsee_ptz", f"rtsp_disabled_{entry.entry_id}"
    )


async def test_camera_without_rtsp_needs_full_go2rtc(
    hass: HomeAssistant, mock_device, config_entry
) -> None:
    from homeassistant.components.camera.webrtc import DATA_WEBRTC_PROVIDERS
    from homeassistant.helpers import issue_registry as ir

    config_entry.add_to_hass(hass)
    mock_device.no_answer = {"NetWork.RTSP"}
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    coordinator = config_entry.runtime_data.coordinator
    issue = ("icsee_ptz", f"no_rtsp_needs_go2rtc_{config_entry.entry_id}")
    # It reports an RTSP server and just missed the config: no warning
    assert not ir.async_get(hass).async_get_issue(*issue)
    # No RTSP server at all, and the built-in go2rtc can't play DVRIP
    coordinator.abilities["SystemFunction"]["NetServerFunction"]["NetRTSP"] = False
    coordinator.async_update_listeners()
    assert ir.async_get(hass).async_get_issue(*issue)

    class FullGo2rtc:
        def async_is_supported(self, stream_source: str) -> bool:
            return True

    hass.data.setdefault(DATA_WEBRTC_PROVIDERS, set()).add(FullGo2rtc())
    coordinator.async_update_listeners()
    assert not ir.async_get(hass).async_get_issue(*issue)


async def test_rtsp_off_plays_dvrip_with_full_go2rtc(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    from homeassistant.components.camera import async_get_stream_source
    from homeassistant.components.camera.webrtc import DATA_WEBRTC_PROVIDERS
    from homeassistant.helpers import issue_registry as ir

    entry = setup_integration
    issue = ("icsee_ptz", f"rtsp_disabled_{entry.entry_id}")
    assert ir.async_get(hass).async_get_issue(*issue)  # RTSP off, built-in go2rtc

    class FullGo2rtc:
        def async_is_supported(self, stream_source: str) -> bool:
            return True

    hass.data.setdefault(DATA_WEBRTC_PROVIDERS, set()).add(FullGo2rtc())
    entry.runtime_data.coordinator.async_update_listeners()
    await hass.async_block_till_done()
    assert not ir.async_get(hass).async_get_issue(*issue)
    assert hass.states.get("camera.garten_main_stream").state != "unavailable"
    assert await async_get_stream_source(hass, "camera.garten_main_stream") == (
        "dvrip://admin:secret@192.0.2.10:34567?channel=0&subtype=0"
    )


class FakeGo2rtc:
    """go2rtc's /api/streams: keeps the streams, counts the times one was added."""

    def __init__(self) -> None:
        self.streams: dict[str, list[str]] = {}
        self.puts: list[list[tuple[str, str]]] = []
        self.url = "http://localhost:1984/"
        self.session = self

    class _Response:
        def __init__(self, body=None) -> None:
            self.body = body

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        def raise_for_status(self):
            pass

        async def json(self):
            return self.body

    def get(self, url, timeout):
        assert url == f"{self.url}api/streams"

        # Like go2rtc: the login is hidden, a running ffmpeg: source shows its
        # RTSP address
        def listed(src: str) -> str:
            if src.startswith("ffmpeg:"):
                return f"rtsp://127.0.0.1:8554/?source={src}"
            return re.sub(r"//[^@/]*@", "//***@", src)

        return self._Response(
            {
                name: {"producers": [{"url": listed(src)} for src in sources]}
                for name, sources in self.streams.items()
            }
        )

    def put(self, url, params, timeout):
        assert url == f"{self.url}api/streams"
        self.puts.append(params)
        self.streams[params[0][1]] = [src for key, src in params[1:]]
        return self._Response()


FEED = f"icsee_ptz_{SERIAL}_ch"
GO2RTC_RTSP = "rtsp://localhost:8554/"
GO2RTC_TS = "http://localhost:1984/api/stream.ts?src="
DVRIP = "dvrip://admin:secret@192.0.2.10:34567"


def _fake_stream(hass, source, **kw):
    return SimpleNamespace(source=source, set_update_callback=lambda cb: None)


def _camera(hass: HomeAssistant, entity_id: str):
    from homeassistant.helpers import entity_component

    return hass.data[entity_component.DATA_INSTANCES]["camera"].get_entity(entity_id)


async def test_dvrip_recordings_use_go2rtc_rtsp(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    """Recordings can't open DVRIP: they read go2rtc's RTSP copy with AAC sound."""
    from homeassistant.components.camera.webrtc import DATA_WEBRTC_PROVIDERS

    class FullGo2rtc:
        def async_is_supported(self, stream_source: str) -> bool:
            return True

    hass.data.setdefault(DATA_WEBRTC_PROVIDERS, set()).add(FullGo2rtc())
    hass.data["go2rtc"] = go2rtc = FakeGo2rtc()
    camera = _camera(hass, "camera.garten_main_stream")
    with patch(
        "custom_components.icsee_ptz.camera.create_stream", side_effect=_fake_stream
    ):
        stream = await camera.async_create_stream()
    feed, aac = f"{FEED}0_s0", f"{FEED}0_s0_aac"
    assert stream.source == f"{GO2RTC_TS}{aac}"
    # Only the feed talks to the camera; the AAC copy reads the feed
    assert go2rtc.streams == {
        feed: [f"{DVRIP}?channel=0&subtype=0"],
        aac: [f"{GO2RTC_RTSP}{feed}", f"ffmpeg:{feed}#audio=aac"],
    }


async def test_built_in_go2rtc_plays_the_camera_directly(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    """Nothing but Home Assistant can reach the built-in go2rtc's streams (#104)."""
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.garten_rtsp_server"}, blocking=True
    )
    hass.data["go2rtc"] = go2rtc = FakeGo2rtc()
    go2rtc.url = "http://localhost:11984/"
    camera = _camera(hass, "camera.garten_main_stream")
    source = await camera.stream_source()
    assert source.startswith("rtsp://192.0.2.10:554/")
    # Home Assistant's own stream of the entity: HLS and recordings
    with (
        patch(
            "custom_components.icsee_ptz.camera.create_stream", side_effect=_fake_stream
        ),
        patch(
            "homeassistant.components.camera.create_stream", side_effect=_fake_stream
        ),
    ):
        stream = await camera.async_create_stream()
    assert stream.source == source
    assert not go2rtc.puts


async def test_one_go2rtc_stream_per_video(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    """Each video gets one connection to the camera, however many viewers (#79).

    Adding a stream again makes go2rtc replace it, while the old one keeps its
    viewers and its connections to the camera: so a stream is only added once.
    """
    from homeassistant.components.camera.webrtc import DATA_WEBRTC_PROVIDERS

    class FullGo2rtc:
        def async_is_supported(self, stream_source: str) -> bool:
            return True

    hass.data.setdefault(DATA_WEBRTC_PROVIDERS, set()).add(FullGo2rtc())
    hass.data["go2rtc"] = go2rtc = FakeGo2rtc()
    camera = _camera(hass, "camera.garten_main_stream")
    for _ in range(3):  # a viewer, snapshots...
        assert await camera.stream_source() == f"{GO2RTC_RTSP}{FEED}0_s0"
    assert len(go2rtc.puts) == 1
    # A changed source (here: another camera address) replaces the stream
    camera.device.host = "192.0.2.11"
    await camera.stream_source()
    assert go2rtc.streams[f"{FEED}0_s0"] == [
        "dvrip://admin:secret@192.0.2.11:34567?channel=0&subtype=0"
    ]
    assert len(go2rtc.puts) == 2
    # go2rtc lost it (deleted, or go2rtc started without its config): added again
    del go2rtc.streams[f"{FEED}0_s0"]
    await camera.stream_source()
    assert len(go2rtc.puts) == 3


async def test_other_lenses_borrow_the_first_lens_sound(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    """One microphone, heard on the first lens only (#79)."""
    from homeassistant.components.camera.webrtc import DATA_WEBRTC_PROVIDERS

    from custom_components.icsee_ptz.camera import ICSeeCamera

    class FullGo2rtc:
        def async_is_supported(self, stream_source: str) -> bool:
            return True

    entry = setup_integration
    coordinator = entry.runtime_data.coordinator
    entry.runtime_data.device.device_type = "IPC"
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, "channel_count": 3}
    )
    hass.data.setdefault(DATA_WEBRTC_PROVIDERS, set()).add(FullGo2rtc())
    first = ICSeeCamera(coordinator, "main", 0, 0)
    lens = ICSeeCamera(coordinator, "main", 0, 2)
    lens_sub = ICSeeCamera(coordinator, "sub", 1, 2)  # plays the main stream too
    other = ICSeeCamera(coordinator, "main", 0, 1)
    for camera in (first, lens, lens_sub, other):
        camera.hass = hass

    # Without a go2rtc address to add streams to: the lens alone
    assert await lens.stream_source() == f"{DVRIP}?channel=2&subtype=0"
    hass.data["go2rtc"] = go2rtc = FakeGo2rtc()
    # The first lens has the microphone: it plays alone
    assert await first.stream_source() == f"{GO2RTC_RTSP}{FEED}0_s0"
    # The other lenses add its sub stream, which go2rtc uses for the sound only
    # when the lens has none. Its feed is shared, and so is the lens's feed
    assert await lens.stream_source() == f"{GO2RTC_RTSP}{FEED}2_s0"
    assert await lens_sub.stream_source() == f"{GO2RTC_RTSP}{FEED}2_s0"
    assert await other.stream_source() == f"{GO2RTC_RTSP}{FEED}1_s0"
    assert go2rtc.streams == {
        f"{FEED}0_s0": [f"{DVRIP}?channel=0&subtype=0"],
        f"{FEED}0_s1": [f"{DVRIP}?channel=0&subtype=1"],
        f"{FEED}2_s0": [f"{DVRIP}?channel=2&subtype=0", f"{GO2RTC_RTSP}{FEED}0_s1"],
        f"{FEED}1_s0": [f"{DVRIP}?channel=1&subtype=0", f"{GO2RTC_RTSP}{FEED}0_s1"],
    }
    assert len(go2rtc.puts) == 4  # each one once


async def test_rtsp_recordings_get_sound_through_go2rtc(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    """Recordings drop G.711 sound: RTSP cameras record go2rtc's AAC copy too."""
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.garten_rtsp_server"}, blocking=True
    )
    await hass.async_block_till_done()
    camera = _camera(hass, "camera.garten_main_stream")
    rtsp = await camera.stream_source()
    assert rtsp.startswith("rtsp://192.0.2.10:")

    hass.data["go2rtc"] = go2rtc = FakeGo2rtc()
    with patch(
        "custom_components.icsee_ptz.camera.create_stream", side_effect=_fake_stream
    ):
        stream = await camera.async_create_stream()
    feed, aac = f"{FEED}0_s0", f"{FEED}0_s0_aac"
    assert stream.source == f"{GO2RTC_TS}{aac}"
    assert go2rtc.streams == {
        feed: [rtsp],
        aac: [f"{GO2RTC_RTSP}{feed}", f"ffmpeg:{feed}#audio=aac"],
    }


def test_wifi_repeater_conf() -> None:
    conf = parse_conf("ssid=Cam-Net\npass=a=b c\n\n# note\nenabled=0\r\n")
    assert conf == {"ssid": "Cam-Net", "pass": "a=b c", "enabled": "0"}
    assert not is_enabled(conf)
    assert is_enabled({"ssid": "Cam-Net"})  # missing = enabled
    assert (
        format_conf({"ssid": "Cam-Net", "enabled": "1"}) == "ssid=Cam-Net\nenabled=1\n"
    )
    with pytest.raises(ValueError):
        format_conf({"ssid": "a\nenabled=0"})


async def test_no_wifi_repeater_without_addon(
    hass: HomeAssistant, setup_integration
) -> None:
    assert hass.states.get("switch.garten_wi_fi_repeater") is None
    assert hass.states.get("text.garten_wi_fi_repeater_name") is None
    assert hass.states.get("switch.garten_lights_only_when_watched") is None
    assert hass.states.get("switch.garten_local_only_mode_blocks_the_internet") is None


async def test_wifi_repeater_not_for_other_users(
    hass: HomeAssistant, mock_device, config_entry
) -> None:
    """The add-on's API takes only admin's login: another user would fail as admin."""
    mock_device.addon_conf["wifi-repeater"] = "ssid=Cam-Net\npass=secret123\n"
    config_entry = MockConfigEntry(
        domain=config_entry.domain,
        title=config_entry.title,
        unique_id=config_entry.unique_id,
        version=config_entry.version,
        data={**config_entry.data, "username": "viewer"},
        options=config_entry.options,
    )
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("switch.garten_wi_fi_repeater") is None
    assert mock_device.http_requests == []


def _refused() -> aiohttp.ClientConnectorError:
    key = SimpleNamespace(host="192.0.2.1", port=80, ssl=False)
    return aiohttp.ClientConnectorError(key, ConnectionRefusedError(111, "refused"))


@pytest.mark.parametrize("error", [TimeoutError, _refused])
async def test_wifi_repeater_found_later(
    hass: HomeAssistant, mock_device, config_entry, error
) -> None:
    """No clear answer at setup (the web app is busy, or restarting so port 80
    refuses): asked again later, then shown."""
    mock_device.addon_conf["wifi-repeater"] = "ssid=Cam-Net\npass=secret123\n"
    mock_device.http_error = error()
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("switch.garten_wi_fi_repeater") is None

    mock_device.http_error = None
    async_fire_time_changed_exact(hass, dt_util.utcnow() + timedelta(seconds=301))
    await hass.async_block_till_done()
    assert hass.states.get("switch.garten_wi_fi_repeater").state == "on"


async def test_wifi_repeater_retry_stops_on_unload(
    hass: HomeAssistant, mock_device, config_entry
) -> None:
    """Unloaded while the retry probe runs: no new retry, no reload."""
    mock_device.http_error = TimeoutError()
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    started, release = asyncio.Event(), asyncio.Event()

    async def slow_probe(*args, **kwargs):
        started.set()
        await release.wait()
        raise TimeoutError

    mock_device.http_error = None
    mock_device.addon_conf["wifi-repeater"] = "ssid=Cam-Net\npass=secret123\n"
    with patch(
        "custom_components.icsee_ptz.addon.AddonCoordinator._request",
        slow_probe,
    ):
        async_fire_time_changed_exact(hass, dt_util.utcnow() + timedelta(seconds=301))
        await started.wait()
        assert await hass.config_entries.async_unload(config_entry.entry_id)
        release.set()
        await hass.async_block_till_done()
    requests = len(mock_device.http_requests)
    async_fire_time_changed_exact(hass, dt_util.utcnow() + timedelta(seconds=700))
    await hass.async_block_till_done()
    assert len(mock_device.http_requests) == requests
    assert hass.states.get("switch.garten_wi_fi_repeater") is None


async def test_wifi_repeater(hass: HomeAssistant, mock_device, config_entry) -> None:
    mock_device.addon_conf["wifi-repeater"] = "ssid=Cam-Net\npass=secret123\n"
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get("switch.garten_wi_fi_repeater").state == "on"
    assert hass.states.get("text.garten_wi_fi_repeater_name").state == "Cam-Net"
    # a mask, never the password (the state is recorded and every user sees it)
    assert hass.states.get("text.garten_wi_fi_repeater_password").state == "********"
    requests = len(mock_device.http_requests)
    await hass.services.async_call(  # the mask sent back unchanged: nothing is written
        "text",
        "set_value",
        {"entity_id": "text.garten_wi_fi_repeater_password", "value": "********"},
        blocking=True,
    )
    assert len(mock_device.http_requests) == requests
    await hass.services.async_call(
        "text",
        "set_value",
        {"entity_id": "text.garten_wi_fi_repeater_password", "value": "secret123="},
        blocking=True,
    )
    assert mock_device.http_requests[-1] == (
        "wifi-repeater",
        "PUT",
        "pass=secret123=\n",
    )

    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": "switch.garten_wi_fi_repeater"},
        blocking=True,
    )
    assert mock_device.http_requests[-1] == ("wifi-repeater", "PUT", "enabled=0\n")
    assert hass.states.get("switch.garten_wi_fi_repeater").state == "off"

    await hass.services.async_call(
        "text",
        "set_value",
        {"entity_id": "text.garten_wi_fi_repeater_name", "value": "Cam-Net-2"},
        blocking=True,
    )
    assert (
        mock_device.addon_conf["wifi-repeater"]
        == "pass=secret123=\nenabled=0\nssid=Cam-Net-2\n"
    )
    assert hass.states.get("text.garten_wi_fi_repeater_name").state == "Cam-Net-2"

    with pytest.raises(ValueError):  # checked by Home Assistant (characters)
        await hass.services.async_call(
            "text",
            "set_value",
            {"entity_id": "text.garten_wi_fi_repeater_password", "value": "short"},
            blocking=True,
        )
    with pytest.raises(ServiceValidationError):  # the camera counts bytes
        await hass.services.async_call(
            "text",
            "set_value",
            {"entity_id": "text.garten_wi_fi_repeater_name", "value": "ñ" * 20},
            blocking=True,
        )

    # polled every 60 s
    mock_device.addon_conf["wifi-repeater"] = "ssid=Other\npass=secret123\nenabled=1\n"
    async_fire_time_changed_exact(hass, dt_util.utcnow() + timedelta(seconds=61))
    await hass.async_block_till_done()
    assert hass.states.get("text.garten_wi_fi_repeater_name").state == "Other"
    assert hass.states.get("switch.garten_wi_fi_repeater").state == "on"


async def test_lights_only_when_watched(
    hass: HomeAssistant, mock_device, config_entry
) -> None:
    """Each add-on found gets its own switch; the others get none."""
    mock_device.addon_conf["lights-only-when-watched"] = ""  # no file yet: on
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get("switch.garten_wi_fi_repeater") is None
    assert hass.states.get("switch.garten_lights_only_when_watched").state == "on"
    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": "switch.garten_lights_only_when_watched"},
        blocking=True,
    )
    assert mock_device.http_requests[-1] == (
        "lights-only-when-watched",
        "PUT",
        "enabled=0\n",
    )
    assert hass.states.get("switch.garten_lights_only_when_watched").state == "off"
    entry = er.async_get(hass).async_get("switch.garten_lights_only_when_watched")
    assert entry.unique_id == f"{SERIAL}_lights_only_when_watched_enabled"


async def test_local_only(hass: HomeAssistant, mock_device, config_entry) -> None:
    """The local-only switch: the camera's boot writes enabled=0, so it starts off."""
    mock_device.addon_conf["local-only"] = "enabled=0\n"
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    entity_id = "switch.garten_local_only_mode_blocks_the_internet"
    assert hass.states.get(entity_id).state == "off"
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": entity_id}, blocking=True
    )
    assert mock_device.http_requests[-1] == ("local-only", "PUT", "enabled=1\n")
    assert hass.states.get(entity_id).state == "on"
