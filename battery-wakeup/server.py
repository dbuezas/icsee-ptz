"""Opt-in local standby server. Basic mode needs no raw packet socket."""

import argparse
import ipaddress
import json
import logging
import re
import socketserver
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from wake_protocol import (
    FRAME_SIZES,
    identifier,
    registration_reply,
    registration_tag,
    request_reply,
    wake_request,
)

LOG = logging.getLogger("icsee-battery-wakeup")
ALIAS = re.compile(r"[a-zA-Z0-9_-]{1,48}\Z")


@dataclass(frozen=True)
class Camera:
    name: str
    serial: bytes
    ip: str = ""


def parse_cameras(options):
    cameras = {}
    aliases = set()
    ips = set()
    for item in options["cameras"]:
        name = item["name"]
        if not isinstance(name, str) or not ALIAS.fullmatch(name) or name in aliases:
            raise ValueError("invalid or duplicate camera alias")
        serial = item["serial"].encode("ascii")
        if len(serial) != 16 or serial in cameras:
            raise ValueError("camera serial must be 16 ASCII bytes and unique")
        ip = str(ipaddress.IPv4Address(item["ip"])) if item.get("ip") else ""
        if ip and ip in ips:
            raise ValueError("camera IP address must be unique")
        if ip:
            ips.add(ip)
        cameras[serial] = Camera(name, serial, ip)
        aliases.add(name)
    if not cameras:
        raise ValueError("configure at least one of your own cameras")
    return cameras


@dataclass(eq=False)
class Session:
    sock: object
    tag: bytes
    seen: float
    lock: threading.Lock

    def send(self, payload):
        with self.lock:
            self.sock.sendall(payload)


class StandbyServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address, cameras, expiry=180):
        self.cameras = cameras
        self.expiry = expiry
        self.sessions = {}
        self.session_lock = threading.Lock()
        super().__init__(address, CameraHandler)

    def mark_heartbeat(self, serial, session):
        with self.session_lock:
            session.seen = time.monotonic()
            self.sessions.setdefault(serial, {})[session.sock] = session

    def remove(self, serial, sock):
        with self.session_lock:
            group = self.sessions.get(serial)
            if group is not None:
                group.pop(sock, None)
                if not group:
                    self.sessions.pop(serial, None)

    def wake(self, serial):
        with self.session_lock:
            active = sorted(
                self.sessions.get(serial, {}).values(),
                key=lambda s: s.seen,
                reverse=True,
            )
        for session in active:
            if time.monotonic() - session.seen > self.expiry:
                continue
            try:
                session.send(wake_request(session.tag))
                LOG.info("Wake sent to %s", self.cameras[serial].name)
                return True
            except OSError:
                self.remove(serial, session.sock)
        LOG.info("No current standby session for %s", self.cameras[serial].name)
        return False


class CameraHandler(socketserver.StreamRequestHandler):
    def handle(self):
        server = self.server
        serial = None
        session = None
        write_lock = threading.Lock()
        self.request.settimeout(240)
        try:
            while True:
                cmd = self.rfile.read(4)
                if len(cmd) != 4 or cmd not in FRAME_SIZES:
                    break
                frame = cmd + self.rfile.read(FRAME_SIZES[cmd] - 4)
                if len(frame) != FRAME_SIZES[cmd]:
                    break
                sid = identifier(frame)
                if sid not in server.cameras or (serial is not None and serial != sid):
                    break
                serial = sid
                if cmd == b"M1GQ":
                    server.remove(serial, self.request)
                    session = Session(
                        self.request, registration_tag(frame), 0.0, write_lock
                    )
                    session.send(registration_reply(serial))
                elif cmd == b"M1RQ":
                    with write_lock:
                        self.request.sendall(request_reply(serial))
                elif session is not None:  # M1HB: use the fresh tag for this connection
                    server.mark_heartbeat(serial, session)
        except (OSError, ValueError):
            pass
        finally:
            if serial is not None:
                server.remove(serial, self.request)


def watch_triggers(server, directory, stop):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    triggers = {
        serial: directory / camera.name for serial, camera in server.cameras.items()
    }
    for path in triggers.values():
        path.unlink(missing_ok=True)
    while not stop.wait(0.25):
        for serial, path in triggers.items():
            try:
                path.unlink()
            except FileNotFoundError:
                continue
            except OSError:
                LOG.warning(
                    "Cannot remove wake trigger for %s", server.cameras[serial].name
                )
                continue
            server.wake(serial)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="/data/options.json")
    parser.add_argument("--trigger-dir", default="/share/icsee-wakeup")
    parser.add_argument("--bind", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=6612)
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    with open(args.config, encoding="utf-8") as source:
        options = json.load(source)
    cameras = parse_cameras(options)
    stop = threading.Event()
    with StandbyServer((args.bind, args.port), cameras) as server:
        # Advanced is opt-in. A packet capture failure must never break basic wakeup.
        if options.get("advanced", False):
            from alarm_receiver import start_advanced

            try:
                start_advanced(options, cameras.values(), stop)
            except (OSError, ValueError, ImportError) as error:
                LOG.error("Advanced receiver not started: %s", type(error).__name__)
        threading.Thread(
            target=watch_triggers,
            args=(server, Path(args.trigger_dir), stop),
            daemon=True,
        ).start()
        LOG.info(
            "Listening for standby sessions on TCP %d (%d cameras)",
            args.port,
            len(cameras),
        )
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()


if __name__ == "__main__":
    main()
