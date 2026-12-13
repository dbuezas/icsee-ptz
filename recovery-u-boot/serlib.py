"""Serial port helper for the XM530 camera.
Appends ALL serial traffic (read and sent) to log.log, to watch live with tail -f.
Reopens the port by itself if the FTDI adapter drops.
The serial port is $XM_SERIAL_PORT, or else the first /dev/cu.usbserial-* (a USB serial adapter on a Mac).
"""

import glob, os, termios, time

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = (
    os.environ.get("XM_SERIAL_PORT")
    or (sorted(glob.glob("/dev/cu.usbserial-*")) or ["/dev/cu.usbserial"])[0]
)
LOG_ALL = os.path.join(HERE, "log.log")
PW = "#Ux6@9V&4_Rz"  # generic u-boot password of these XM cameras


class Port:
    def __init__(self):
        self.fd = None
        self.allf = open(LOG_ALL, "a", buffering=1)
        self._stamp("=== serial session opened ===")
        self.open()

    def _stamp(self, m):
        self.allf.write(f"\n----- [{time.strftime('%H:%M:%S')}] {m} -----\n")
        self.allf.flush()

    def open(self):
        while True:
            if os.path.exists(PORT):
                try:
                    self.fd = os.open(PORT, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
                    a = termios.tcgetattr(self.fd)
                    a[0] = 0
                    a[1] = 0
                    a[2] = termios.CS8 | termios.CLOCAL | termios.CREAD
                    a[3] = 0
                    a[4] = termios.B115200
                    a[5] = termios.B115200
                    termios.tcsetattr(self.fd, termios.TCSANOW, a)
                    return
                except OSError:
                    pass
            time.sleep(0.3)

    def write(self, b):
        try:
            os.write(self.fd, b)
        except OSError:
            self._stamp("(port dropped while writing; reopening)")
            self.open()
            os.write(self.fd, b)

    def read_for(self, dur):
        out = b""
        t0 = time.time()
        while time.time() - t0 < dur:
            try:
                d = os.read(self.fd, 4096)
                if d:
                    out += d
                    self.allf.write(d.decode("latin-1"))
                    self.allf.flush()
                else:
                    time.sleep(0.01)
            except BlockingIOError:
                time.sleep(0.01)
            except OSError:
                self._stamp("(port dropped while reading; reopening)")
                self.open()
        return out.decode("latin-1")

    def send(self, cmd):
        """Sends a command (+CR) and marks it in log.log."""
        self.allf.write(f"\n[>>> {cmd!r}]\n")
        self.allf.flush()
        self.write(cmd.encode("latin-1") + b"\r")

    def ensure_uboot(self, catch_timeout=90):
        """Gets the u-boot console ready (logs in with the password if needed)."""
        # Ctrl+C with no pause from the first moment: autoboot lasts 1 s and must not be
        # missed while waiting for something else. A Ctrl+C at the prompt does no harm.
        self._stamp("catching u-boot with Ctrl+C")
        self.write(b"\r")
        t0 = time.time()
        acc = ""
        pw_sent = 0.0
        while time.time() - t0 < catch_timeout:
            self.write(b"\x03")
            acc += self.read_for(0.05)
            tail = acc[-300:]
            if "Password:" in tail and time.time() - pw_sent > 2:
                self.write(PW.encode("latin-1") + b"\r")
                pw_sent = time.time()
                acc += self.read_for(1.0)
                tail = acc[-300:]
            if tail.rstrip().endswith("U-Boot>") or "U-Boot> " in tail[-20:]:
                self.write(b"\r")
                if "U-Boot>" in self.read_for(0.5):
                    return True
        return False

    def read_until(self, token="U-Boot>", timeout=10):
        """Reads until `token` shows up (stops as soon as it does). Logs everything."""
        out = b""
        t0 = time.time()
        tb = token.encode("latin-1")
        while time.time() - t0 < timeout:
            try:
                d = os.read(self.fd, 4096)
                if d:
                    out += d
                    self.allf.write(d.decode("latin-1"))
                    self.allf.flush()
                    if tb in out[-(len(tb) + 4096) :]:
                        break
                else:
                    time.sleep(0.002)
            except BlockingIOError:
                time.sleep(0.002)
            except OSError:
                self._stamp("(port dropped while reading; reopening)")
                self.open()
        return out.decode("latin-1")

    def cmd(self, c, timeout=10):
        """Sends a command and waits only until the prompt."""
        self.send(c)
        return self.read_until("U-Boot>", timeout)

    def ensure_uboot_wd(self, tries=3, wait_s=60):
        """Like ensure_uboot, but if it does not answer, asks for a power cycle by hand and tries again."""
        if self.ensure_uboot(catch_timeout=10):
            return True
        for _ in range(tries):
            print(
                "No u-boot prompt: turn the camera's power off and on now.", flush=True
            )
            self._stamp("waiting for a power cycle by hand")
            if self.ensure_uboot(catch_timeout=wait_s):
                return True
        return False


class flash_lock:
    """with flash_lock(): ... -> tells the user not to cut the power while the flash is written."""

    def __enter__(self):
        print("Writing the flash: do NOT cut the camera's power.", flush=True)
        return self

    def __exit__(self, *a):
        print("Flash write finished.", flush=True)
