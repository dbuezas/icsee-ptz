"""Config flow: manual, discovery, reauth, reconfigure, options."""

from __future__ import annotations

from dataclasses import asdict
from unittest.mock import patch

import pytest

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.icsee_ptz.const import DOMAIN
from custom_components.icsee_ptz.coordinator import RETRY_BUDGET
from custom_components.icsee_ptz.device import AuthFailed, CannotConnect
from custom_components.icsee_ptz.discovery import DiscoveredCamera

from .conftest import SERIAL

CAMERA = DiscoveredCamera(
    host="192.0.2.10",
    port=34567,
    serial=SERIAL,
    name="camera_1234",
    mac="b4:fb:e3:00:00:01",
    channels=1,
)
LOGIN = {"name": "Garten", "username": "admin", "password": "secret"}


async def test_manual(hass: HomeAssistant, mock_device) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["step_id"] == "credentials"  # nothing discovered
    mock_device.connect_error = CannotConnect("x")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**LOGIN, "host": "192.0.2.10", "port": 34567}
    )
    assert result["errors"] == {"base": "cannot_connect"}
    mock_device.connect_error = AuthFailed("x")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**LOGIN, "host": "192.0.2.10", "port": 34567}
    )
    assert result["errors"] == {"base": "invalid_auth"}
    mock_device.connect_error = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**LOGIN, "host": "192.0.2.10", "port": 34567}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == SERIAL
    assert result["data"]["host"] == "192.0.2.10"
    assert result["data"]["channel_count"] == 1


async def test_channel_count_from_device(hass: HomeAssistant, mock_device) -> None:
    """A DVR's detected channel count (async_check) is stored (regression #70)."""
    mock_device.system_info = {**mock_device.system_info, "_channels": 8}
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**LOGIN, "host": "192.0.2.10", "port": 34567}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["channel_count"] == 8


async def test_pick_discovered(hass: HomeAssistant, mock_device) -> None:
    with patch(
        "custom_components.icsee_ptz.config_flow.async_discover", return_value=[CAMERA]
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
    assert result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"device": SERIAL}
    )
    assert result["step_id"] == "credentials"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], LOGIN)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["host"] == CAMERA.host


async def test_background_discovery(hass: HomeAssistant, mock_device) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_INTEGRATION_DISCOVERY},
        data=asdict(CAMERA),
    )
    assert result["step_id"] == "discovery_confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], LOGIN)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def _discovered_at(hass: HomeAssistant, host: str, open_hosts: set[str]):
    async def port_open(h: str, port: int) -> bool:
        return h in open_hosts

    with patch("custom_components.icsee_ptz.config_flow.async_port_open", port_open):
        return await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_INTEGRATION_DISCOVERY},
            data=asdict(CAMERA) | {"host": host},
        )


async def test_discovery_updates_ip(
    hass: HomeAssistant, mock_device, config_entry
) -> None:
    config_entry.add_to_hass(hass)
    # The old address stopped answering and the new one answers: follow it
    result = await _discovered_at(hass, "192.0.2.99", {"192.0.2.99"})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert config_entry.data["host"] == "192.0.2.99"


async def test_discovery_keeps_a_working_ip(
    hass: HomeAssistant, mock_device, config_entry
) -> None:
    """A camera on Ethernet and Wi-Fi is found at both, with DVRIP on one (#84)."""
    config_entry.add_to_hass(hass)
    # The set address still answers: keep it
    result = await _discovered_at(hass, "192.0.2.99", {"192.0.2.10", "192.0.2.99"})
    assert result["reason"] == "already_configured"
    assert config_entry.data["host"] == "192.0.2.10"
    # Neither answers (camera off): no reason to move
    result = await _discovered_at(hass, "192.0.2.99", set())
    assert result["reason"] == "already_configured"
    assert config_entry.data["host"] == "192.0.2.10"


async def test_discovery_picks_the_address_that_answers() -> None:
    from custom_components.icsee_ptz import discovery

    wifi = CAMERA.__class__(**asdict(CAMERA) | {"host": "192.0.2.6"})
    other = CAMERA.__class__(**asdict(CAMERA) | {"serial": "other"})

    async def port_open(host: str, port: int) -> bool:
        return host == CAMERA.host

    with patch.object(discovery, "async_port_open", port_open):
        assert await discovery._pick([wifi, CAMERA]) == CAMERA
        assert await discovery._pick([other]) == other  # one answer: no check


