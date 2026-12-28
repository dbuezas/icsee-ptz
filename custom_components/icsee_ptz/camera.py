"""Camera entities, played by Home Assistant's go2rtc.

The built-in go2rtc has no DVRIP module, so the video comes from the camera's
RTSP server. When it is off, a full go2rtc plays DVRIP instead; without one,
a repair issue offers both ways.

Multi-lens cameras send every RTSP viewer the first lens as soon as two are
open (#79), so their lenses use DVRIP when the go2rtc Home Assistant uses can
play it (a full go2rtc set with `go2rtc: url:`). Otherwise a repair issue says how.
Cameras without an RTSP server always use DVRIP, with a repair issue when the
go2rtc can't play it.

Recordings (camera.record) and HLS use Home Assistant's own ffmpeg, which has no
DVRIP, and recordings drop the cameras' G.711 sound (#79). With a full go2rtc,
the camera gives them go2rtc's copy of the stream, with AAC sound, for RTSP
cameras too. It comes as MPEG-TS over HTTP, not RTSP: Home Assistant gives an
RTSP source 5 s to answer, and go2rtc takes longer to open a lens without a
microphone, because it waits 5 s for the sound (#79). Other sources get 30 s.

Some multi-lens cameras have one microphone, heard on the first lens only (#79).
The other lenses play a go2rtc stream that adds the first lens's sound. go2rtc
takes each track from the first source that has it, so a lens with its own sound
keeps it.

One connection per video. go2rtc opens its own connection to the camera for
every stream name, even when two streams have the same source, and a camera
takes only a few connections (#79: a lens stopped recording). So with a full
go2rtc, each video of the camera (lens + stream number) gets one go2rtc stream,
the "feed", which alone talks to the camera. Everything else reads the feed
from go2rtc over RTSP: Home Assistant's own stream of the entity, the AAC copy
for recordings, and the other lenses for the sound. A stream is only added when
go2rtc lacks it or it was added with other sources: adding it again makes go2rtc
replace it with a new one, while the old one keeps its viewers and its
connections.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any
from urllib.parse import quote, urlparse

import aiohttp

from homeassistant.components.camera import Camera, CameraEntityFeature
from homeassistant.components.camera.prefs import get_dynamic_camera_stream_settings
from homeassistant.components.camera.webrtc import DATA_WEBRTC_PROVIDERS
from homeassistant.components.stream import (
    CONF_USE_WALLCLOCK_AS_TIMESTAMPS,
    Stream,
    create_stream,
)
from homeassistant.const import CONF_UNIQUE_ID
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_CHANNEL_COUNT, DOMAIN
from .coordinator import ICSeeConfigEntry, ICSeeCoordinator
from .entity import ICSeeEntity

_LOGGER = logging.getLogger(__name__)

PARALLEL_UPDATES = 0

GO2RTC_RTSP_PORT = 8554  # go2rtc's default RTSP server port
# Home Assistant gives its built-in go2rtc this address, but listens on a unix
# socket: nothing else can open streams there (#104)
BUILT_IN_GO2RTC_URL = "http://localhost:11984"

STREAMS = (("main", 0), ("sub", 1))  # (translation/unique key, stream number)


def _rtsp(coordinator: ICSeeCoordinator) -> dict[str, Any] | None:
    return coordinator.channel_value("NetWork.RTSP", 0)


def _multi_lens(coordinator: ICSeeCoordinator) -> bool:
    # Recorders (not IPC) serve each channel over RTSP on its own (#70)
    return (
        coordinator.device.device_type == "IPC"
        and coordinator.config_entry.data.get(CONF_CHANNEL_COUNT, 1) > 1
    )


def _plays_dvrip(hass: HomeAssistant, coordinator: ICSeeCoordinator) -> bool:
    if coordinator.device.password_is_hash:
        return False  # go2rtc would hash it again, and the camera refuses that
    # Asks the same players (go2rtc) that Home Assistant then picks for the camera
    return any(
        provider.async_is_supported("dvrip://")
        for provider in hass.data.get(DATA_WEBRTC_PROVIDERS, ())
    )


def _go2rtc_server(hass: HomeAssistant) -> tuple[str, aiohttp.ClientSession] | None:
    """URL and session of the go2rtc set with `go2rtc: url:` (go2rtc's own data).

    None for the built-in go2rtc, which is in the same data.
    """
    config = hass.data.get("go2rtc")
    url = getattr(config, "url", None)
    session = getattr(config, "session", None)
    if not url or not session or urlparse(url).scheme not in ("http", "https"):
        return None
    if url.rstrip("/") == BUILT_IN_GO2RTC_URL:
        return None
    return url, session


class _Go2rtcStreams:
    """The streams this integration added to the full go2rtc, and their sources.

    go2rtc's API hides the login in the sources it lists, and shows a running
    ffmpeg: source by another address, so the sources can't be compared with
    what go2rtc lists. Only this integration adds these streams, so it
    remembers what it added.
    """

    def __init__(self) -> None:
        self.lock = asyncio.Lock()  # so two entities don't both add one stream
        self.added: dict[tuple[str, str], list[str]] = {}  # (go2rtc url, name)


def _go2rtc_streams(hass: HomeAssistant) -> _Go2rtcStreams:
    return hass.data.setdefault(f"{DOMAIN}_go2rtc_streams", _Go2rtcStreams())


def _uses_dvrip(hass: HomeAssistant, coordinator: ICSeeCoordinator) -> bool:
    rtsp = _rtsp(coordinator)
    if rtsp is None:
        return True  # no RTSP server at all
    if not rtsp.get("IsServer") or _multi_lens(coordinator):
        return _plays_dvrip(hass, coordinator)  # RTSP is off or shows the wrong lens
    return False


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

    @callback
    def _wanted_issues() -> dict[str, bool]:
        rtsp = _rtsp(coordinator)
        dvrip = _uses_dvrip(hass, coordinator)
        # A camera busy at boot may miss the RTSP config: only cameras that also
        # report no RTSP ability have no RTSP server
        no_rtsp = rtsp is None and not coordinator.ability(
            "SystemFunction.NetServerFunction.NetRTSP"
        )
        return {
            "rtsp_disabled": not dvrip and not rtsp.get("IsServer"),
            "multi_lens_needs_go2rtc": _multi_lens(coordinator) and not dvrip,
            "no_rtsp_needs_go2rtc": no_rtsp and not _plays_dvrip(hass, coordinator),
        }

    @callback
    def _check_issues() -> None:
        for key, on in _wanted_issues().items():
            issue_id = f"{key}_{entry.entry_id}"
            if on:
                ir.async_create_issue(
                    hass,
                    DOMAIN,
                    issue_id,
                    is_fixable=False,
                    severity=ir.IssueSeverity.WARNING,
                    translation_key=key,
                    translation_placeholders={"name": entry.title},
                )
            else:
                ir.async_delete_issue(hass, DOMAIN, issue_id)

    @callback
    def _delete_issues() -> None:
        for key in _wanted_issues():
            ir.async_delete_issue(hass, DOMAIN, f"{key}_{entry.entry_id}")

    _check_issues()
    entry.async_on_unload(coordinator.async_add_listener(_check_issues))
    entry.async_on_unload(_delete_issues)


class ICSeeCamera(ICSeeEntity, Camera):
    _attr_supported_features = CameraEntityFeature.STREAM

    def __init__(
        self, coordinator: ICSeeCoordinator, stream: str, subtype: int, channel: int
    ) -> None:
        ICSeeEntity.__init__(self, coordinator, f"camera_{stream}_{channel}", channel)
        Camera.__init__(self)
        self._attr_translation_key = f"{stream}_stream"
        self._subtype = subtype
        self._source_kind: tuple[bool, bool] | None = None

    def _kind(self) -> tuple[bool, bool]:
        """What the stream source depends on: (DVRIP, RTSP server on)."""
        rtsp = _rtsp(self.coordinator) or {}
        return _uses_dvrip(self.hass, self.coordinator), bool(rtsp.get("IsServer"))

    async def async_added_to_hass(self) -> None:
        self._source_kind = self._kind()
        await super().async_added_to_hass()

    @callback
    def _handle_coordinator_update(self) -> None:
        if (kind := self._kind()) != self._source_kind:
            self._source_kind = kind
            if self.stream:  # recordings and HLS: start again from the new source
                self.hass.async_create_task(self.stream.stop())
                self.stream = None
            # Home Assistant picks the player (go2rtc) only when the camera is
            # added; ask it again now that the stream source changed
            self.hass.async_create_task(self.async_refresh_providers())
        super()._handle_coordinator_update()

    @property
    def available(self) -> bool:
        dvrip, rtsp_on = self._kind()
        return self.device.is_connected and (dvrip or rtsp_on)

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

    def _dvrip(self, channel: int, subtype: int) -> str:
        device = self.device
        user = quote(device.username, safe="")
        password = quote(device.password, safe="")
        return (
            f"dvrip://{user}:{password}@{device.host}:{device.port}"
            f"?channel={channel}&subtype={subtype}"
        )

    def _feed_name(self, channel: int, subtype: int) -> str:
        serial = self.coordinator.config_entry.data[CONF_UNIQUE_ID]
        return f"{DOMAIN}_{serial}_ch{channel}_s{subtype}"

    async def stream_source(self) -> str | None:
        """The camera's address, or with a full go2rtc, its feed there."""
        if not (source := self._camera_source()):
            return None
        sources = [source]
        if (
            self.channel
            and _multi_lens(self.coordinator)
            and _uses_dvrip(self.hass, self.coordinator)
        ):
            # The first lens's sub stream brings the sound, if this lens has none
            sound = await self._go2rtc_rtsp(self._feed_name(0, 1), [self._dvrip(0, 1)])
            if not sound:
                return source  # go2rtc is not reachable: the lens alone
            sources.append(sound)
        feed = self._feed_name(self.channel, self._stream)
        return await self._go2rtc_rtsp(feed, sources) or source

    def _camera_source(self) -> str | None:
        """The camera's own address of this stream: DVRIP or RTSP."""
        device = self.device
        rtsp = _rtsp(self.coordinator)
        if _uses_dvrip(self.hass, self.coordinator):
            # Only a full go2rtc can play this (the built-in one has no DVRIP)
            return self._dvrip(self.channel, self._stream)
        if not rtsp or not rtsp.get("IsServer"):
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

    async def async_create_stream(self) -> Stream | None:
        if not _go2rtc_server(self.hass):
            # Straight from the camera, whose timestamps step back by a few frames
            # now and then. Home Assistant drops those frames, which breaks the
            # picture until the next keyframe: use the arrival time instead
            self.stream_options[CONF_USE_WALLCLOCK_AS_TIMESTAMPS] = True
            return await super().async_create_stream()
        if not self._create_stream_lock:
            self._create_stream_lock = asyncio.Lock()
        async with self._create_stream_lock:
            if not self.stream:
                source = await self._go2rtc_recording_source()
                if not source and not self._kind()[0]:
                    source = await self.stream_source()  # RTSP, without sound
                if not source:
                    return None
                self.stream = create_stream(
                    self.hass,
                    source,
                    options=self.stream_options,
                    dynamic_stream_settings=await get_dynamic_camera_stream_settings(
                        self.hass, self.entity_id
                    ),
                    stream_label=self.entity_id,
                )
                self.stream.set_update_callback(self.async_write_ha_state)
            return self.stream

    async def _go2rtc_recording_source(self) -> str | None:
        """This stream as MPEG-TS from go2rtc, with the sound turned into AAC."""
        server = _go2rtc_server(self.hass)
        if not server or not (source := await self.stream_source()):
            return None
        # One per video, like the feed: the main and sub entities of a lens can
        # play the same one
        feed = self._feed_name(self.channel, self._stream)
        name = f"{feed}_aac"
        # The second source makes the AAC sound from the feed when asked for. Not
        # from this stream itself: go2rtc would then reconnect the first source to
        # add the sound, which can fail and leave the recording silent (#79)
        if not await self._go2rtc_rtsp(name, [source, f"ffmpeg:{feed}#audio=aac"]):
            return None
        # MPEG-TS asks go2rtc for H.264/H.265 video and AAC sound
        return f"{server[0].rstrip('/')}/api/stream.ts?src={quote(name, safe='')}"

    async def _go2rtc_rtsp(self, name: str, sources: list[str]) -> str | None:
        """Make sure the full go2rtc has this stream; return its RTSP address."""
        if not (server := _go2rtc_server(self.hass)):
            return None
        url, session = server
        api = f"{url.rstrip('/')}/api/streams"
        timeout = aiohttp.ClientTimeout(total=10)
        streams = _go2rtc_streams(self.hass)
        try:
            async with streams.lock:
                async with session.get(api, timeout=timeout) as resp:
                    resp.raise_for_status()
                    listed = await resp.json() or {}
                # Missing (go2rtc lost it) or added with other sources
                if name not in listed or streams.added.get((url, name)) != sources:
                    async with session.put(
                        api,
                        params=[("name", name), *(("src", src) for src in sources)],
                        timeout=timeout,
                    ) as resp:
                        resp.raise_for_status()
                    streams.added[(url, name)] = sources
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            _LOGGER.warning(
                "%s: go2rtc did not add the stream: %s", self.entity_id, err
            )
            return None
        return f"rtsp://{urlparse(url).hostname}:{GO2RTC_RTSP_PORT}/{name}"

    async def async_camera_image(
        self, width: int | None = None, height: int | None = None
    ) -> bytes | None:
        return None
