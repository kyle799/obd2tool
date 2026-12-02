"""An ObdLink over an ELM327-compatible adapter (AT commands, ELM327 datasheet v1.4b/v2.x).

The session runs with echo, linefeeds off, spaces and headers on (ATE0 ATL0 ATS1 ATH1), so every CAN
frame is shown with its sender's id and ISO-TP bytes, and isotp.py reassembles them. Only CAN
protocols (6-9) are handled for now; the others stop with NotSupportedYet.
"""

from obd2tool import safety
from obd2tool.errors import LinkError, NotSupportedYet
from obd2tool.isotp import Frame, reassemble
from obd2tool.link import ObdLink
from obd2tool.transport.base import Transport

PROTOCOLS = {
    "1": "SAE J1850 PWM (41.6 kbaud)",
    "2": "SAE J1850 VPW (10.4 kbaud)",
    "3": "ISO 9141-2 (5 baud init)",
    "4": "ISO 14230-4 KWP (5 baud init)",
    "5": "ISO 14230-4 KWP (fast init)",
    "6": "ISO 15765-4 CAN (11 bit id, 500 kbaud)",
    "7": "ISO 15765-4 CAN (29 bit id, 500 kbaud)",
    "8": "ISO 15765-4 CAN (11 bit id, 250 kbaud)",
    "9": "ISO 15765-4 CAN (29 bit id, 250 kbaud)",
    "A": "SAE J1939 CAN (29 bit id, 250 kbaud)",
    "B": "User1 CAN",
    "C": "User2 CAN",
}
CAN_PROTOCOLS = {"6", "7", "8", "9"}

# Lines the ELM327 prints instead of data. "NO DATA" means no ECU answered; the rest are errors.
NO_DATA = "NO DATA"
ERROR_LINES = (
    "?", "UNABLE TO CONNECT", "CAN ERROR", "BUS BUSY", "BUS ERROR", "BUFFER FULL", "DATA ERROR",
    "<DATA ERROR", "FB ERROR", "LV RESET", "STOPPED", "ACT ALERT", "ERR",
)
INFO_LINES = ("SEARCHING...", "BUS INIT: ...OK", "BUS INIT:...OK")


def parse_frame(line: str) -> Frame:
    """'7E8 06 41 00 BE 3F A8 13' (11-bit) or '18 DA F1 10 06 41 00 ...' (29-bit) -> Frame."""
    tokens = line.split()
    try:
        if len(tokens) >= 2 and len(tokens[0]) == 3:
            return Frame(int(tokens[0], 16), bytes(int(t, 16) for t in tokens[1:]))
        if len(tokens) >= 5 and all(len(t) == 2 for t in tokens):
            return Frame(int("".join(tokens[:4]), 16), bytes(int(t, 16) for t in tokens[4:]))
    except ValueError:
        pass
    raise LinkError(f"Can't read the adapter's line: {line!r}")


def check_lines(lines: list[str]) -> list[str]:
    """Drop progress lines; raise on error lines; return the frame lines ([] for NO DATA)."""
    out = []
    for ln in lines:
        up = ln.upper()
        if up in INFO_LINES or up.startswith("SEARCHING"):
            continue
        if up == NO_DATA:
            return []
        if up == "UNABLE TO CONNECT":
            raise LinkError("UNABLE TO CONNECT: no OBD-II reply. Is the ignition on?")
        if up.startswith(ERROR_LINES) or "ERROR" in up:
            raise LinkError(f"Adapter reported: {ln}")
        out.append(ln)
    return out


class Elm327Link(ObdLink):
    def __init__(self, transport: Transport):
        self.t = transport
        self.protocol: str | None = None
        reset = self.at("ATZ", timeout=3.0)
        self.version = next((ln for ln in reset if "ELM" in ln.upper()), " ".join(reset))
        for cmd in ("ATE0", "ATL0", "ATS1", "ATH1", "ATSP0"):
            lines = self.at(cmd)
            if not any("OK" in ln.upper() for ln in lines):
                raise LinkError(f"Adapter didn't accept {cmd}: {lines}")

    def at(self, cmd: str, timeout: float = 2.0) -> list[str]:
        safety.check_at_command(cmd)
        if not cmd.upper().startswith("AT"):
            cmd = "AT" + cmd
        return self.t.request(cmd, timeout=timeout)

    def _connect(self) -> None:
        if self.protocol is not None:
            return
        # The first request makes the adapter search the protocols (ATSP0); it can take ~10 s.
        check_lines(self.t.request("0100", timeout=20.0))
        dpn = "".join(self.at("ATDPN")).strip().upper()
        code = dpn[1:] if dpn.startswith("A") and len(dpn) == 2 else dpn
        if code not in PROTOCOLS:
            raise LinkError(f"Adapter reported an unknown protocol: {dpn!r}")
        if code not in CAN_PROTOCOLS:
            raise NotSupportedYet(f"Protocol {PROTOCOLS[code]} isn't handled yet; only CAN (6-9) is.")
        self.protocol = code

    def _query(self, service: int, data: bytes) -> dict[int, bytes]:
        self._connect()
        cmd = f"{service:02X}{data.hex().upper()}"
        lines = check_lines(self.t.request(cmd, timeout=5.0))
        return reassemble([parse_frame(ln) for ln in lines])

    def describe(self) -> dict[str, str]:
        self._connect()
        return {
            "adapter": self.version,
            "device": " ".join(self.at("AT@1")),
            "voltage": " ".join(self.at("ATRV")),
            "protocol": f"{self.protocol}: {PROTOCOLS[self.protocol]}",
        }

    def close(self) -> None:
        self.t.close()
