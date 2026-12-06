"""ELM327 over a serial port (USB). The adapter's USB chip and baud rate are not assumed: `open_serial`
tries the common rates until the adapter answers ATI."""

import glob
import time

from obd2tool.errors import LinkError

BAUD_CANDIDATES = (38400, 115200, 9600, 230400, 500000)


def list_ports() -> list[str]:
    return sorted(glob.glob("/dev/serial/by-id/*"))


class SerialTransport:
    def __init__(self, port: str, baud: int):
        import serial  # pyserial; imported here so tests and replays don't need it

        self.port = port
        self.baud = baud
        if is_url(port):     # socket://HOST:PORT: the phone relay (ADR-0052), or any pyserial URL
            self._ser = serial.serial_for_url(port, baudrate=baud, timeout=0.1)
        else:
            self._ser = serial.Serial(port, baud, timeout=0.1)

    def request(self, cmd: str, timeout: float = 5.0) -> list[str]:
        try:
            return self._request(cmd, timeout)
        except OSError as e:     # pyserial's SerialException too: the adapter, or the phone (ADR-0052), went away
            raise LinkError(f"The adapter link failed after {cmd!r}: {e}") from e

    def _request(self, cmd: str, timeout: float) -> list[str]:
        self._ser.reset_input_buffer()
        self._ser.write(cmd.encode("ascii") + b"\r")
        buf = bytearray()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            chunk = self._ser.read(256)
            if chunk:
                buf += chunk
                if b">" in chunk:
                    break
        else:
            raise LinkError(f"No prompt from the adapter within {timeout:.0f} s after {cmd!r}")
        text = buf.decode("ascii", errors="replace").replace(">", "")
        lines = [ln.strip() for ln in text.replace("\n", "\r").split("\r")]
        return [ln for ln in lines if ln and ln.replace(" ", "").upper() != cmd.replace(" ", "").upper()]

    def monitor(self, cmd: str, seconds: float, on_line) -> bool:
        """ADR-0048: stream ATMA's lines for `seconds`; any character sent stops it (ELM327 datasheet)."""
        self._ser.reset_input_buffer()
        self._ser.write(cmd.encode("ascii") + b"\r")
        buf = bytearray()
        deadline = time.monotonic() + seconds
        stopped_itself = False

        def flush(final: bool) -> None:
            nonlocal buf
            text = buf.decode("ascii", errors="replace").replace("\n", "\r")
            parts = text.split("\r")
            rest = "" if final else parts.pop()
            for ln in parts:
                ln = ln.replace(">", "").strip()
                if ln and ln.replace(" ", "").upper() != cmd.upper():
                    on_line(ln)
            buf = bytearray(rest.encode("ascii"))

        while time.monotonic() < deadline:
            chunk = self._ser.read(256)
            if chunk:
                buf += chunk
                if b">" in chunk:          # the adapter stopped by itself
                    stopped_itself = True
                    break
                flush(False)
        if not stopped_itself:
            self._ser.write(b"\r")
            end = time.monotonic() + 2.0
            while time.monotonic() < end:
                chunk = self._ser.read(256)
                buf += chunk
                if b">" in chunk:
                    break
        flush(True)
        return stopped_itself

    def close(self) -> None:
        self._ser.close()


def is_url(port: str) -> bool:
    return "://" in port


def open_serial(port: str, baud: int | None = None) -> SerialTransport:
    # A URL has no baud rate of its own: one try, with time for the round trip through a phone (ADR-0052).
    rates = (baud,) if baud else (BAUD_CANDIDATES[:1] if is_url(port) else BAUD_CANDIDATES)
    ati_timeout = 5.0 if is_url(port) else 1.5
    last_error: Exception | None = None
    for rate in rates:
        try:
            t = SerialTransport(port, rate)
        except Exception as e:  # pyserial raises its own SerialException
            raise LinkError(f"Can't open {port}: {e}") from e
        try:
            t.request("", timeout=0.5)  # clear any partial command
        except LinkError:
            pass
        try:
            if any("ELM" in ln.upper() for ln in t.request("ATI", timeout=ati_timeout)):
                return t
        except LinkError as e:
            last_error = e
        t.close()
    raise LinkError(f"No ELM327 answer on {port} at {', '.join(map(str, rates))} baud ({last_error})")
