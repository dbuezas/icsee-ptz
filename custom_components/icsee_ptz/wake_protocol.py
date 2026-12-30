"""M1 standby protocol observed on two GK7202V300 battery cameras.

This is independent of DVRIP authentication and must only be used on cameras
whose owner has configured the local server and router. By @renurios (#108).
"""

FRAME_SIZES = {b"M1GQ": 60, b"M1RQ": 84, b"M1HB": 64}
WAKE_PREFIX = bytes.fromhex("4d315751100030303030303040786d")


def _serial(serial: bytes) -> bytes:
    if len(serial) != 16:
        raise ValueError("M1 identifier must have 16 bytes")
    return serial


def identifier(frame: bytes) -> bytes:
    if len(frame) != FRAME_SIZES.get(frame[:4]):
        raise ValueError("unexpected M1 frame length")
    return _serial(frame[12:28])


def registration_tag(frame: bytes) -> bytes:
    if frame[:4] != b"M1GQ" or len(frame) != 60:
        raise ValueError("not an M1GQ frame")
    return frame[47:60]


def registration_reply(serial: bytes) -> bytes:
    return (
        b"M1GP\x24\x00"
        + b"000000"
        + _serial(serial)
        + b"\x78"
        + bytes(7)
        + b"Success OK"
        + bytes(6)
    )


def request_reply(serial: bytes) -> bytes:
    return (
        b"M1RP\x24\x00"
        + b"000000"
        + _serial(serial)
        + bytes(4)
        + b"Success OK"
        + bytes(6)
    )


def wake_request(tag: bytes) -> bytes:
    if len(tag) != 13:
        raise ValueError("current registration tag must have 13 bytes")
    return (WAKE_PREFIX + tag).ljust(64, b"\x00")
