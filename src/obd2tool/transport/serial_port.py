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
        self._ser = serial.Serial(port, baud, timeout=0.1)

    def request(self, cmd: str, timeout: float = 5.0) -> list[str]:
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

    def close(self) -> None:
        self._ser.close()


def open_serial(port: str, baud: int | None = None) -> SerialTransport:
    rates = (baud,) if baud else BAUD_CANDIDATES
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
            if any("ELM" in ln.upper() for ln in t.request("ATI", timeout=1.5)):
                return t
        except LinkError as e:
            last_error = e
        t.close()
    raise LinkError(f"No ELM327 answer on {port} at {', '.join(map(str, rates))} baud ({last_error})")
