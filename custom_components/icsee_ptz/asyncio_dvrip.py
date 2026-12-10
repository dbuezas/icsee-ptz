import os
import struct
import json
import base64
import hashlib
import asyncio
from datetime import *
from re import compile
import time
import logging

# --- Encrypted DVRIP support (interoperability with the official apps) ---
# Newer XM firmware requires the "encrypted" transport the apps use by default.
# It is AES-128-CBC with a fixed key shipped in the apps (not per-device, and it
# does NOT replace the username/password login). Bodies are base64 + a trailing
# NUL, and the header version byte is 1. A message is encrypted unless its id is
# in NotEncryptMsgID, which the camera sends in the 1413 -> 1414 handshake.
_AES_KEY = b"dashoiahfarqdasr"
_AES_IV = b"\x00" * 16


def _aes_encrypt_body(plaintext: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    padded = plaintext + b"\x00" * (-len(plaintext) % 16)
    enc = Cipher(algorithms.AES(_AES_KEY), modes.CBC(_AES_IV)).encryptor()
    return base64.b64encode(enc.update(padded) + enc.finalize())


def _aes_decrypt_body(b64: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    raw = base64.b64decode(b64)
    raw = raw[: len(raw) - (len(raw) % 16)]
    dec = Cipher(algorithms.AES(_AES_KEY), modes.CBC(_AES_IV)).decryptor()
    return dec.update(raw) + dec.finalize()


# Debug logs get pasted into issues, so hide secrets: the login hash (PassWord),
# the user list hashes (Password, PasswordV2) and the password reset answers.
_SECRET_RE = compile(
    rb'("(?:[^"]*[Pp]ass[Ww]ord[^"]*|QuestionAnswer|SecurityEmail|SecurityPhone)"'
    rb'\s*:\s*)("(?:[^"\\]|\\.)*"|\[[^\]]*\])'
)


def _redact(data) -> bytes:
    """Return the JSON bytes with secret values replaced by "***"."""
    return _SECRET_RE.sub(rb'\1"***"', bytes(data))


class SomethingIsWrongWithCamera(Exception):
    pass


class ConfigNotSupported(Exception):
    """The camera does not have this config or ability."""

    def __init__(self, name, ret=None):
        super().__init__(f"{name} is not supported (Ret {ret})")
        self.name = name
        self.ret = ret


class CommandFailed(Exception):
    """The camera answered with an error code."""

    def __init__(self, name, ret):
        super().__init__(f"{name} failed with Ret {ret}")
        self.name = name
        self.ret = ret


class DVRIPCam(object):
    DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
    CODES = {
        100: "OK",
        101: "Unknown error",
        102: "Unsupported version",
        103: "Request not permitted",
        104: "User already logged in",
        105: "User is not logged in",
        106: "Username or password is incorrect",
        107: "User does not have necessary permissions",
        203: "Password is incorrect",
        511: "Start of upgrade",
        512: "Upgrade was not started",
        513: "Upgrade data errors",
        514: "Upgrade error",
        515: "Upgrade successful",
    }
    QCODES = {
        "AuthorityList": 1470,
        "Users": 1472,
        "Groups": 1474,
        "AddGroup": 1476,
        "ModifyGroup": 1478,
        "DelGroup": 1480,
        "AddUser": 1482,
        "ModifyUser": 1484,
        "DelUser": 1486,
        "ModifyPassword": 1488,
        "AlarmInfo": 1504,
        "AlarmSet": 1500,
        "ChannelTitle": 1046,
        "EncodeCapability": 1360,
        "General": 1042,
        "KeepAlive": 1006,
        "OPMachine": 1450,
        "OPMailTest": 1636,
        "OPMonitor": 1413,
        "OPNetKeyboard": 1550,
        "OPPTZControl": 1400,
        "OPSNAP": 1560,
        "OPSendFile": 0x5F2,
        "OPSystemUpgrade": 0x5F5,
        "OPTalk": 1434,
        "OPTimeQuery": 1452,
        "OPTimeSetting": 1450,
        "NetWork.NetCommon": 1042,
        "OPNetAlarm": 1506,
        "SystemFunction": 1360,
        "SystemInfo": 1020,
    }
    KEY_CODES = {
        "M": "Menu",
        "I": "Info",
        "E": "Esc",
        "F": "Func",
        "S": "Shift",
        "L": "Left",
        "U": "Up",
        "R": "Right",
        "D": "Down",
    }
    OK_CODES = [100, 515]
    PORTS = {
        "tcp": 34567,
        "udp": 34568,
    }

    def __init__(self, ip, **kwargs):
        self.logger = logging.getLogger(__name__)
        self.ip = ip
        self.user = kwargs.get("user", "admin")
        self.hash_pass = kwargs.get(
            "hash_pass", self.sofia_hash(kwargs.get("password", ""))
        )
        self.proto = kwargs.get("proto", "tcp")
        self.port = kwargs.get("port", self.PORTS.get(self.proto))
        self.socket_reader = None
        self.socket_writer = None
        self.packet_count = 0
        self.session = 0
        self.alive_time = 20
        self.alarm_func = None
        self.timeout = 10
        self.busy = asyncio.Lock()
        self.login_ret = None
        self._worker = None
        self.device_type: str | None = None  # from the login reply: IPC, NVR, ...
        self.encrypt_on = False
        self.not_encrypt: set[int] = set()

    def debug(self, format=None):
        self.logger.setLevel(logging.DEBUG)
        ch = logging.StreamHandler()
        if format:
            formatter = logging.Formatter(format)
            ch.setFormatter(formatter)
        self.logger.addHandler(ch)

    async def connect(self, timeout=10):
        try:
            if self.proto == "tcp":
                self.socket_reader, self.socket_writer = await asyncio.wait_for(
                    asyncio.open_connection(self.ip, self.port), timeout=timeout
                )
                self.socket_send = self.tcp_socket_send
                self.socket_recv = self.tcp_socket_recv
            elif self.proto == "udp":
                raise f"Unsupported protocol {self.proto} (yet)"
            else:
                raise f"Unsupported protocol {self.proto}"

            # it's important to extend timeout for upgrade procedure
            self.timeout = timeout
        except OSError:
            raise SomethingIsWrongWithCamera("Cannot connect to camera")

    @property
    def is_open(self):
        return (
            self.socket_writer is not None
            and not self.socket_writer.is_closing()
            and self.socket_reader.exception() is None
            and not self.socket_reader.at_eof()
        )

    def close(self):
        if self._worker is not None and self._worker is not asyncio.current_task():
            self._worker.cancel()
        self._worker = None
        if self.socket_writer is not None:
            self.socket_writer.close()
            self.socket_writer = None

    def tcp_socket_send(self, bytes):
        try:
            return self.socket_writer.write(bytes)
        except:
            return None

    async def tcp_socket_recv(self, bufsize):
        try:
            return await self.socket_reader.read(bufsize)
        except OSError:
            return None

    async def receive_with_timeout(self, length):
        received = 0
        buf = bytearray()
        start_time = time.time()

        while True:
            try:
                data = await asyncio.wait_for(
                    self.socket_recv(length - received), timeout=self.timeout
                )
                if not data:
                    return None
                buf.extend(data)
                received += len(data)
                if length == received:
                    break
                elapsed_time = time.time() - start_time
                if elapsed_time > self.timeout:
                    return None
            except asyncio.TimeoutError:
                return None
        return buf

    async def receive_json(self, length):
        data = await self.receive_with_timeout(length)
        if data is None:
            return {}

        self.packet_count += 1
        self.logger.debug("<= %s", _redact(data))
        reply = json.loads(data[:-2])
        return reply

    async def send(self, msg, data={}, wait_response=True, keep_empty=False):
        """Send and return the reply: None if none came, {} if it was empty (only
        with keep_empty, else None too)."""
        if self.socket_writer is None:
            return {"Ret": 101}
        async with self.busy:
            reply = await self._send_locked(msg, data, wait_response)
        return reply if keep_empty else (reply or None)

    async def _send_locked(self, msg, data, wait_response):
        if hasattr(data, "__iter__"):
            data = bytes(json.dumps(data, ensure_ascii=False), "utf-8")
        encrypt = self.encrypt_on and msg not in self.not_encrypt
        if encrypt:
            body = _aes_encrypt_body(data + b"\x0a\x00") + b"\x00"
            version = 1
        else:
            body = data + b"\x0a\x00"
            version = 0
        pkt = (
            struct.pack(
                "BB2xII2xHI",
                255,
                version,
                self.session,
                self.packet_count,
                msg,
                len(body),
            )
            + body
        )
        # Log the plain JSON, not the packet: it can be encrypted, and is redacted
        self.logger.debug("=> %d %s", msg, _redact(data))
        self.socket_send(pkt)
        if wait_response:
            head = await self.receive_with_timeout(20)
            if head is None:
                return None
            (
                _head,
                _version,
                self.session,
                sequence_number,
                msgid,
                len_data,
            ) = struct.unpack("BB2xII2xHI", head)
            body = await self.receive_with_timeout(len_data) if len_data else b""
            if body is None:
                return None
            return self._parse_body(bytes(body))

    def _parse_body(self, body):
        """Return the JSON reply, decrypting an AES body if the camera sent one."""
        stripped = body.rstrip(b"\x00").rstrip()
        if stripped and stripped[:1] not in (b"{", b"["):
            try:
                body = _aes_decrypt_body(stripped)
            except Exception:  # noqa: BLE001 - fall back to the raw bytes
                pass
        text = body.rstrip(b"\x00").rstrip(b"\x0a").rstrip()
        if not text:
            return {}
        self.packet_count += 1
        self.logger.debug("<= %s", _redact(text))
        try:
            return json.loads(text)
        except (ValueError, UnicodeDecodeError):
            return {}

    def sofia_hash(self, password=""):
        md5 = hashlib.md5(bytes(password, "utf-8")).digest()
        chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
        return "".join([chars[sum(x) % 62] for x in zip(md5[::2], md5[1::2])])

    async def login(self, loop, *, keepalive=True):
        if self.socket_writer is None:
            await self.connect()
        data = await self.send(
            1000,
            {
                "EncryptType": "MD5",
                "LoginType": "DVRIP-Web",
                "PassWord": self.hash_pass,
                "UserName": self.user,
            },
        )
        self.login_ret = None if data is None else data.get("Ret")
        # some cameras answer without "Ret" or "SessionID": treat that as a failed login
        if data is None or data.get("Ret") not in self.OK_CODES:
            return False
        try:
            self.session = int(data["SessionID"], 16)
        except (KeyError, TypeError, ValueError):
            return False
        self.alive_time = data.get("AliveInterval") or 20
        # the key really ends with a space on many firmwares
        kind = data.get("DeviceType ") or data.get("DeviceType")
        self.device_type = str(kind).strip() if kind else None
        # Only negotiate when the camera answers plain requests with an empty body,
        # like newer firmware does. The negotiation claims a video stream on this
        # connection, and then plaintext cameras refuse to talk (OPTalk Ret 103).
        if await self._plain_reply_is_empty():
            try:
                await self._negotiate_encryption()
            except Exception:  # noqa: BLE001 - never break a working login over this
                self.logger.debug("%s: encryption negotiation failed", self.ip)
                self.encrypt_on = False
        if keepalive:
            self.keep_alive(loop)
        return True

    async def _plain_reply_is_empty(self):
        """True if the camera answers a plain request with an empty body.

        Newer firmware does that until the transport is encrypted. No answer at
        all means the camera is busy or frozen, not that it wants encryption.
        """
        try:
            reply = await self.send(
                1020,
                {"Name": "SystemInfo", "SessionID": "0x%08X" % self.session},
                keep_empty=True,
            )
        except Exception:  # noqa: BLE001 - never break a working login over this
            return False
        return reply == {}

    async def _negotiate_encryption(self):
        """Ask the camera (1413 -> 1414) whether it wants the encrypted transport.

        Plaintext cameras answer without encryption fields, so nothing changes for
        them. Newer firmware answers with NotEncryptMsgID, and from then on config
        messages are AES-encrypted. The plain login above already succeeded, so we
        only switch the per-message encoding, we do not log in again.
        """
        rand_a = base64.b64encode(os.urandom(3))[:4].decode()
        reply = await self.send(
            1413,
            {
                "Name": "OPMonitor",
                "OPMonitor": {
                    "Action": "Claim",
                    "Parameter": {
                        "Channel": 0,
                        "CombinMode": "CONNECT_ALL",
                        "StreamType": "Main",
                        "TransMode": "TCP",
                    },
                },
                "DHParameter": {"RandomStrA": rand_a},
                "SessionID": "0x%08X" % self.session,
            },
        )
        if not isinstance(reply, dict) or "NotEncryptMsgID" not in reply:
            return  # plaintext camera: leave encryption off
        try:
            self.not_encrypt = {int(m) for m in reply["NotEncryptMsgID"]}
        except (TypeError, ValueError):
            self.not_encrypt = set()
        self.encrypt_on = True
        self.logger.info("%s: using encrypted DVRIP transport", self.ip)

    async def getAuthorityList(self):
        data = await self.send(self.QCODES["AuthorityList"])
        if data["Ret"] in self.OK_CODES:
            return data["AuthorityList"]
        else:
            return []

    async def getGroups(self):
        data = await self.send(self.QCODES["Groups"])
        if data["Ret"] in self.OK_CODES:
            return data["Groups"]
        else:
            return []

    async def addGroup(self, name, comment="", auth=None):
        data = await self.set_command(
            "AddGroup",
            {
                "Group": {
                    "AuthorityList": auth or await self.getAuthorityList(),
                    "Memo": comment,
                    "Name": name,
                },
            },
        )
        return data["Ret"] in self.OK_CODES

    async def modifyGroup(self, name, newname=None, comment=None, auth=None):
        g = [x for x in await self.getGroups() if x["Name"] == name]
        if g == []:
            print(f'Group "{name}" not found!')
            return False
        g = g[0]
        data = await self.send(
            self.QCODES["ModifyGroup"],
            {
                "Group": {
                    "AuthorityList": auth or g["AuthorityList"],
                    "Memo": comment or g["Memo"],
                    "Name": newname or g["Name"],
                },
                "GroupName": name,
            },
        )
        return data["Ret"] in self.OK_CODES

    async def delGroup(self, name):
        data = await self.send(
            self.QCODES["DelGroup"],
            {
                "Name": name,
                "SessionID": "0x%08X" % self.session,
            },
        )
        return data["Ret"] in self.OK_CODES

    async def getUsers(self):
        data = await self.send(self.QCODES["Users"])
        if data["Ret"] in self.OK_CODES:
            return data["Users"]
        else:
            return []

    async def addUser(
        self, name, password, comment="", group="user", auth=None, sharable=True
    ):
        g = [x for x in await self.getGroups() if x["Name"] == group]
        if g == []:
            print(f'Group "{group}" not found!')
            return False
        g = g[0]
        data = await self.set_command(
            "AddUser",
            {
                "User": {
                    "AuthorityList": auth or g["AuthorityList"],
                    "Group": g["Name"],
                    "Memo": comment,
                    "Name": name,
                    "Password": self.sofia_hash(password),
                    "Reserved": False,
                    "Sharable": sharable,
                },
            },
        )
        return data["Ret"] in self.OK_CODES

    async def modifyUser(
        self, name, newname=None, comment=None, group=None, auth=None, sharable=None
    ):
        u = [x for x in self.getUsers() if x["Name"] == name]
        if u == []:
            print(f'User "{name}" not found!')
            return False
        u = u[0]
        if group:
            g = [x for x in await self.getGroups() if x["Name"] == group]
            if g == []:
                print(f'Group "{group}" not found!')
                return False
            u["AuthorityList"] = g[0]["AuthorityList"]
        data = await self.send(
            self.QCODES["ModifyUser"],
            {
                "User": {
                    "AuthorityList": auth or u["AuthorityList"],
                    "Group": group or u["Group"],
                    "Memo": comment or u["Memo"],
                    "Name": newname or u["Name"],
                    "Password": "",
                    "Reserved": u["Reserved"],
                    "Sharable": sharable or u["Sharable"],
                },
                "UserName": name,
            },
        )
        return data["Ret"] in self.OK_CODES

    async def delUser(self, name):
        data = await self.send(
            self.QCODES["DelUser"],
            {
                "Name": name,
                "SessionID": "0x%08X" % self.session,
            },
        )
        return data["Ret"] in self.OK_CODES

    async def changePasswd(self, newpass="", oldpass=None, user=None):
        data = await self.send(
            self.QCODES["ModifyPassword"],
            {
                "EncryptType": "MD5",
                "NewPassWord": self.sofia_hash(newpass),
                "PassWord": oldpass or self.password,
                "SessionID": "0x%08X" % self.session,
                "UserName": user or self.user,
            },
        )
        return data["Ret"] in self.OK_CODES

    async def channel_title(self, titles):
        """Set the channel names; the camera then redraws the name on the video."""
        if isinstance(titles, str):
            titles = [titles]
        reply = await self.send(
            self.QCODES["ChannelTitle"],
            {
                "ChannelTitle": titles,
                "Name": "ChannelTitle",
                "SessionID": "0x%08X" % self.session,
            },
        )
        if reply is None:
            raise SomethingIsWrongWithCamera("No reply from camera")
        if reply.get("Ret") not in self.OK_CODES:
            raise CommandFailed("ChannelTitle", reply.get("Ret"))

    async def channel_bitmap(self, width, height, bitmap):
        header = struct.pack("HH12x", width, height)
        self.socket_send(
            struct.pack(
                "BB2xII2xHI",
                255,
                0,
                self.session,
                self.packet_count,
                0x041A,
                len(bitmap) + 16,
            )
            + header
            + bitmap
        )
        reply, rcvd = await self.recv_json()
        if reply and reply["Ret"] != 100:
            return False
        return True

    async def reboot(self):
        await self.set_command("OPMachine", {"Action": "Reboot"})
        self.close()

    def setAlarm(self, func):
        self.alarm_func = func

    def clearAlarm(self):
        self.alarm_func = None

    async def alarmStart(self, loop):
        code = self.QCODES["AlarmSet"]
        await self.send(
            code,
            {"Name": "", "SessionID": f"0x{self.session:08X}"},
            wait_response=False,
        )
        try:
            if await self._read_alarms(self.timeout, code + 1) is None:
                raise SomethingIsWrongWithCamera("No reply to alarm subscription")
        except (OSError, EOFError, TimeoutError) as err:
            raise SomethingIsWrongWithCamera("Alarm subscription interrupted") from err
        self._worker = loop.create_task(self.alarm_worker())

    async def _read_alarms(self, interval, reply_code=None):
        """Dispatch events until the interval expires or the requested reply arrives."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + interval
        while loop.time() < deadline:
            try:
                async with asyncio.timeout_at(deadline):
                    header = await self.socket_reader.readexactly(20)
            except TimeoutError:
                break
            _, _, session, sequence, msgid, size = struct.unpack("BB2xII2xHI", header)
            # Once the header is consumed we must finish this frame or close the link.
            async with asyncio.timeout(self.timeout):
                body = await self.socket_reader.readexactly(size)
            reply = self._parse_body(body)
            if (
                session == self.session
                and msgid == self.QCODES["AlarmInfo"]
                and self.alarm_func
            ):
                self.alarm_func(reply[reply["Name"]], sequence)
            if msgid == reply_code:
                return reply
        return None

    async def alarm_worker(self):
        # The alarm socket has a single reader for events and keepalive replies.
        heartbeat = self.QCODES["KeepAlive"]
        try:
            while self.socket_writer:
                await self._read_alarms(self.alive_time)
                await self.send(
                    heartbeat,
                    {"Name": "KeepAlive", "SessionID": f"0x{self.session:08X}"},
                    wait_response=False,
                )
                reply = await self._read_alarms(self.timeout, heartbeat + 1)
                if not reply or reply.get("Ret") not in self.OK_CODES:
                    break
        except (EOFError, OSError, TimeoutError):
            pass
        except Exception:
            self.logger.exception("Error reading alarms from %s", self.ip)
        finally:
            self.close()

    async def set_remote_alarm(self, state):
        await self.set_command(
            "OPNetAlarm",
            {"Event": 0, "State": state},
        )

    async def keep_alive_worker(self):
        try:
            while self.socket_writer:
                ret = await self.send(
                    self.QCODES["KeepAlive"],
                    {"Name": "KeepAlive", "SessionID": "0x%08X" % self.session},
                )
                if not ret or ret.get("Ret") not in self.OK_CODES:
                    break
                await asyncio.sleep(self.alive_time)
        except (EOFError, OSError, TimeoutError):
            pass
        finally:
            self.close()

    def keep_alive(self, loop):
        self._worker = loop.create_task(self.keep_alive_worker())

    async def keyDown(self, key):
        await self.set_command(
            "OPNetKeyboard",
            {"Status": "KeyDown", "Value": key},
        )

    async def keyUp(self, key):
        await self.set_command(
            "OPNetKeyboard",
            {"Status": "KeyUp", "Value": key},
        )

    async def keyPress(self, key):
        await self.keyDown(key)
        await asyncio.sleep(0.3)
        await self.keyUp(key)

    async def keyScript(self, keys):
        for k in keys:
            if k != " " and k.upper() in self.KEY_CODES:
                await self.keyPress(self.KEY_CODES[k.upper()])
            else:
                await asyncio.sleep(1)

    async def ptz(self, cmd, step=5, preset=-1, ch=0):
        CMDS = [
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
            "SetPreset",
            "GotoPreset",
            "ClearPreset",
            "StartTour",
            "StopTour",
        ]
        # ptz_param = { "AUX" : { "Number" : 0, "Status" : "On" }, "Channel" : ch, "MenuOpts" : "Enter", "POINT" : { "bottom" : 0, "left" : 0, "right" : 0, "top" : 0 }, "Pattern" : "SetBegin", "Preset" : -1, "Step" : 5, "Tour" : 0 }
        ptz_param = {
            "AUX": {"Number": 0, "Status": "On"},
            "Channel": ch,
            "MenuOpts": "Enter",
            "Pattern": "Start",
            "Preset": preset,
            "Step": step,
            "Tour": 1 if "Tour" in cmd else 0,
        }
        return await self.set_command(
            "OPPTZControl",
            {"Command": cmd, "Parameter": ptz_param},
        )

    async def set_info(self, command, data):
        return await self.set_command(command, data, 1040)

    async def set_command(self, command, data, code=None):
        if not code:
            code = self.QCODES[command]
        return await self.send(
            code, {"Name": command, "SessionID": "0x%08X" % self.session, command: data}
        )

    async def get_info(self, command):
        return await self.get_command(command, 1042)

    async def get_command(self, command, code=None):
        if not code:
            code = self.QCODES[command]

        data = await self.send(
            code, {"Name": command, "SessionID": "0x%08X" % self.session}
        )
        if data is None:
            raise SomethingIsWrongWithCamera("No reply from camera")
        if data.get("Ret") in self.OK_CODES and command in data:
            return data[command]
        else:
            return data

    async def get_time(self):
        return datetime.strptime(
            await self.get_command("OPTimeQuery"), self.DATE_FORMAT
        )

    async def set_time(self, time=None):
        if time is None:
            time = datetime.now()
        return await self.set_command("OPTimeSetting", time.strftime(self.DATE_FORMAT))

    async def get_netcommon(self):
        return await self.get_command("NetWork.NetCommon")

    async def get_system_info(self):
        return await self.get_command("SystemInfo")

    async def get_general_info(self):
        return await self.get_command("General")

    async def get_encode_capabilities(self):
        return await self.get_command("EncodeCapability")

    async def get_system_capabilities(self):
        return await self.get_command("SystemFunction")

    async def get_camera_info(self, default_config=False):
        """Request data for 'Camera' from  the target DVRIP device."""
        if default_config:
            code = 1044
        else:
            code = 1042
        return await self.get_command("Camera", code)

    async def get_encode_info(self, default_config=False):
        """Request data for 'Simplify.Encode' from the target DVRIP device.

        Arguments:
        default_config -- returns the default values for the type if True
        """
        if default_config:
            code = 1044
        else:
            code = 1042
        return await self.get_command("Simplify.Encode", code)

    async def recv_json(self, buf=bytearray()):
        p = compile(b".*({.*})")

        packet = await self.socket_recv(0xFFFF)
        if not packet:
            return None, buf
        buf.extend(packet)
        m = p.search(buf)
        if m is None:
            return None, buf
        buf = buf[m.span(1)[1] :]
        return json.loads(m.group(1)), buf

    async def get_upgrade_info(self):
        return await self.get_command("OPSystemUpgrade")

    async def upgrade(self, filename="", packetsize=0x8000, vprint=None):
        if not vprint:
            vprint = lambda x: print(x)

        # Stop the keepalive worker for the whole upgrade: it reads the socket on
        # its own, and a second reader racing with the block replies below breaks
        # the protocol ("read() called while another coroutine is already waiting").
        # The upgrade traffic itself keeps the session alive, so no pings are needed.
        if self._worker is not None:
            self._worker.cancel()
            self._worker = None

        data = await self.set_command(
            "OPSystemUpgrade", {"Action": "Start", "Type": "System"}, 0x5F0
        )
        if data["Ret"] not in self.OK_CODES:
            return data

        vprint("Ready to upgrade")
        blocknum = 0
        sentbytes = 0
        fsize = os.stat(filename).st_size
        rcvd = bytearray()
        with open(filename, "rb") as f:
            while True:
                bytes = f.read(packetsize)
                if not bytes:
                    break
                header = struct.pack(
                    "BB2xII2xHI", 255, 0, self.session, blocknum, 0x5F2, len(bytes)
                )
                self.socket_send(header + bytes)
                blocknum += 1
                sentbytes += len(bytes)

                reply, rcvd = await self.recv_json(rcvd)
                if reply and reply["Ret"] != 100:
                    vprint("Upgrade failed")
                    return reply

                progress = sentbytes / fsize * 100
                vprint(f"Uploaded {progress:.2f}%")
        vprint("End of file")

        pkt = struct.pack("BB2xIIxBHI", 255, 0, self.session, blocknum, 1, 0x05F2, 0)
        self.socket_send(pkt)
        vprint("Waiting for the camera to acknowledge the last packet...")

        # Every block was acknowledged above. The camera acknowledges the end-of-file packet by starting to report its
        # progress: Ret 0, 1, 2 ... 100 as it writes the flash. (It never sends an "empty name, Ret 100" message: an
        # earlier version waited for that and hung.) It does not always get to the end of the numbers, because it reboots
        # by itself, and it never closes the connection, so a read without a time limit would wait forever. Success is
        # that first progress report, i.e. the camera got the whole image; what follows is only shown, and silence or a
        # closed connection ends it. An error code (512-514) is the only failure after that.
        async def next_reply(limit):
            nonlocal rcvd
            try:
                data, rcvd = await asyncio.wait_for(self.recv_json(rcvd), limit)
            except asyncio.TimeoutError:
                return "timeout"
            return data

        reply = await next_reply(120)
        if reply == "timeout" or not reply:
            vprint(
                "Upgrade failed: the camera did not acknowledge the last packet (no progress report)"
            )
            return {"Ret": 0}
        if reply["Ret"] in [512, 513, 514]:
            vprint("Upgrade failed")
            return reply
        vprint(
            f"Last packet acknowledged: the camera has the whole image and is writing it (Upgraded {reply['Ret']}%)"
        )

        while True:
            data = await next_reply(
                10
            )  # progress comes every few seconds; 10 s of silence = it is rebooting
            if data == "timeout" or data is None:
                self.close()
                return {"Ret": 515}  # silent or closed: it is writing / rebooting
            if data["Ret"] in [512, 514, 513]:
                vprint("Upgrade failed")
                return data
            if data["Ret"] == 515:
                vprint("Upgrade successful")
                self.close()
                return data
            vprint(f"Upgraded {data['Ret']}%")
            if data["Ret"] >= 100:
                self.close()
                return {"Ret": 515}

    async def reassemble_bin_payload(self, metadata={}):
        def internal_to_type(data_type, value):
            if data_type == 0x1FC or data_type == 0x1FD:
                if value == 1:
                    return "mpeg4"
                elif value == 2:
                    return "h264"
                elif value == 3:
                    return "h265"
            elif data_type == 0x1F9:
                if value == 1 or value == 6:
                    return "info"
            elif data_type == 0x1FA:
                if value == 0xE:
                    return "g711a"
            elif data_type == 0x1FE and value == 0:
                return "jpeg"
            return None

        def internal_to_datetime(value):
            second = value & 0x3F
            minute = (value & 0xFC0) >> 6
            hour = (value & 0x1F000) >> 12
            day = (value & 0x3E0000) >> 17
            month = (value & 0x3C00000) >> 22
            year = ((value & 0xFC000000) >> 26) + 2000
            return datetime(year, month, day, hour, minute, second)

        length = 0
        buf = bytearray()
        start_time = time.time()

        while True:
            data = await self.receive_with_timeout(20)
            (
                head,
                version,
                session,
                sequence_number,
                total,
                cur,
                msgid,
                len_data,
            ) = struct.unpack("BB2xIIBBHI", data)
            packet = await self.receive_with_timeout(len_data)
            frame_len = 0
            if length == 0:
                media = None
                frame_len = 8
                (data_type,) = struct.unpack(">I", packet[:4])
                if data_type == 0x1FC or data_type == 0x1FE:
                    frame_len = 16
                    (
                        media,
                        metadata["fps"],
                        w,
                        h,
                        dt,
                        length,
                    ) = struct.unpack("BBBBII", packet[4:frame_len])
                    metadata["width"] = w * 8
                    metadata["height"] = h * 8
                    metadata["datetime"] = internal_to_datetime(dt)
                    if data_type == 0x1FC:
                        metadata["frame"] = "I"
                elif data_type == 0x1FD:
                    (length,) = struct.unpack("I", packet[4:frame_len])
                    metadata["frame"] = "P"
                elif data_type == 0x1FA:
                    media, samp_rate, length = struct.unpack("BBH", packet[4:frame_len])
                elif data_type == 0x1F9:
                    media, n, length = struct.unpack("BBH", packet[4:frame_len])
                # special case of JPEG shapshots
                elif data_type == 0xFFD8FFE0:
                    return packet
                else:
                    raise ValueError(data_type)
                if media is not None:
                    metadata["type"] = internal_to_type(data_type, media)
            buf.extend(packet[frame_len:])
            length -= len(packet) - frame_len
            if length == 0:
                return buf
            elapsed_time = time.time() - start_time
            if elapsed_time > self.timeout:
                return None

    async def snapshot(self, channel=0):
        command = "OPSNAP"
        await self.send(
            self.QCODES[command],
            {
                "Name": command,
                "SessionID": "0x%08X" % self.session,
                command: {"Channel": channel},
            },
            wait_response=False,
        )
        packet = await self.reassemble_bin_payload()
        return packet

    async def start_monitor(self, frame_callback, user={}, stream="Main"):
        params = {
            "Channel": 0,
            "CombinMode": "NONE",
            "StreamType": stream,
            "TransMode": "TCP",
        }
        data = await self.set_command(
            "OPMonitor", {"Action": "Claim", "Parameter": params}
        )
        if not data or data.get("Ret") not in self.OK_CODES:
            return data

        await self.send(
            1410,
            {
                "Name": "OPMonitor",
                "SessionID": "0x%08X" % self.session,
                "OPMonitor": {"Action": "Start", "Parameter": params},
            },
            wait_response=False,
        )
        self.monitoring = True
        while self.monitoring:
            meta = {}
            frame = await self.reassemble_bin_payload(meta)
            frame_callback(frame, meta, user)

    def stop_monitor(self):
        self.monitoring = False

    # ---- Helpers used by the Home Assistant integration ----

    async def get_config(self, name):
        """Read a config (cmd 1042). Raise ConfigNotSupported if the camera lacks it."""
        return self._config_value(name, await self._request(1042, name))

    async def get_value(self, name, code):
        """Read a value with another command, e.g. 1020 (status) or 1472 (users)."""
        return self._config_value(name, await self._request(code, name))

    async def get_ability(self, name):
        """Read an ability (cmd 1360). Raise ConfigNotSupported if the camera lacks it."""
        return self._config_value(name, await self._request(1360, name))

    async def set_config(self, name, value):
        """Write a whole config (cmd 1040). Return the DVRIP return code."""
        reply = await self.send(
            1040, {"Name": name, "SessionID": "0x%08X" % self.session, name: value}
        )
        if reply is None:
            raise SomethingIsWrongWithCamera("No reply from camera")
        ret = reply.get("Ret")
        if ret not in self.OK_CODES and ret != 603:
            raise CommandFailed(name, ret)
        return ret

    async def remote_ctrl(self, ctrl_type, msg):
        """OPRemoteCtrl (cmd 4000), e.g. the manual siren."""
        reply = await self.send(
            4000,
            {
                "Name": "OPRemoteCtrl",
                "SessionID": "0x%08X" % self.session,
                "OPRemoteCtrl": {
                    "Type": ctrl_type,
                    "msg": msg,
                    "P1": "0x00000000",
                    "P2": "0x00000000",
                },
            },
        )
        if reply is None:
            raise SomethingIsWrongWithCamera("No reply from camera")
        if reply.get("Ret") not in self.OK_CODES:
            raise CommandFailed("OPRemoteCtrl", reply.get("Ret"))

    async def talk(self, alaw: bytes, packet_size=320):
        """Play 8 kHz mono G.711 A-law audio on the camera speaker."""

        async def chunks():
            yield alaw

        await self.talk_stream(chunks(), packet_size)

    async def talk_stream(self, chunks, packet_size=320):
        """Play A-law audio from an async iterator of byte chunks, in real time.

        Protocol as in go2rtc (pkg/dvrip): OPTalk Claim (1434), Start (1430),
        then OPTalkData (1432) packets with an 8 byte media header.
        Use a dedicated connection: the camera keeps it busy while talking.
        """
        talk = {"Action": "Claim", "AudioFormat": {"EncodeType": "G711_ALAW"}}
        reply = await self.send(
            1434,
            {"Name": "OPTalk", "SessionID": "0x%08X" % self.session, "OPTalk": talk},
        )
        if reply is None:
            raise SomethingIsWrongWithCamera("No reply from camera")
        if reply.get("Ret") not in self.OK_CODES:
            raise CommandFailed("OPTalk", reply.get("Ret"))
        talk = {**talk, "Action": "Start"}
        await self.send(
            1430,
            {"Name": "OPTalk", "SessionID": "0x%08X" % self.session, "OPTalk": talk},
            wait_response=False,
        )
        header = (
            struct.pack(">I", 0x1FA) + bytes([14, 2]) + struct.pack("<H", packet_size)
        )
        loop = asyncio.get_running_loop()
        start = None
        sent = 0  # packets
        buffer = b""
        # While talking, the camera streams its microphone back (msg 1433). Read and
        # drop it, or the connection fills up and the camera stalls.
        drain = asyncio.create_task(self._drain())
        next_keepalive = loop.time() + self.alive_time

        async def send_packet(payload):
            nonlocal start, sent, next_keepalive
            if start is None:
                start = loop.time()
            if loop.time() > next_keepalive:
                # the drain task reads (and drops) the reply
                self._write_raw(1006, self._json_payload("KeepAlive", {}))
                next_keepalive = loop.time() + self.alive_time
            self._write_raw(1432, header + payload)
            sent += 1
            # pace in real time, staying up to 4 packets (160 ms) ahead
            delay = start + (sent - 4) * packet_size / 8000 - loop.time()
            if delay > 0:
                await asyncio.sleep(delay)

        try:
            async for chunk in chunks:
                buffer += chunk
                while len(buffer) >= packet_size:
                    await send_packet(buffer[:packet_size])
                    buffer = buffer[packet_size:]
            if buffer:
                await send_packet(buffer.ljust(packet_size, b"\xd5"))  # A-law silence
            if start is not None:
                # wait until the camera played the last packet
                await asyncio.sleep(
                    max(0, start + sent * packet_size / 8000 - loop.time())
                )
        finally:
            drain.cancel()

    async def _drain(self):
        """Read and drop everything the camera sends."""
        try:
            while self.socket_reader and await self.socket_reader.read(65536):
                pass
        except (OSError, RuntimeError):
            pass

    def _json_payload(self, name, data):
        body = {"Name": name, "SessionID": "0x%08X" % self.session, **data}
        return json.dumps(body).encode() + b"\x0a\x00"

    async def _request(self, code, name):
        reply = await self.send(
            code, {"Name": name, "SessionID": "0x%08X" % self.session}
        )
        if reply is None:
            raise SomethingIsWrongWithCamera("No reply from camera")
        return reply

    def _config_value(self, name, reply):
        ret = reply.get("Ret")
        if ret in (103, 607):
            raise ConfigNotSupported(name, ret)
        if ret not in self.OK_CODES:
            raise CommandFailed(name, ret)
        value = reply.get(name)
        if value is None or value == [None]:
            raise ConfigNotSupported(name, ret)
        return value

    def _write_raw(self, msg, payload: bytes):
        if self.socket_writer is None:
            raise SomethingIsWrongWithCamera("Not connected")
        self.socket_writer.write(
            struct.pack(
                "BB2xII2xHI", 255, 0, self.session, self.packet_count, msg, len(payload)
            )
            + payload
        )
        self.packet_count += 1
