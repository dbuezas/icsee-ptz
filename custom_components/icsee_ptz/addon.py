"""Firmware add-ons with settings, set over the add-on web app's HTTP API.

GET /addon/NAME answers the add-on's config file (key=value lines); PUT with
some key=value lines sets those keys and answers the whole new file. Both log in
with HTTP Basic "admin:<sofia hash of the camera password>", so only an entry
that logs in as admin uses it. The web app serves it on port 80 (the firmware's
default; a camera built with another WEBAPP_PORT gets no add-on entities).
"""

from __future__ import annotations

from datetime import datetime, timedelta
import logging

import aiohttp

from homeassistant.const import CONF_UNIQUE_ID
from homeassistant.core import CALLBACK_TYPE, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
    DataUpdateCoordinator,
    UpdateFailed,
)

from .asyncio_dvrip import DVRIPCam
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

HTTP_PORT = 80
POLL_INTERVAL = timedelta(seconds=60)
PROBE_AGAIN = 300  # s, when the web app did not answer at setup
TIMEOUT = aiohttp.ClientTimeout(total=5)

WIFI_REPEATER = "wifi-repeater"
LIGHTS_ONLY_WHEN_WATCHED = "lights-only-when-watched"
LOCAL_ONLY = "local-only"
ADDONS = (WIFI_REPEATER, LIGHTS_ONLY_WHEN_WATCHED, LOCAL_ONLY)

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
    """As the add-ons read it: on unless "enabled" is exactly 0 (missing means on)."""
    return conf.get(KEY_ENABLED, "1") != "0"


class AddonCoordinator(DataUpdateCoordinator[dict[str, str]]):
    """Polls the config of one add-on of one camera."""

    def __init__(
        self, hass: HomeAssistant, entry, host: str, password: str, addon: str
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title} {addon}",
            update_interval=POLL_INTERVAL,
        )
        self.addon = addon
        self._url = f"http://{host}:{HTTP_PORT}/addon/{addon}"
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

    async def async_probe(self) -> bool | None:
        """Does the camera have the add-on? True (with the first data set) or False;
        None when the web app did not answer clearly (refused while it restarts, busy,
        timed out)."""
        try:
            status, text = await self._request("GET")
        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            _LOGGER.debug("%s: add-on unknown: %s", self.name, err)
            return None
        if status >= 500:
            return None
        if status == 401:
            _LOGGER.warning("%s: the add-on web app refused the login", self.name)
        if status != 200:
            return False
        self.async_set_updated_data(parse_conf(text))
        return True

    def async_probe_later(self) -> CALLBACK_TYPE:
        """Asks again every few minutes until the answer is clear; once the add-on is
        found, reloads the entry so its entities appear. Returns the cancel function."""
        cancel: CALLBACK_TYPE
        stopped = False

        async def again(_now: datetime) -> None:
            nonlocal cancel
            found = await self.async_probe()
            if stopped:  # the entry unloaded during the probe
                return
            if found is None:
                cancel = async_call_later(self.hass, PROBE_AGAIN, again)
            elif found:
                self.hass.config_entries.async_schedule_reload(
                    self.config_entry.entry_id
                )

        def stop() -> None:
            nonlocal stopped
            stopped = True
            cancel()

        cancel = async_call_later(self.hass, PROBE_AGAIN, again)
        return stop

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
                    "config": self.addon,
                    "ret": str(status),
                },
            )
        self.async_set_updated_data(parse_conf(text))


class AddonEntity(CoordinatorEntity[AddonCoordinator]):
    """An entity of an add-on (one key of its config), on the camera's device."""

    _attr_has_entity_name = True
    key: str

    def __init__(self, coordinator: AddonCoordinator) -> None:
        super().__init__(coordinator)
        serial = coordinator.config_entry.data[CONF_UNIQUE_ID]
        slug = coordinator.addon.replace("-", "_")
        self._attr_unique_id = f"{serial}_{slug}_{self.key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, serial)})

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data is not None
