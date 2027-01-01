"""Local wake-up of battery cameras. The protocol tests are by @renurios (#108)."""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.exceptions import HomeAssistantError

from custom_components.icsee_ptz import device as device_module, wakeup
from custom_components.icsee_ptz.asyncio_dvrip import DVRIPCam
from custom_components.icsee_ptz.device import AuthFailed, CannotConnect, ICSeeDevice
from custom_components.icsee_ptz.wake_protocol import (
    FRAME_SIZES,
    identifier,
    registration_reply,
    registration_tag,
    request_reply,
    wake_request,
)
from custom_components.icsee_ptz.wakeup import DATA_WAKEUP

from .conftest import SERIAL as SERIAL_TEXT

SERIAL = SERIAL_TEXT.encode()
TAG = bytes(range(13))
BUTTON = "button.garten_wake_up"


def frame(command, serial=SERIAL, tag=TAG):
    p = bytearray(FRAME_SIZES[command])
    p[:4], p[12:28] = command, serial
    if command == b"M1GQ":
        p[47:60] = tag
    return bytes(p)


def test_exact_frame_layout():
    assert identifier(frame(b"M1GQ")) == SERIAL
    assert registration_tag(frame(b"M1GQ")) == TAG
    assert wake_request(TAG) == (
        bytes.fromhex("4d315751100030303030303040786d") + TAG + bytes(36)
    )
    assert len(registration_reply(SERIAL)) == 52
    assert len(request_reply(SERIAL)) == 48
    assert registration_reply(SERIAL)[12:28] == SERIAL
    assert request_reply(SERIAL)[12:28] == SERIAL
    with pytest.raises(ValueError):
        wake_request(b"short")


@pytest.fixture
def port(socket_enabled, unused_tcp_port_factory):
    port = unused_tcp_port_factory()
    with patch.object(wakeup, "WAKEUP_PORT", port):
        yield port


@pytest.fixture
async def entry(hass, mock_device, config_entry, port):
    """The camera with the option on. Not set up yet."""
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry, options={**config_entry.options, "local_wakeup": True}
    )
    yield config_entry
    if DATA_WAKEUP in hass.data:
        await hass.config_entries.async_remove(config_entry.entry_id)
        await hass.async_block_till_done()
        assert not hass.data[DATA_WAKEUP].running


class Standby:
    """A sleeping camera."""

    async def connect(self, port):
        self.reader, self.writer = await asyncio.open_connection("127.0.0.1", port)
        return self

    async def read(self, size):
        return await asyncio.wait_for(self.reader.readexactly(size), 2)

    async def register(self, tag=TAG):
        request = frame(b"M1GQ", tag=tag)
        self.writer.write(request[:7])  # in two parts
        await self.writer.drain()
        await asyncio.sleep(0.01)
        self.writer.write(request[7:])
        assert await self.read(52) == registration_reply(SERIAL)

    async def heartbeat(self):
        self.writer.write(frame(b"M1HB"))
        self.writer.write(frame(b"M1RQ"))  # answered: the heartbeat was read too
        assert await self.read(48) == request_reply(SERIAL)

    async def close(self):
        self.writer.close()
        await self.writer.wait_closed()


@pytest.fixture
async def standby(port):
    cameras = []

    async def connect():
        cameras.append(await Standby().connect(port))
        return cameras[-1]

    yield connect
    for camera in cameras:
        await camera.close()


async def setup(hass, entry):
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def press(hass):
    await hass.services.async_call(
        "button", "press", {"entity_id": BUTTON}, blocking=True
    )


async def test_off_by_default(hass, port, setup_integration):
    assert hass.states.get(BUTTON) is None
    assert not hass.data[DATA_WAKEUP].running


async def test_button_wakes_with_the_latest_tag(hass, mock_device, entry, standby):
    await setup(hass, entry)
    mock_device.is_connected = False
    camera = await standby()
    await camera.register()
    with pytest.raises(HomeAssistantError) as err:  # no heartbeat yet
        await press(hass)
    assert err.value.translation_key == "wakeup_no_standby"
    assert mock_device.woken == 0

    await camera.heartbeat()
    await press(hass)
    assert await camera.read(64) == wake_request(TAG)
    assert mock_device.woken == 1

    fresh = b"new_session_1"
    await camera.register(fresh)
    await camera.heartbeat()
    await press(hass)
    assert await camera.read(64) == wake_request(fresh)


async def test_button_is_available_while_the_camera_sleeps(hass, mock_device, entry):
    await setup(hass, entry)
    mock_device.is_connected = False
    for cb in list(mock_device._connection_callbacks):
        cb()
    await hass.async_block_till_done()
    assert hass.states.get("button.garten_ptz_up").state == "unavailable"
    assert hass.states.get(BUTTON).state != "unavailable"


async def test_expired_or_closed_connection(hass, mock_device, entry, standby):
    await setup(hass, entry)
    camera = await standby()
    await camera.register()
    await camera.heartbeat()
    server = hass.data[DATA_WAKEUP]
    with patch.object(wakeup, "SESSION_EXPIRY", -1):
        assert not await server.async_wake(SERIAL_TEXT)
    await camera.close()
    await asyncio.sleep(0.05)
    assert not await server.async_wake(SERIAL_TEXT)


