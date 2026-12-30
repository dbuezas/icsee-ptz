"""Local wake-up of battery cameras.

A sleeping battery camera keeps one small TCP connection open to the cloud
(port 6612), and the cloud wakes the camera over it. If the router redirects
that connection to Home Assistant, this server can do the same. Found and first
written by @renurios (#108); see LOCAL-WAKEUP.md.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging

from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
)
from homeassistant.const import CONF_UNIQUE_ID, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.util.hass_dict import HassKey

from .const import CONF_LOCAL_WAKEUP, DOMAIN
from .wake_protocol import (
    FRAME_SIZES,
    identifier,
    registration_reply,
    registration_tag,
    request_reply,
    wake_request,
)

_LOGGER = logging.getLogger(__name__)

WAKEUP_PORT = 6612
READ_TIMEOUT = 240  # seconds without any frame before a connection is dropped
SESSION_EXPIRY = 180  # seconds since the last heartbeat
# Home Assistant retries a failed setup about every minute. Do not wake the camera
# each time, or e.g. a wrong IP address would empty its battery.
AUTOMATIC_INTERVAL = 600

DATA_WAKEUP: HassKey[WakeupServer] = HassKey(f"{DOMAIN}_wakeup")


@dataclass(eq=False)
class Session:
    """The standby connection of one sleeping camera."""

    serial: str
    writer: asyncio.StreamWriter
    tag: bytes | None = None  # from the last registration, goes into the wake-up
    seen: float | None = None  # last heartbeat since that registration


class WakeupServer:
    """One server for all cameras. It runs while a camera has the option on."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._server: asyncio.Server | None = None
        self._lock = asyncio.Lock()
        self._writers: set[asyncio.StreamWriter] = set()
        self._sessions: set[Session] = set()
        self._automatic: dict[str, float] = {}  # last wake-up for a setup, by serial
        self._stopping = False
        self._bind_failed = False

    @property
    def running(self) -> bool:
        return self._server is not None

    @property
    def _wanted(self) -> set[str]:
        """The serial numbers of the cameras that have the option on."""
        if self._stopping:
            return set()
        return {
            entry.data[CONF_UNIQUE_ID]
            for entry in self._hass.config_entries.async_entries(
                DOMAIN, include_ignore=False, include_disabled=False
            )
            if entry.options.get(CONF_LOCAL_WAKEUP)
        }

    @callback
    def async_watch(self) -> None:
        """Follow the config entries until Home Assistant stops."""

        @callback
        def _entry_changed(_change: ConfigEntryChange, entry: ConfigEntry) -> None:
            if entry.domain == DOMAIN:
                self._hass.async_create_task(self.async_reconcile())

        async def _stop(_event: Event) -> None:
            self._stopping = True
            await self.async_reconcile()

        async_dispatcher_connect(
            self._hass, SIGNAL_CONFIG_ENTRY_CHANGED, _entry_changed
        )
        self._hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _stop)

    async def async_reconcile(self) -> None:
        """Start or stop the server, and drop cameras that may not use it."""
        async with self._lock:
            wanted = self._wanted
            if wanted and self._server is None:
                await self._start()
            elif not wanted and self._server is not None:
                self._server.close()
                self._server = None
                for writer in list(self._writers):
                    writer.close()
            for session in list(self._sessions):
                if session.serial not in wanted:
                    session.writer.close()

    async def _start(self) -> None:
        try:
            self._server = await asyncio.start_server(
                self._handle, "0.0.0.0", WAKEUP_PORT
            )
        except OSError as err:
            if not self._bind_failed:  # it is tried again often: log it once
                _LOGGER.error(
                    "Cannot listen on TCP port %d for the local wake-up: %s",
                    WAKEUP_PORT,
                    err,
                )
            self._bind_failed = True
        else:
            self._bind_failed = False

    async def _handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        self._writers.add(writer)
        session: Session | None = None
        loop = asyncio.get_running_loop()
        try:
            while True:
                async with asyncio.timeout(READ_TIMEOUT):
                    command = await reader.readexactly(4)
                    if command not in FRAME_SIZES:
                        break
                    frame = command + await reader.readexactly(FRAME_SIZES[command] - 4)
                serial = identifier(frame).decode("latin-1")
                if serial not in self._wanted:
                    _LOGGER.debug("Standby connection of an unknown camera refused")
                    break
                if session is None:
                    session = Session(serial, writer)
                    self._sessions.add(session)
                elif serial != session.serial:
                    break
                if command == b"M1GQ":
                    session.tag, session.seen = registration_tag(frame), None
                    writer.write(registration_reply(identifier(frame)))
                elif command == b"M1RQ":
                    writer.write(request_reply(identifier(frame)))
                elif session.tag is not None:  # M1HB
                    if session.seen is None:
                        _LOGGER.debug("A camera is on standby and can be woken")
                    session.seen = loop.time()
                await writer.drain()
        except (EOFError, OSError):  # closed, or no frame for too long
            pass
        finally:
            if session is not None:
                self._sessions.discard(session)
            self._writers.discard(writer)
            writer.close()

    @callback
    def async_setup_done(self, serial: str) -> None:
        """The camera works: its next setup may wake it at once again."""
        self._automatic.pop(serial, None)

    async def async_wake(self, serial: str, *, automatic: bool = False) -> bool:
        """Send the wake-up. False if the camera has no standby connection.

        An automatic one is for the setup, and is not repeated too often.
        """
        now = asyncio.get_running_loop().time()
        last = self._automatic.get(serial)
        if automatic and last is not None and now - last < AUTOMATIC_INTERVAL:
            return False
        ready = [
            session
            for session in self._sessions
            if session.serial == serial
            and session.tag is not None
            and session.seen is not None
            and now - session.seen <= SESSION_EXPIRY
        ]
        for session in sorted(ready, key=lambda s: s.seen or 0, reverse=True):
            if session.writer.is_closing():
                continue
            try:
                session.writer.write(wake_request(session.tag or b""))
                async with asyncio.timeout(5):
                    await session.writer.drain()
            except OSError:  # also TimeoutError
                session.writer.close()
                continue
            if automatic:
                self._automatic[serial] = now
            return True
        return False
