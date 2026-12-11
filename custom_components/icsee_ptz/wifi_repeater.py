"""The Wi-Fi repeater add-on, set over the add-on web app's HTTP API.

GET /addon/wifi-repeater answers its config file (key=value lines); PUT with
some key=value lines sets those keys and answers the whole new file. Both log in
with HTTP Basic "admin:<sofia hash of the camera password>".
"""

from __future__ import annotations

from datetime import timedelta
import logging

import aiohttp

from homeassistant.const import CONF_UNIQUE_ID
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
    DataUpdateCoordinator,
    UpdateFailed,
)

from .asyncio_dvrip import DVRIPCam
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

HTTP_PORT = 80
PATH = "/addon/wifi-repeater"
POLL_INTERVAL = timedelta(seconds=60)
TIMEOUT = aiohttp.ClientTimeout(total=5)

KEY_ENABLED = "enabled"
KEY_SSID = "ssid"
KEY_PASS = "pass"


def parse_conf(text: str) -> dict[str, str]:
    """The key=value lines of an add-on config file (other lines are skipped)."""
    conf = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and key:
            conf[key] = value
    return conf


def format_conf(changes: dict[str, str]) -> str:
    """The body of a PUT: one key=value line per change."""
    for key, value in changes.items():
        if "=" in key or any(c in key + value for c in "\r\n"):
            raise ValueError(f"invalid line for {key}")
    return "".join(f"{key}={value}\n" for key, value in changes.items())


def is_enabled(conf: dict[str, str]) -> bool:
    """A missing "enabled" key means enabled."""
    return conf.get(KEY_ENABLED, "1").strip() != "0"


class WifiRepeaterCoordinator(DataUpdateCoordinator[dict[str, str]]):
    """Polls the repeater config of one camera."""

    def __init__(self, hass: HomeAssistant, entry, host: str, password: str) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title} Wi-Fi repeater",
            update_interval=POLL_INTERVAL,
        )
        self._url = f"http://{host}:{HTTP_PORT}{PATH}"
        hashed = DVRIPCam.sofia_hash(None, password)
        self._auth = aiohttp.BasicAuth("admin", hashed)

    async def _request(self, method: str, body: str | None = None) -> tuple[int, str]:
        session = async_get_clientsession(self.hass)
        async with session.request(
            method,
            self._url,
            data=body.encode() if body is not None else None,
            headers={"Content-Type": "text/plain"} if body is not None else None,
            auth=self._auth,
            timeout=TIMEOUT,
        ) as resp:
            text = await resp.text(errors="replace")
            if resp.status == 200 and resp.content_type != "text/plain":
                return 404, ""  # another web server (e.g. the stock web page)
            return resp.status, text

    async def async_probe(self) -> bool:
        """True (with the first data set) if the camera has the add-on."""
        try:
            status, text = await self._request("GET")
        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            _LOGGER.debug("%s: no Wi-Fi repeater add-on: %s", self.name, err)
            return False
        if status == 401:
            _LOGGER.warning("%s: the add-on web app refused the login", self.name)
        if status != 200:
            return False
        self.async_set_updated_data(parse_conf(text))
        return True

    async def _async_update_data(self) -> dict[str, str]:
        try:
            status, text = await self._request("GET")
        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="cannot_connect"
            ) from err
        if status != 200:
            raise UpdateFailed(f"HTTP {status}")
        return parse_conf(text)

    async def async_write(self, changes: dict[str, str]) -> None:
        """Set some keys; the answer is the whole new file."""
        try:
            status, text = await self._request("PUT", format_conf(changes))
        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="cannot_connect"
            ) from err
        if status == 401:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            )
        if status != 200:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={
                    "config": "wifi-repeater",
                    "ret": str(status),
                },
            )
        self.async_set_updated_data(parse_conf(text))


class WifiRepeaterEntity(CoordinatorEntity[WifiRepeaterCoordinator]):
    """An entity of the repeater add-on, on the camera's device."""

    _attr_has_entity_name = True
    key: str

    def __init__(self, coordinator: WifiRepeaterCoordinator) -> None:
        super().__init__(coordinator)
        serial = coordinator.config_entry.data[CONF_UNIQUE_ID]
        self._attr_unique_id = f"{serial}_wifi_repeater_{self.key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, serial)})

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data is not None