async def test_unknown_camera_and_garbage_are_refused(hass, entry, standby):
    await setup(hass, entry)
    for data in (frame(b"M1GQ", serial=b"UNKNOWN-00000001"), b"GET / HTTP/1.1\r\n\r\n"):
        camera = await standby()
        camera.writer.write(data)
        try:
            assert await asyncio.wait_for(camera.reader.read(1), 2) == b""
        except ConnectionResetError:
            pass


async def test_setup_wakes_a_sleeping_camera(hass, mock_device, entry, standby):
    """Home Assistant started while the camera sleeps."""
    mock_device.connect_error = CannotConnect("asleep")
    await setup(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    # the server stays up between the attempts, so the camera can come to it
    camera = await standby()
    await camera.register()
    await camera.heartbeat()
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert await camera.read(64) == wake_request(TAG)
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get(BUTTON)


async def test_setup_does_not_wake_again_and_again(hass, mock_device, entry, standby):
    mock_device.connect_error = CannotConnect("wrong address")
    mock_device.wake_error = CannotConnect("wrong address")
    await setup(hass, entry)
    camera = await standby()
    await camera.register()
    await camera.heartbeat()
    for _ in range(3):
        await hass.config_entries.async_reload(entry.entry_id)
    assert mock_device.woken == 1
    # the button is not limited
    assert await hass.data[DATA_WAKEUP].async_wake(SERIAL_TEXT)


@pytest.mark.parametrize("how", ["option", "disable"])
async def test_server_stops_when_no_camera_wants_it(hass, entry, standby, how):
    await setup(hass, entry)
    server = hass.data[DATA_WAKEUP]
    camera = await standby()
    await camera.register()
    assert server.running
    if how == "option":
        hass.config_entries.async_update_entry(
            entry, options={**entry.options, "local_wakeup": False}
        )
    else:
        await hass.config_entries.async_set_disabled_by(
            entry.entry_id, ConfigEntryDisabler.USER
        )
    await hass.async_block_till_done()
    assert not server.running
    assert await asyncio.wait_for(camera.reader.read(1), 2) == b""


async def test_port_in_use(hass, mock_device, entry, port, caplog):
    other = await asyncio.start_server(lambda r, w: w.close(), "0.0.0.0", port)
    try:
        await setup(hass, entry)
        assert entry.state is ConfigEntryState.LOADED  # the camera works anyway
        assert caplog.text.count("Cannot listen on TCP port") == 1
        mock_device.is_connected = False
        with pytest.raises(HomeAssistantError) as err:
            await press(hass)
        assert err.value.translation_key == "wakeup_no_server"
    finally:
        other.close()
        await other.wait_closed()


async def test_poll_soon_after_reconnect(hass, mock_device, setup_integration):
    coordinator = setup_integration.runtime_data.coordinator
    mock_device.offline = True
    await coordinator.async_refresh()
    assert not coordinator.last_update_success
    mock_device.offline = False
    for cb in list(mock_device._connection_callbacks):
        cb()
    await hass.async_block_till_done()
    assert coordinator.last_update_success


# ---- ICSeeDevice.async_wait_awake -------------------------------------------


@pytest.fixture
def waking(monkeypatch):
    monkeypatch.setattr(device_module, "WAKE_RETRY_INTERVAL", 0)
    monkeypatch.setattr(device_module, "WAKE_TIMEOUT", 0.2)
    return ICSeeDevice("192.0.2.10", 34567, "admin", "")


async def test_wait_awake_retries_until_the_login_works(waking):
    waking.async_connect = AsyncMock(
        side_effect=[CannotConnect("no route"), AuthFailed("booting"), None]
    )
    await waking.async_wait_awake()
    assert waking.async_connect.await_count == 3


async def test_wait_awake_gives_up(waking):
    waking.async_connect = AsyncMock(side_effect=CannotConnect("asleep"))
    with pytest.raises(CannotConnect):
        await waking.async_wait_awake()
    waking.async_connect = AsyncMock(side_effect=AuthFailed("wrong password"))
    with pytest.raises(AuthFailed):
        await waking.async_wait_awake()
    assert waking.async_connect.await_count == 3


async def test_wait_awake_replaces_dead_connections(waking):
    """The camera fell asleep without closing them, so they still look open."""
    alarm = waking.dvrip_alarm = DVRIPCam("192.0.2.10")
    alarm.socket_writer = AsyncMock()
    alarm.close = lambda: closed.append(True)
    closed = []
    waking.connected = True
    waking.async_get_system_info = AsyncMock(side_effect=CannotConnect("No reply"))
    waking.async_connect = AsyncMock()
    await waking.async_wait_awake()
    assert closed == [True]
    assert not waking.connected  # so the reconnect is announced
    waking.async_connect.assert_awaited_once()


async def test_wait_awake_stops_when_unloaded(waking):
    waking.async_connect = AsyncMock(side_effect=lambda: waking.close())
    with pytest.raises(CannotConnect):
        await waking.async_wait_awake()
    waking.async_connect.assert_awaited_once()