async def test_reauth(hass: HomeAssistant, mock_device, config_entry) -> None:
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"username": "admin", "password": "new"}
    )
    assert result["reason"] == "reauth_successful"
    await hass.async_block_till_done()
    assert config_entry.data["password"] == "new"


async def test_reconfigure(hass: HomeAssistant, mock_device, config_entry) -> None:
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "host": "192.0.2.50",
            "port": 34567,
            "username": "admin",
            "password": "secret",
        },
    )
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert config_entry.data["host"] == "192.0.2.50"


async def test_reconfigure_other_camera(
    hass: HomeAssistant, mock_device, config_entry
) -> None:
    config_entry.add_to_hass(hass)
    mock_device.system_info = {
        **mock_device.system_info,
        "SerialNo": "ffffffffffffffff",
    }
    result = await config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "host": "192.0.2.50",
            "port": 34567,
            "username": "admin",
            "password": "secret",
        },
    )
    assert result["reason"] == "wrong_device"


async def test_setup_auth_failed_starts_reauth(
    hass: HomeAssistant, mock_device, config_entry
) -> None:
    config_entry.add_to_hass(hass)
    mock_device.connect_error = AuthFailed("x")
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is config_entries.ConfigEntryState.SETUP_ERROR
    assert any(
        f["context"]["source"] == "reauth"
        for f in hass.config_entries.flow.async_progress()
    )


async def test_setup_offline_retries(
    hass: HomeAssistant, mock_device, config_entry
) -> None:
    config_entry.add_to_hass(hass)
    mock_device.connect_error = CannotConnect("x")
    await hass.config_entries.async_setup(config_entry.entry_id)
    assert config_entry.state is config_entries.ConfigEntryState.SETUP_RETRY


async def test_options(hass: HomeAssistant, setup_integration) -> None:
    result = await hass.config_entries.options.async_init(setup_integration.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"channel": 0, "step": 5, "preset": 1, "add_ptz_buttons_all_channels": False},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert setup_integration.options["step"] == 5


async def test_options_change_reloads_without_update_listener(
    hass: HomeAssistant, setup_integration
) -> None:
    """HA reloads on changed options itself; an update listener is deprecated."""
    assert not setup_integration.update_listeners
    with patch.object(hass.config_entries, "async_schedule_reload") as reload:
        result = await hass.config_entries.options.async_init(
            setup_integration.entry_id
        )
        await hass.config_entries.options.async_configure(
            result["flow_id"], {"channel": 0, "step": 7, "preset": 0}
        )
    reload.assert_called_once_with(setup_integration.entry_id)


async def test_setup_skips_names_the_camera_never_answers(
    hass: HomeAssistant, mock_device, config_entry
) -> None:
    """Some recorders never answer some names; that must not stop the setup (#69)."""
    config_entry.add_to_hass(hass)
    mock_device.no_answer = {"NetWork.DAS", "Camera.Param"}
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is config_entries.ConfigEntryState.LOADED
    assert mock_device.resets == 4  # two per name: before the retry and after it
    assert hass.states.get("switch.garten_cloud_access_server_das") is None
    assert hass.states.get("select.garten_day_night_mode") is None
    assert hass.states.get("switch.garten_rtsp_server") is not None
    # A never-answering name is retried on the next few polls (so a camera that
    # was merely busy at boot self-heals), then dropped so it is not asked forever.
    coordinator = config_entry.runtime_data.coordinator
    for _ in range(RETRY_BUDGET + 2):
        await coordinator.async_refresh()
    settled = mock_device.resets
    assert settled > 4  # it did retry
    for _ in range(3):
        await coordinator.async_refresh()
    assert mock_device.resets == settled  # but not forever


