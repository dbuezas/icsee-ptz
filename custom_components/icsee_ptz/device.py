"""Connection to one ICSee / XM (DVRIP) device."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
import logging
from typing import Any

from .asyncio_dvrip import (
    CommandFailed,
    ConfigNotSupported,
    DVRIPCam,
    SomethingIsWrongWithCamera,
)

_LOGGER = logging.getLogger(__name__)

RECONNECT_INTERVAL = 20  # seconds between checks for closed sessions
# Login answers that really mean "wrong username or password". Cameras refuse a
# login for other reasons too (e.g. Ret 105 when two logins arrive at once), and
# those must not ask the user for the password again.
AUTH_FAILED_RETS = frozenset({106, 203})
# Ask for the password only after this many rejected reconnects in a row
AUTH_FAILED_LIMIT = 3
WAKE_TIMEOUT = 30  # seconds for a camera to wake up and take the login
WAKE_RETRY_INTERVAL = 1
# PTZ commands that start a continuous move (the app sends them with preset 65535)
MOVE_CMDS = frozenset(
    {
        "DirectionUp",
        "DirectionDown",
        "DirectionLeft",
        "DirectionRight",
        "DirectionLeftUp",
        "DirectionLeftDown",
        "DirectionRightUp",
        "DirectionRightDown",
        "ZoomTile",
        "ZoomWide",
        "FocusNear",
        "FocusFar",
        "IrisSmall",
        "IrisLarge",
    }
)
PRESET_MOVE = 65535
PRESET_STOP = -1

__all__ = [
    "AuthFailed",
    "CannotConnect",
    "CommandFailed",
    "ConfigNotSupported",
    "ICSeeDevice",
]


class CannotConnect(Exception):
    """The device can't be reached."""


class AuthFailed(Exception):
    """The device rejected the username or password."""


