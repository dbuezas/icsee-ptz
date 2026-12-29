"""Experimental opt-in passive JPEG receiver for isolated mirrored traffic.

This never replays traffic, sends TCP replies, or changes the host firewall.
The administrator MUST arrange for mirrored packets to be discarded before
routing on the receiver (or use an isolated, non-routed capture network).
"""

import hashlib
import io
import ipaddress
import json
import logging
import os
import socket
import struct
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

LOG = logging.getLogger("icsee-alarm-receiver")
MAX_FLOW_BYTES = 4 * 1024 * 1024
MAX_FLOWS = 16
IDLE_SECONDS = 3.0
BURST_SECONDS = 2.0
MAX_AGE = 20.0


@dataclass(frozen=True)
class Segment:
    source: str
    destination: str
    sport: int
    dport: int
    sequence: int
    flags: int
    payload: bytes


def parse_ethernet(frame):
    """Return a bounded IPv4/TCP segment; skip fragments and other traffic."""
    if len(frame) < 14:
        return None
    proto = int.from_bytes(frame[12:14], "big")
    offset = 14
    for _ in range(2):
        if proto not in (0x8100, 0x88A8):
            break
        if len(frame) < offset + 4:
            return None
        proto = int.from_bytes(frame[offset + 2 : offset + 4], "big")
        offset += 4
    if proto != 0x0800 or len(frame) < offset + 20:
        return None
    ip = frame[offset:]
    hlen = (ip[0] & 15) * 4
    total = int.from_bytes(ip[2:4], "big")
    if (
        ip[0] >> 4 != 4
        or ip[9] != 6
        or hlen < 20
        or total > len(ip)
        or total < hlen + 20
    ):
        return None
    if int.from_bytes(ip[6:8], "big") & 0x3FFF:
        return None
    tcp = ip[hlen:total]
    thlen = (tcp[12] >> 4) * 4
    if thlen < 20 or thlen > len(tcp):
        return None
    sport, dport, seq = struct.unpack_from("!HHI", tcp)
    return Segment(
        socket.inet_ntoa(ip[12:16]),
        socket.inet_ntoa(ip[16:20]),
        sport,
        dport,
        seq,
        tcp[13],
        tcp[thlen:],
    )


def seqdiff(a, b):
    return ((a - b + (1 << 31)) % (1 << 32)) - (1 << 31)


@dataclass
class Flow:
    name: str
    anchor: int
    created: float
    last_seen: float
    pieces: dict = field(default_factory=dict)
    size: int = 0

    def append(self, segment):
        self.last_seen = time.monotonic()
        seq = (segment.sequence + bool(segment.flags & 2)) % (1 << 32)
        position = seqdiff(seq, self.anchor)
        if abs(position) > MAX_FLOW_BYTES or not segment.payload:
            return
        previous = self.pieces.get(position, b"")
        if len(segment.payload) <= len(previous):
            return
        increment = len(segment.payload) - len(previous)
        if self.size + increment <= MAX_FLOW_BYTES:
            self.pieces[position] = segment.payload
            self.size += increment

    def runs(self):
        """Contiguous runs only: do not fabricate bytes where a segment is missing."""
        end = None
        data = bytearray()
        for position, payload in sorted(self.pieces.items()):
            if end is None or position > end:
                if data:
                    yield bytes(data)
                data = bytearray(payload)
                end = position + len(payload)
                continue
            if position + len(payload) > end:
                data.extend(payload[end - position :])
                end = position + len(payload)
        if data:
            yield bytes(data)