async def test_missing_config_recovers_without_restart(
    hass: HomeAssistant, mock_device, config_entry
) -> None:
    """A config the busy camera missed at boot is re-read on a later poll (#70).

    This is what left DVRs on an unplayable fallback stream until a restart.
    """
    config_entry.add_to_hass(hass)
    mock_device.no_answer = {"NetWork.RTSP"}
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    coordinator = config_entry.runtime_data.coordinator
    assert coordinator.data.get("NetWork.RTSP") is None  # missed at boot
    mock_device.no_answer = set()  # camera answers now
    await coordinator.async_refresh()
    assert coordinator.data.get("NetWork.RTSP") is not None  # recovered, no restart


async def test_setup_retries_when_camera_goes_away(
    hass: HomeAssistant, mock_device, config_entry
) -> None:
    config_entry.add_to_hass(hass)
    mock_device.offline = True
    await hass.config_entries.async_setup(config_entry.entry_id)
    assert config_entry.state is config_entries.ConfigEntryState.SETUP_RETRY


async def test_reauth_dropped_when_login_works_again(
    hass: HomeAssistant, setup_integration, mock_device
) -> None:
    def reauth_flows() -> list:
        return [
            f
            for f in hass.config_entries.flow.async_progress()
            if f["context"]["source"] == "reauth"
        ]

    mock_device.auth_failed = True
    mock_device.connected = False
    for cb in list(mock_device._connection_callbacks):
        cb()
    await hass.async_block_till_done()
    flows = reauth_flows()
    assert len(flows) == 1
    # the title needs both placeholders, or the frontend shows a format error
    assert flows[0]["context"]["title_placeholders"] == {
        "name": "Garten",
        "host": setup_integration.data["host"],
    }

    mock_device.auth_failed = False
    mock_device.connected = True
    for cb in list(mock_device._connection_callbacks):
        cb()
    await hass.async_block_till_done()
    assert not reauth_flows()


HASH = "aB3dE6gH"


@pytest.fixture
def logins(mock_device):
    """A camera that takes only the hash HASH. Lists the logins tried: is_hash."""
    tried: list[bool] = []

    class Camera:
        second_error: Exception = AuthFailed("x")

        def __init__(self, host, port, username, password, password_is_hash=False):
            tried.append(password_is_hash)
            self.ok = password_is_hash and password == HASH

        async def async_check(self):
            if self.ok:
                return mock_device.system_info
            raise self.second_error if tried[-1] else AuthFailed("x")

    with patch("custom_components.icsee_ptz.config_flow.ICSeeDevice", Camera):
        yield tried, Camera


async def _add(hass: HomeAssistant, password: str):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    return await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {**LOGIN, "password": password, "host": "192.0.2.10", "port": 34567},
    )


async def test_password_entered_as_hash(hass: HomeAssistant, logins) -> None:
    """The login from the ONVIF stream address: found once, then stored."""
    result = await _add(hass, HASH)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["password_is_hash"] is True
    assert logins[0] == [False, True]


@pytest.mark.parametrize(
    ("password", "second_error", "tried"),
    [
        ("wrong", AuthFailed("x"), [False]),  # can't be a hash: no second try
        ("wrong123", AuthFailed("x"), [False, True]),
        ("wrong123", CannotConnect("Ret 205"), [False, True]),
    ],
)
async def test_wrong_password_is_still_invalid_auth(
    hass: HomeAssistant, logins, password, second_error, tried
) -> None:
    logins[1].second_error = second_error
    result = await _add(hass, password)
    assert result["errors"] == {"base": "invalid_auth"}
    assert logins[0] == tried


async def test_reauth_and_reconfigure_update_password_is_hash(
    hass: HomeAssistant, mock_device, config_entry
) -> None:
    """A normal password entered later replaces a stored hash."""
    config_entry.add_to_hass(hass)
    login = {"username": "admin", "password": "secret"}
    for start, data in (
        (config_entry.start_reauth_flow, login),
        (config_entry.start_reconfigure_flow, {**login, "host": "192.0.2.10"}),
    ):
        hass.config_entries.async_update_entry(
            config_entry, data={**config_entry.data, "password_is_hash": True}
        )
        result = await start(hass)
        result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
        assert result["type"] is FlowResultType.ABORT
        await hass.async_block_till_done()
        assert config_entry.data["password_is_hash"] is False
