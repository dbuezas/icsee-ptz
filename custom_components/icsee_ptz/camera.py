"""Camera entities, played by Home Assistant's built-in go2rtc.

The built-in go2rtc has no DVRIP module, so the video comes from the camera's
RTSP server. A repair issue asks to turn it on when it is off.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from homeassistant.components.camera import Camera, CameraEntityFeature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_CHANNEL_COUNT, DOMAIN
from .coordinator import ICSeeConfigEntry, ICSeeCoordinator
from .entity import ICSeeEntity

PARALLEL_UPDATES = 0

STREAMS = (("main", 0), ("sub", 1))  # (translation/unique key, stream number)


def _rtsp(coordinator: ICSeeCoordinator) -> dict[str, Any] | None:
    return coordinator.channel_value("NetWork.RTSP", 0)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ICSeeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        ICSeeCamera(coordinator, stream, subtype, channel)
        for channel in range(entry.data.get(CONF_CHANNEL_COUNT, 1))
        for stream, subtype in STREAMS
    )

    issue_id = f"rtsp_disabled_{entry.entry_id}"

    @callback
    def _check_rtsp() -> None:
        rtsp = _rtsp(coordinator)
        if rtsp is not None and not rtsp.get("IsServer"):
            ir.async_create_issue(
                hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="rtsp_disabled",
                translation_placeholders={"name": entry.title},
            )
        else:
            ir.async_delete_issue(hass, DOMAIN, issue_id)

    _check_rtsp()
    entry.async_on_unload(coordinator.async_add_listener(_check_rtsp))
    entry.async_on_unload(lambda: ir.async_delete_issue(hass, DOMAIN, issue_id))


class ICSeeCamera(ICSeeEntity, Camera):
    _attr_supported_features = CameraEntityFeature.STREAM

    def __init__(
        self, coordinator: ICSeeCoordinator, stream: str, subtype: int, channel: int
    ) -> None:
        ICSeeEntity.__init__(self, coordinator, f"camera_{stream}_{channel}", channel)
        Camera.__init__(self)
        self._attr_translation_key = f"{stream}_stream"
        self._subtype = subtype
        self._rtsp_on = self._rtsp_enabled()

    def _rtsp_enabled(self) -> bool | None:
        rtsp = _rtsp(self.coordinator)
        return None if rtsp is None else bool(rtsp.get("IsServer"))

    @callback
    def _handle_coordinator_update(self) -> None:
        if (rtsp_on := self._rtsp_enabled()) != self._rtsp_on:
            self._rtsp_on = rtsp_on
            # Home Assistant picks the player (go2rtc) only when the camera is
            # added; ask it again now that the stream source changed
            self.hass.async_create_task(self.async_refresh_providers())
        super()._handle_coordinator_update()

    @property
    def available(self) -> bool:
        rtsp = _rtsp(self.coordinator)
        return self.device.is_connected and (rtsp is None or bool(rtsp.get("IsServer")))

    @property
    def use_stream_for_stills(self) -> bool:
        # Snapshots come from the stream (via go2rtc); OPSNAP is not supported by many cameras
        return True

    @property
    def _stream(self) -> int:
        # Multi-lens cameras have a sub stream for the first lens only: for the
        # others it shows the first lens or nothing (#79). Their sub camera plays
        # the main stream. Recorders (not IPC) have a sub stream on every channel
        if self.device.device_type == "IPC" and self.channel > 0:
            return 0
        return self._subtype

    async def stream_source(self) -> str | None:
        device = self.device
        rtsp = _rtsp(self.coordinator)
        if rtsp is None:
            # Camera without an RTSP config: only an external go2rtc can play this
            user = quote(device.username, safe="")
            password = quote(device.password, safe="")
            return (
                f"dvrip://{user}:{password}@{device.host}:{device.port}"
                f"?channel={self.channel}&subtype={self._stream}"
            )
        if not rtsp.get("IsServer"):
            return None
        port = (rtsp.get("Server") or {}).get("Port") or 554
        # XM RTSP path. Cameras count lenses from 0 (a 3-lens camera has 0, 1 and
        # 2; one-lens cameras ignore the number, #79). Recorders are left counting
        # from 1. The camera does not decode %XX here, so the login goes in as is (#73)
        first = 0 if device.device_type == "IPC" else 1
        return (
            f"rtsp://{device.host}:{port}/user={device.username}"
            f"&password={device.password}"
            f"&channel={self.channel + first}&stream={self._stream}.sdp?real_stream"
        )

    async def async_camera_image(
        self, width: int | None = None, height: int | None = None
    ) -> bytes | None:
        return None