class ICSeeDevice:
    """Keeps a command connection and an alarm connection alive."""

    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
        password_is_hash: bool = False,
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.password_is_hash = password_is_hash
        self.dvrip: DVRIPCam | None = None
        self.dvrip_alarm: DVRIPCam | None = None
        self.dvrip_ptz: DVRIPCam | None = None  # PTZ on its own link, never waits
        self.connected = False
        self._closed = False
        self._auth_failures = 0  # rejected reconnects in a row
        self.device_type: str | None = None  # IPC, NVR, ... as the login says
        self._lock = asyncio.Lock()
        # One login at a time: some firmware answers Ret 105 to the second of two
        # logins that arrive together (reconnect loop and a command reset).
        self._login_lock = asyncio.Lock()
        self._ptz_lock = asyncio.Lock()
        self._alarm_callbacks: list[Callable[[dict[str, Any]], None]] = []
        self._connection_callbacks: list[Callable[[], None]] = []

    @property
    def password_hash(self) -> str:
        """What the camera compares at login."""
        if self.password_is_hash:
            return self.password
        return DVRIPCam.sofia_hash(None, self.password)

    def _new_cam(self) -> DVRIPCam:
        return DVRIPCam(
            self.host, port=self.port, user=self.username, hash_pass=self.password_hash
        )

    @property
    def auth_failed(self) -> bool:
        """The camera rejected the stored login too often: ask for it again."""
        return self._auth_failures >= AUTH_FAILED_LIMIT

    async def _login(self, cam: DVRIPCam, *, keepalive: bool = True) -> None:
        async with self._login_lock:
            try:
                await cam.connect(timeout=10)
            except SomethingIsWrongWithCamera as err:
                raise CannotConnect(str(err)) from err
            if not await cam.login(asyncio.get_running_loop(), keepalive=keepalive):
                cam.close()
                if cam.login_ret is None:
                    raise CannotConnect("No reply to login")
                if cam.login_ret in AUTH_FAILED_RETS:
                    raise AuthFailed(f"Login rejected (Ret {cam.login_ret})")
                raise CannotConnect(f"Login refused (Ret {cam.login_ret})")
            if cam.device_type:
                self.device_type = cam.device_type

    async def async_check(self) -> dict[str, Any]:
        """Log in once and return SystemInfo. Used by the config flow.

        The detected channel count is added under the synthetic key "_channels".
        """
        cam = self._new_cam()
        try:
            await self._login(cam)
            try:
                info = await cam.get_command("SystemInfo")
                info = dict(info) if isinstance(info, dict) else {}
                info["_channels"] = await self._detect_channels(cam, info)
                return info
            except SomethingIsWrongWithCamera as err:
                raise CannotConnect(str(err)) from err
        finally:
            cam.close()

    async def _detect_channels(self, cam: DVRIPCam, info: dict[str, Any]) -> int:
        """How many camera channels this device has.

        The per-channel Detect.MotionDetect list has one entry per channel and is
        reliable across DVRs/NVRs (SystemInfo's VideoInChannel/DigChannel are not,
        which left DVRs with only channel 0 in v5). Fall back to those fields.
        """
        try:
            motion = await cam.get_config("Detect.MotionDetect")
            if isinstance(motion, list) and motion:
                return len(motion)
        except (SomethingIsWrongWithCamera, CommandFailed, ConfigNotSupported):
            pass
        fields = int(info.get("VideoInChannel") or 0) + int(info.get("DigChannel") or 0)
        return max(1, fields)

    # ---- connection loop -------------------------------------------------

    @property
    def is_connected(self) -> bool:
        return bool(
            self.connected and self.dvrip_alarm and self.dvrip_alarm.socket_writer
        )

    def add_alarm_callback(
        self, cb: Callable[[dict[str, Any]], None]
    ) -> Callable[[], None]:
        self._alarm_callbacks.append(cb)
        return lambda: self._alarm_callbacks.remove(cb)

    def add_connection_callback(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._connection_callbacks.append(cb)
        return lambda: self._connection_callbacks.remove(cb)

    def _on_alarm(self, what: dict[str, Any], _seq: int) -> None:
        for cb in list(self._alarm_callbacks):
            cb(what)

    def _set_connected(self, connected: bool) -> None:
        changed = connected != self.connected
        self.connected = connected
        if changed:
            self._notify_connection()

    def _notify_connection(self) -> None:
        for cb in list(self._connection_callbacks):
            cb()

    async def _ensure_session(
        self, cam: DVRIPCam | None, *, alarm: bool = False
    ) -> DVRIPCam:
        if cam is not None:
            if cam.is_open:
                return cam
            cam.close()
        cam = self._new_cam()
        try:
            await self._login(cam, keepalive=not alarm)
            if alarm:
                cam.setAlarm(self._on_alarm)
                await cam.alarmStart(asyncio.get_running_loop())
        except (SomethingIsWrongWithCamera, CommandFailed) as err:
            cam.close()
            raise CannotConnect(str(err)) from err
        except BaseException:
            cam.close()
            raise
        return cam

    async def async_connect(self) -> None:
        """Restore closed command and alarm sessions. PTZ connects on first use."""
        async with self._lock:
            self.dvrip = await self._ensure_session(self.dvrip)
            self.dvrip_alarm = await self._ensure_session(self.dvrip_alarm, alarm=True)
        self._auth_failures = 0
        if not self.connected:
            await self._safe(self.async_set_time())
        self._set_connected(True)

    async def async_reset_commands(self) -> None:
        """Replace the command connection, e.g. after the camera did not answer.

        A late answer would otherwise be read as the answer to the next command.
        """
        async with self._lock:
            try:
                self.dvrip = await self._ensure_session(self.dvrip)
            except AuthFailed as err:
                raise CannotConnect(str(err)) from err

    async def async_wait_awake(self) -> None:
        """Connect to a camera that is waking up.

        Its port answers a few seconds after the wake-up, and the login may still
        fail for a while after that.
        """
        if self.is_connected:
            try:
                await self.async_get_system_info()
                return
            except (CannotConnect, CommandFailed):
                # It fell asleep without closing the connections. The command
                # connection is closed now, the alarm one is just as dead.
                if self.dvrip_alarm:
                    self.dvrip_alarm.close()
                self._set_connected(False)
        rejected = 0
        try:
            async with asyncio.timeout(WAKE_TIMEOUT):
                while True:
                    if self._closed:
                        raise CannotConnect("Unloaded while waking up")
                    try:
                        await self.async_connect()
                        if self._closed:  # unloaded meanwhile: leave nothing open
                            self.close()
                            continue
                        return
                    except AuthFailed:
                        rejected += 1
                        if rejected >= AUTH_FAILED_LIMIT:
                            raise
                    except CannotConnect as err:
                        _LOGGER.debug("%s: not awake yet: %s", self.host, err)
                    await asyncio.sleep(WAKE_RETRY_INTERVAL)
        except TimeoutError as err:
            raise CannotConnect("The camera did not wake up") from err

    async def async_run(self) -> None:
        """Restore failed sessions until the entry is unloaded."""
        try:
            while True:
                await asyncio.sleep(RECONNECT_INTERVAL)
                try:
                    await self.async_connect()
                except AuthFailed as err:
                    self._auth_failures += 1
                    _LOGGER.warning(
                        "%s: %s (%d of %d)",
                        self.host,
                        err,
                        self._auth_failures,
                        AUTH_FAILED_LIMIT,
                    )
                    self._set_connected(False)
                    if self._auth_failures == AUTH_FAILED_LIMIT:
                        self._notify_connection()  # already disconnected: tell again
                except CannotConnect as err:
                    _LOGGER.debug("%s: cannot connect: %s", self.host, err)
                    self._set_connected(False)
                except (
                    Exception
                ):  # never let the loop die, or the camera stays dead until reload
                    _LOGGER.exception(
                        "Unexpected error talking to camera %s", self.host
                    )
                    self._set_connected(False)
        finally:
            self.close()

    def close(self) -> None:
        self._closed = True
        for cam in (self.dvrip, self.dvrip_alarm, self.dvrip_ptz):
            if cam:
                cam.close()
        self.dvrip = self.dvrip_alarm = self.dvrip_ptz = None
        self.connected = False

    async def _safe(self, coro) -> None:
        try:
            await coro
        except Exception as err:  # noqa: BLE001 - best effort
            _LOGGER.debug("%s: %s", self.host, err)

    # ---- commands ----------------------------------------------------------

    async def _call(self, method: str, *args: Any) -> Any:
        async with self._lock:
            cam = self.dvrip
            if not cam or not cam.is_open:
                raise CannotConnect("Not connected")
            try:
                return await getattr(cam, method)(*args)
            except SomethingIsWrongWithCamera as err:
                cam.close()  # discard late replies before the next command
                raise CannotConnect(str(err)) from err

    async def _call_ptz(self, method: str, *args: Any) -> Any:
        """Like _call, but on the dedicated PTZ link so it never waits for a poll."""
        async with self._ptz_lock:
            if self.dvrip is None:
                raise CannotConnect("Not connected")
            try:
                self.dvrip_ptz = await self._ensure_session(self.dvrip_ptz)
            except AuthFailed as err:
                raise CannotConnect(str(err)) from err
            if self.dvrip is None:  # unloaded while logging in
                self.dvrip_ptz.close()
                self.dvrip_ptz = None
                raise CannotConnect("Not connected")
            cam = self.dvrip_ptz
            try:
                result = await getattr(cam, method)(*args)
                if result is None:
                    raise SomethingIsWrongWithCamera("No reply to PTZ command")
                return result
            except SomethingIsWrongWithCamera as err:
                cam.close()
                raise CannotConnect(str(err)) from err

    async def async_get_config(self, name: str) -> Any:
        return await self._call("get_config", name)

    async def async_get_value(self, name: str, code: int) -> Any:
        return await self._call("get_value", name, code)

    async def async_get_ability(self, name: str) -> Any:
        return await self._call("get_ability", name)

    async def async_set_config(self, name: str, value: Any) -> int:
        """Write a config. Return the DVRIP code (603 = reboot needed)."""
        return await self._call("set_config", name, value)

    async def async_set_channel_titles(self, titles: list[str]) -> None:
        await self._call("channel_title", titles)

    async def async_get_system_info(self) -> dict[str, Any]:
        return await self._call("get_command", "SystemInfo")

    async def async_ptz(self, cmd: str, step: int, preset: int, channel: int) -> None:
        if cmd == "Stop":
            # The camera stops when it gets a move command with preset -1
            await self._call_ptz("ptz", "DirectionUp", 5, PRESET_STOP, channel)
        elif cmd in MOVE_CMDS:
            # FunSDK starts a PTZ move with preset 65535, regardless of any
            # preset the user has configured for "goto preset" buttons. Some
            # firmware accepts the configured preset (e.g. 0) with Ret=100 but
            # never actually moves, since 0 is a real preset slot there, not a
            # "just start moving" sentinel.
            await self._call_ptz("ptz", cmd, step, PRESET_MOVE, channel)
        else:
            await self._call_ptz("ptz", cmd, step, preset, channel)

    async def async_set_time(self) -> None:
        await self._call("set_time")

    async def async_reboot(self) -> None:
        await self._call("reboot")

    async def async_remote_ctrl(self, ctrl_type: str, msg: str) -> None:
        await self._call("remote_ctrl", ctrl_type, msg)

    async def async_force_frame(self) -> None:
        """Start and stop a monitor stream; this makes the camera send a key frame."""
        cam = self._new_cam()
        try:
            await self._login(cam)

            def stop(*_args: Any) -> None:
                cam.stop_monitor()

            await asyncio.wait_for(cam.start_monitor(stop), 10)
        except (SomethingIsWrongWithCamera, TimeoutError, TypeError, ValueError) as err:
            raise CannotConnect(str(err)) from err
        finally:
            cam.close()

    async def async_talk(self, chunks: AsyncIterator[bytes]) -> None:
        """Play A-law audio on the speaker, on its own connection."""
        cam = self._new_cam()
        # talk_stream reads the connection itself and sends keepalives
        try:
            await self._login(cam, keepalive=False)
            await cam.talk_stream(chunks)
        except SomethingIsWrongWithCamera as err:
            raise CannotConnect(str(err)) from err
        finally:
            cam.close()