def largest_jpeg(runs):
    """Find complete decodable JPEGs; choose pixel area, not the first thumbnail."""
    from PIL import Image, ImageFile

    Image.MAX_IMAGE_PIXELS = 16_000_000
    ImageFile.LOAD_TRUNCATED_IMAGES = False
    best = None
    for stream in runs:
        pos = attempts = 0
        while attempts < 128:
            start = stream.find(b"\xff\xd8\xff", pos)
            if start < 0:
                break
            pos = start + 3
            end = stream.find(b"\xff\xd9", pos)
            while end >= 0 and attempts < 128:
                attempts += 1
                candidate = stream[start : end + 2]
                try:
                    with Image.open(io.BytesIO(candidate)) as image:
                        if image.format != "JPEG":
                            break
                        width, height = image.size
                        if width * height > 16_000_000:
                            break
                        image.load()
                    item = (width * height, len(candidate), width, height, candidate)
                    if best is None or item[:2] > best[:2]:
                        best = item
                    # Validated full JPEG; continue looking for subsequent SOI. An embedded
                    # preview may be followed by the full image and is scored by pixel area.
                    break
                except (OSError, ValueError, Image.DecompressionBombError):
                    end = stream.find(b"\xff\xd9", end + 2)
    return None if best is None else (best[2], best[3], best[4])


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class AlarmReceiver:
    def __init__(self, names, lan, output, webhook_url):
        self.names = names
        self.lan = lan
        self.output = output
        self.webhook_url = webhook_url
        self.flows = {}
        self.previous = {}
        self.pending = {}
        self.output.mkdir(mode=0o700, parents=True, exist_ok=True)

    def accept(self, segment):
        if (
            segment.source not in self.names
            or segment.dport not in (80, 6502)
            or ipaddress.IPv4Address(segment.destination) in self.lan
        ):
            return
        key = (segment.source, segment.destination, segment.sport, segment.dport)
        now = time.monotonic()
        if segment.flags & 2 and key in self.flows:
            self.finish(key)
        if segment.payload:
            if key not in self.flows:
                if len(self.flows) >= MAX_FLOWS:
                    self.finish(min(self.flows, key=lambda k: self.flows[k].last_seen))
                self.flows[key] = Flow(
                    self.names[segment.source], segment.sequence, now, now
                )
            self.flows[key].append(segment)
        if segment.flags & 5 and key in self.flows:
            self.finish(key)

    def sweep(self):
        now = time.monotonic()
        for key, flow in list(self.flows.items()):
            if now - flow.last_seen >= IDLE_SECONDS or now - flow.created >= MAX_AGE:
                self.finish(key)
        for name, (deadline, _) in list(self.pending.items()):
            if now >= deadline:
                self.flush(name)

    def finish(self, key):
        flow = self.flows.pop(key, None)
        if flow is None:
            return
        image = largest_jpeg(flow.runs())
        if image is None:
            return
        width, height, payload = image
        # Group uploads close together across ports/flows and select the largest frame.
        old = self.pending.get(flow.name)
        if old is None:
            self.pending[flow.name] = (time.monotonic() + BURST_SECONDS, image)
        elif (width * height, len(payload)) > (old[1][0] * old[1][1], len(old[1][2])):
            self.pending[flow.name] = (old[0], image)

    def flush(self, name):
        pending = self.pending.pop(name, None)
        if pending is None:
            return
        width, height, payload = pending[1]
        digest = hashlib.sha256(payload).digest()
        now = time.monotonic()
        prior = self.previous.get(name)
        if prior and prior[0] == digest and now - prior[1] < 60:
            return
        # Keep only the latest local JPEG. Never store raw packet contents.
        dest = self.output / f"{name}.jpg"
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=self.output, prefix=".alarm-", delete=False
            ) as file:
                temporary = Path(file.name)
                file.write(payload)
            os.replace(temporary, dest)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        self.previous[name] = (digest, now)
        LOG.info("Alarm image for %s (%dx%d)", name, width, height)
        if self.webhook_url:
            metadata = json.dumps(
                {"camera": name, "width": width, "height": height, "file": str(dest)}
            ).encode()
            try:
                request = urllib.request.Request(
                    self.webhook_url,
                    data=metadata,
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.build_opener(NoRedirect()).open(
                    request, timeout=3
                ) as response:
                    response.read(1024)
            except OSError:
                LOG.warning("Local HA webhook failed for %s", name)


def _capture(receiver, capture, stop):
    LOG.info("Advanced capture running on configured isolated mirror interface")
    while not stop.is_set():
        try:
            frame, addr = capture.recvfrom(65535)
            # Skip outbound frames: the receiver must only observe copies.
            if addr[2] == socket.PACKET_OUTGOING:
                continue
            segment = parse_ethernet(frame)
            if segment is not None:
                receiver.accept(segment)
        except socket.timeout:
            pass
        except OSError:
            LOG.error("Advanced capture stopped")
            break
        except Exception as error:
            LOG.warning("Advanced packet rejected: %s", type(error).__name__)
        try:
            receiver.sweep()
        except Exception as error:
            LOG.warning("Advanced image processing failed: %s", type(error).__name__)
    capture.close()


def start_advanced(options, cameras, stop):
    # No automatic host firewalls or capture interface probing. Explicit opt-in.
    if options.get("mirror_isolated") is not True:
        raise ValueError("verify mirror isolation before enabling capture")
    interface = options.get("capture_interface", "")
    if not interface or interface in ("lo", "any"):
        raise ValueError("set the exact dedicated receive interface")
    lan = ipaddress.IPv4Network(options["lan_cidr"], strict=False)
    names = {camera.ip: camera.name for camera in cameras if camera.ip}
    if not names or any(ipaddress.IPv4Address(ip) not in lan for ip in names):
        raise ValueError("configure owned camera IP addresses on the selected LAN")
    webhook_url = options.get("ha_webhook_url", "")
    if webhook_url:
        parsed = urllib.parse.urlsplit(webhook_url)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or not parsed.path.startswith("/api/webhook/")
        ):
            raise ValueError("configure a local HA webhook URL")
        # Do not forward event metadata to arbitrary internet hosts.
        if parsed.hostname not in ("homeassistant", "localhost"):
            try:
                host = ipaddress.ip_address(parsed.hostname)
            except ValueError:
                raise ValueError("use Home Assistant's local address") from None
            if host not in lan and not host.is_loopback:
                raise ValueError("HA webhook must be local")
    # Validate availability before starting the background thread.
    import PIL  # noqa: F401

    receiver = AlarmReceiver(names, lan, Path("/share/icsee-alarm"), webhook_url)
    capture = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0003))
    try:
        capture.bind((interface, 0))
        capture.settimeout(0.5)
    except OSError:
        capture.close()
        raise
    threading.Thread(
        target=_capture, args=(receiver, capture, stop), daemon=True
    ).start()
