"""Offline / loopback tests; no physical camera or LAN capture required."""

import io
import ipaddress
import socket
import struct
import tempfile
import threading
import time
import unittest
from pathlib import Path

from PIL import Image

from alarm_receiver import AlarmReceiver, Flow, Segment, largest_jpeg, parse_ethernet
from alarm_receiver import start_advanced
from server import Camera, StandbyServer, parse_cameras
from wake_protocol import (
    FRAME_SIZES,
    identifier,
    registration_reply,
    registration_tag,
    request_reply,
    wake_request,
)

SERIAL = b"TEST-ID-00000001"
TAG = bytes(range(13))


def frame(command, serial=SERIAL, tag=TAG):
    p = bytearray(FRAME_SIZES[command])
    p[:4], p[12:28] = command, serial
    if command == b"M1GQ":
        p[47:60] = tag
    return bytes(p)


def recvn(sock, n):
    data = b""
    while len(data) < n:
        part = sock.recv(n - len(data))
        if not part:
            raise AssertionError("connection closed")
        data += part
    return data


def jpeg(width, height):
    out = io.BytesIO()
    Image.new("RGB", (width, height), (31, 99, 123)).save(out, "JPEG")
    return out.getvalue()


def segment(seq, data, flags=0x18):
    return Segment("192.0.2.10", "198.51.100.20", 50000, 80, seq, flags, data)


class ProtocolTests(unittest.TestCase):
    def test_exact_frame_layout(self):
        self.assertEqual(len(SERIAL), 16)
        self.assertEqual(identifier(frame(b"M1GQ")), SERIAL)
        self.assertEqual(registration_tag(frame(b"M1GQ")), TAG)
        w = wake_request(TAG)
        self.assertEqual(
            w, bytes.fromhex("4d315751100030303030303040786d") + TAG + bytes(36)
        )
        self.assertEqual(len(registration_reply(SERIAL)), 52)
        self.assertEqual(len(request_reply(SERIAL)), 48)
        self.assertEqual(registration_reply(SERIAL)[12:28], SERIAL)
        self.assertEqual(request_reply(SERIAL)[12:28], SERIAL)
        with self.assertRaises(ValueError):
            wake_request(b"short")

    def test_fragmented_registration_and_heartbeat_then_fresh_wakeup(self):
        server = StandbyServer(("127.0.0.1", 0), {SERIAL: Camera("test", SERIAL)})
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with socket.create_connection(server.server_address, timeout=2) as client:
                request = frame(b"M1GQ")
                client.sendall(request[:7])
                client.sendall(request[7:])
                self.assertEqual(recvn(client, 52), registration_reply(SERIAL))
                client.sendall(frame(b"M1RQ"))
                self.assertEqual(recvn(client, 48), request_reply(SERIAL))
                client.sendall(frame(b"M1HB"))
                for _ in range(50):
                    if server.sessions.get(SERIAL):
                        break
                    time.sleep(0.01)
                self.assertTrue(server.wake(SERIAL))
                self.assertEqual(recvn(client, 64), wake_request(TAG))
                fresh = b"new_session_1"
                self.assertEqual(len(fresh), 13)
                client.sendall(frame(b"M1GQ", tag=fresh))
                self.assertEqual(recvn(client, 52), registration_reply(SERIAL))
                self.assertFalse(server.wake(SERIAL))  # no new heartbeat yet
                client.sendall(frame(b"M1HB"))
                for _ in range(50):
                    if server.sessions.get(SERIAL):
                        break
                    time.sleep(0.01)
                self.assertTrue(server.wake(SERIAL))
                self.assertEqual(recvn(client, 64), wake_request(fresh))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_reject_unknown_identifier(self):
        server = StandbyServer(("127.0.0.1", 0), {SERIAL: Camera("test", SERIAL)})
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with socket.create_connection(server.server_address, timeout=2) as client:
                client.sendall(frame(b"M1GQ", serial=b"UNKNOWN-00000001"))
                self.assertEqual(client.recv(1), b"")
                self.assertFalse(server.wake(SERIAL))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_invalid_or_duplicate_configuration(self):
        with self.assertRaises(ValueError):
            parse_cameras(
                {"cameras": [{"name": "../private", "serial": SERIAL.decode()}]}
            )
        with self.assertRaises(ValueError):
            parse_cameras({"cameras": []})


class AlarmTests(unittest.TestCase):
    def test_advanced_needs_explicit_isolated_mirror(self):
        with self.assertRaises(ValueError):
            start_advanced({"advanced": True}, [], threading.Event())

    def test_real_jpeg_largest_and_reassembled(self):
        preview, full = jpeg(160, 120), jpeg(640, 360)
        data = b"header" + preview + b"metadata" + full + b"trailing"
        f = Flow("a", 100, 0, 0)
        # Out-of-order packets, overlapping retransmit and a wrapped sequence are supported.
        for start, end in [(200, 500), (0, 250), (0, 250), (500, len(data))]:
            f.append(segment(100 + start, data[start:end]))
        result = largest_jpeg(f.runs())
        self.assertIsNotNone(result)
        self.assertEqual(result[:2], (640, 360))
        self.assertEqual(result[2], full)

    def test_gap_not_filled(self):
        img = jpeg(640, 360)
        f = Flow("a", 100, 0, 0)
        f.append(segment(100, img[:200]))
        f.append(segment(400, img[300:]))
        self.assertIsNone(largest_jpeg(f.runs()))

    def test_only_owned_upload_and_atomic_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            receiver = AlarmReceiver(
                {"192.0.2.10": "a"},
                ipaddress.IPv4Network("192.0.2.0/24"),
                Path(tmp),
                "",
            )
            img = jpeg(640, 360)
            receiver.accept(
                Segment("192.0.2.11", "198.51.100.20", 50000, 80, 20, 0x19, img)
            )
            receiver.accept(
                Segment("192.0.2.10", "192.0.2.20", 50000, 80, 20, 0x19, img)
            )
            receiver.accept(
                Segment("192.0.2.10", "198.51.100.20", 50000, 443, 20, 0x19, img)
            )
            self.assertEqual(list(Path(tmp).iterdir()), [])
            receiver.accept(segment(100, jpeg(160, 120), 0x19))
            receiver.accept(segment(100, img, 0x19))
            receiver.flush("a")
            self.assertEqual((Path(tmp) / "a.jpg").read_bytes(), img)
            self.assertEqual([x.name for x in Path(tmp).iterdir()], ["a.jpg"])

    def test_ethernet_parser(self):
        payload = b"test"
        ethernet = bytes(12) + b"\x08\x00"
        ip = bytearray(20)
        ip[0] = 0x45
        ip[2:4] = (40 + len(payload)).to_bytes(2, "big")
        ip[9] = 6
        ip[12:16] = socket.inet_aton("192.0.2.10")
        ip[16:20] = socket.inet_aton("198.51.100.20")
        tcp = bytearray(20)
        struct.pack_into("!HHI", tcp, 0, 50000, 80, 123)
        tcp[12] = 0x50
        tcp[13] = 0x18
        got = parse_ethernet(ethernet + ip + tcp + payload)
        self.assertEqual(got, segment(123, payload))
        ip[6:8] = b"\x20\x00"  # IPv4 MF
        self.assertIsNone(parse_ethernet(ethernet + ip + tcp + payload))


if __name__ == "__main__":
    unittest.main()
