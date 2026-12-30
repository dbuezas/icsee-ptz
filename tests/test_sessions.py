"""Exercise the session watchdog against a local DVRIP peer."""

import asyncio
from contextlib import suppress
import json
import struct

import pytest

from custom_components.icsee_ptz import device as device_module
from custom_components.icsee_ptz.asyncio_dvrip import DVRIPCam
from custom_components.icsee_ptz.device import CannotConnect, ICSeeDevice

HEADER = struct.Struct("<BB2xII2xHI")


def frame(session, sequence, code, body):
    data = json.dumps(body).encode() + b"\n\0"
    return HEADER.pack(255, 0, session, sequence, code, len(data)) + data


class Peer:
    def __init__(self):
        self.drop_code = None
        self.logins = 0
        self.passwords = []  # as sent in each login
        self.alarm = None
        self.ack_alarm = True
        self.heartbeats = asyncio.Queue()
        self.writers = set()

    async def serve(self, reader, writer):
        self.writers.add(writer)
        session = 0
        try:
            while True:
                _, _, _, sequence, code, length = HEADER.unpack(
                    await reader.readexactly(20)
                )
                body = await reader.readexactly(length)
                if code == self.drop_code:
                    continue
                reply = {"Ret": 100}
                if code == 1000:
                    self.logins += 1
                    self.passwords.append(json.loads(body[:-2])["PassWord"])
                    session = self.logins
                    reply.update(SessionID=f"0x{session:08X}", AliveInterval=0.04)
                elif code == 1500:
                    self.alarm = (session, writer)
                elif code == 1006 and self.alarm == (session, writer):
                    self.heartbeats.put_nowait(session)
                    if not self.ack_alarm:
                        continue
                writer.write(frame(session, sequence, code + 1, reply))
                await writer.drain()
        except (EOFError, OSError):
            pass
        finally:
            writer.close()
            self.writers.discard(writer)

    async def push_motion(self):
        session, writer = self.alarm
        packet = frame(
            session, 25, 1504, {"Name": "AlarmInfo", "AlarmInfo": {"Status": "Start"}}
        )
        for part in (packet[:8], packet[8:24], packet[24:]):
            writer.write(part)
            await writer.drain()
            await asyncio.sleep(0.002)


@pytest.fixture
async def sessions(monkeypatch, socket_enabled):
    peer = Peer()
    server = await asyncio.start_server(peer.serve, "127.0.0.1", 0)
    camera = ICSeeDevice("127.0.0.1", server.sockets[0].getsockname()[1], "test", "")
    monkeypatch.setattr(device_module, "RECONNECT_INTERVAL", 0.015)
    try:
        await camera.async_connect()
        yield camera, peer
    finally:
        camera.close()
        server.close()
        await server.wait_closed()
        for writer in list(peer.writers):
            writer.close()
            await writer.wait_closed()


async def test_idle_session_reuse_and_fragmented_motion(sessions):
    camera, peer = sessions
    events = asyncio.Queue()
    camera.add_alarm_callback(events.put_nowait)
    watchdog = asyncio.create_task(camera.async_run())
    try:
        for _ in range(4):
            await asyncio.wait_for(peer.heartbeats.get(), 1)
        assert peer.logins == 2
        await peer.push_motion()
        assert await asyncio.wait_for(events.get(), 1) == {"Status": "Start"}
        await camera.async_ptz("Stop", 0, 0, 0)
        await camera.async_ptz("Stop", 0, 0, 0)
        assert peer.logins == 3
    finally:
        watchdog.cancel()
        with suppress(asyncio.CancelledError):
            await watchdog


async def test_silent_alarm_repairs_one_session(sessions):
    camera, peer = sessions
    command = camera.dvrip
    alarm = camera.dvrip_alarm
    alarm.timeout = 0.08
    peer.ack_alarm = False
    await asyncio.wait_for(peer.heartbeats.get(), 1)
    async with asyncio.timeout(1):
        while alarm.is_open:
            await asyncio.sleep(0.005)
    peer.ack_alarm = True
    await camera.async_connect()
    assert peer.logins == 3
    assert camera.dvrip is command
    assert camera.dvrip_alarm is not alarm
    await asyncio.wait_for(peer.heartbeats.get(), 1)
    events = asyncio.Queue()
    camera.add_alarm_callback(events.put_nowait)
    await peer.push_motion()
    assert await asyncio.wait_for(events.get(), 1) == {"Status": "Start"}


async def test_motion_can_arrive_before_keepalive_reply(sessions):
    camera, peer = sessions
    events = asyncio.Queue()
    camera.add_alarm_callback(events.put_nowait)
    peer.ack_alarm = False
    session = await asyncio.wait_for(peer.heartbeats.get(), 1)
    await peer.push_motion()
    assert await asyncio.wait_for(events.get(), 1) == {"Status": "Start"}
    peer.ack_alarm = True
    peer.alarm[1].write(frame(session, 0, 1007, {"Ret": 100}))
    assert await asyncio.wait_for(peer.heartbeats.get(), 1) == session
    assert peer.logins == 2


async def test_command_repair_and_watchdog_do_not_duplicate_login(sessions):
    camera, peer = sessions
    alarm = camera.dvrip_alarm
    camera.dvrip.timeout = 0.06
    peer.drop_code = 1020
    with pytest.raises(CannotConnect):
        await camera.async_get_value("WorkState", 1020)
    assert not camera.dvrip.is_open
    await asyncio.gather(camera.async_reset_commands(), camera.async_connect())
    assert peer.logins == 3
    assert camera.dvrip_alarm is alarm


async def test_peer_closes_alarm_while_idle(sessions):
    camera, peer = sessions
    command = camera.dvrip
    old_alarm = camera.dvrip_alarm
    peer.alarm[1].close()
    async with asyncio.timeout(1):
        while old_alarm.is_open:
            await asyncio.sleep(0.005)
    await camera.async_connect()
    assert camera.dvrip is command
    assert camera.dvrip_alarm is not old_alarm
    assert peer.logins == 3


@pytest.mark.parametrize(("is_hash", "sent"), [(True, "aB3dE6gH"), (False, None)])
async def test_password_hash_is_sent_as_it_is(socket_enabled, is_hash, sent):
    peer = Peer()
    server = await asyncio.start_server(peer.serve, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    camera = ICSeeDevice("127.0.0.1", port, "test", "aB3dE6gH", is_hash)
    try:
        await camera.async_connect()
        sent = sent or DVRIPCam.sofia_hash(None, "aB3dE6gH")
        assert peer.passwords == [sent, sent]  # commands and alarms, one login each
    finally:
        camera.close()
        server.close()
        for writer in list(peer.writers):
            writer.close()
        await server.wait_closed()
