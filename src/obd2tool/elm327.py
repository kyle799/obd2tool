"""An ObdLink over an ELM327-compatible adapter (AT commands, ELM327 datasheet v1.4b/v2.x).

The session runs with echo, linefeeds off, spaces and headers on (ATE0 ATL0 ATS1 ATH1), so every CAN
frame is shown with its sender's id and ISO-TP bytes, and isotp.py reassembles them. Only CAN
protocols (6-9) are handled for now; the others stop with NotSupportedYet.
"""

import time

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
BITS29 = {"7", "9"}
# The same bit rate with the other id length (ADR-0050).
OTHER_IDS = {"6": "7", "7": "6", "8": "9", "9": "8"}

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


def _ok(lines: list[str]) -> bool:
    return any("OK" in ln.upper() for ln in lines)


class Elm327Link(ObdLink):
    # With CAN auto formatting the adapter sends a request as one single frame: at most 7 data bytes
    # (ELM327 datasheet). Longer answers are reassembled; longer requests are for the raw CAN link (ADR-0043).
    max_request = 7

    def __init__(self, transport: Transport):
        self.t = transport
        self.protocol: str | None = None       # the CAN protocol in use now
        self.obd_protocol: str | None = None   # the one the search found, for OBD-II broadcasts
        # Session settings sent so far (header, receive filter, flow control, formatting, timeout), so
        # each is only sent when it changes. Empty means the adapter's defaults.
        self._settings: dict[str, str] = {}
        reset = self.at("ATZ", timeout=3.0)
        self.version = next((ln for ln in reset if "ELM" in ln.upper()), " ".join(reset))
        for cmd in ("ATE0", "ATL0", "ATS1", "ATH1"):
            lines = self.at(cmd)
            if not _ok(lines):
                raise LinkError(f"Adapter didn't accept {cmd}: {lines}")
        # Memory off, so the protocol search doesn't save what it finds to the adapter's EEPROM
        # (datasheet: "When the memory function is enabled, each time that the ELM327 finds a valid OBD
        # protocol, that protocol will be memorized"). Some clones don't know M0; then that's reported.
        self.memory_off = _ok(self.at("ATM0"))
        if not _ok(self.at("ATSP0")):
            raise LinkError("Adapter didn't accept ATSP0")

    def at(self, cmd: str, timeout: float = 2.0, grant: safety.Grant | None = None) -> list[str]:
        safety.check_at_command(cmd, grant)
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
        self.protocol = self.obd_protocol = code

    def _ids(self, bits29: bool) -> None:
        """Switch to the protocol with this id length at the same bit rate, in RAM (ATTP, ADR-0050): Volvo's
        modules answer 29-bit ids on cars whose OBD-II runs on 11-bit ids."""
        if (self.protocol in BITS29) == bits29:
            return
        if not self.memory_off:
            raise LinkError("The adapter refused ATM0, so switching between 11 and 29-bit ids could save "
                            "the protocol to its memory; not switching.")
        code = OTHER_IDS[self.protocol]
        lines = self.at(f"ATTP{code}")
        if not _ok(lines):
            raise LinkError(f"Adapter didn't accept ATTP{code}: {lines}")
        self.protocol = code
        # The header the adapter keeps is the other length's now: send one before the next request.
        self._settings["sh"] = "unknown"

    def _header(self, can_id: int) -> None:
        """11-bit: ATSH with three digits. 29-bit: the top five bits with ATCP and the rest with a 3-byte
        ATSH, the form the published Volvo examples use (ADR-0050)."""
        if can_id <= 0x7FF:
            self._set("sh", f"ATSH{can_id:03X}")
            return
        self._set("cp", f"ATCP{can_id >> 24:02X}")
        self._set("sh", f"ATSH{can_id & 0xFFFFFF:06X}")

    def _set(self, key: str, cmd: str) -> None:
        if self._settings.get(key) == cmd:
            return
        lines = self.at(cmd)
        if not _ok(lines):
            raise LinkError(f"Adapter didn't accept {cmd}: {lines}")
        self._settings[key] = cmd

    def _broadcast_settings(self) -> None:
        """Back to the OBD-II defaults after talking to single modules."""
        if self.protocol != self.obd_protocol:
            self._ids(self.obd_protocol in BITS29)
        if not self._settings:
            return
        bits29 = self.protocol in BITS29
        for key, cmd in (("r", "ATR1"), ("caf", "ATCAF1"), ("fcsm", "ATFCSM0"), ("cra", "ATCRA"), ("cp", "ATCP18"),
                         ("sh", "ATSHDB33F1" if bits29 else "ATSH7DF"), ("st", "ATST32"), ("at", "ATAT1"),
                         ("v", "ATV0")):
            if key in self._settings or (key == "sh" and "cp" in self._settings):
                self._set(key, cmd)
        self._settings.clear()

    def _timeout(self, timeout_ms: int | None) -> None:
        # ATST counts 4 ms steps; 0x32 (about 200 ms) is the adapter's default.
        steps = 0x32 if timeout_ms is None else max(1, min(0xFF, round(timeout_ms / 4)))
        self._set("st", f"ATST{steps:02X}")

    def _physical(self, tx: int, rx_filter: str, payload: bytes, timeout_ms: int | None) -> dict[int, bytes]:
        """One ISO-TP request to `tx` (the adapter adds the PCI byte), with the adapter's flow control
        sent from `tx` too, so multi-frame answers from non-OBD id pairs arrive (datasheet p. 61)."""
        self._connect()
        width = 8 if tx > 0x7FF else 3
        self._ids(tx > 0x7FF)
        if "r" in self._settings:
            self._set("r", "ATR1")
        self._set("caf", "ATCAF1")
        if "v" in self._settings:
            self._set("v", "ATV0")
        self._header(tx)
        self._set("cra", f"ATCRA{rx_filter}")
        self._set("fcsh", f"ATFCSH{tx:0{width}X}")
        self._set("fcsd", "ATFCSD300000")
        self._set("fcsm", "ATFCSM1")
        self._timeout(timeout_ms)
        lines = check_lines(self.t.request(payload.hex().upper(), timeout=5.0))
        return reassemble([parse_frame(ln) for ln in lines])

    def _raw_frames(self, send_id: int, rx_filter: str, frame: bytes, timeout_ms: int) -> list[Frame]:
        """Send one CAN frame exactly as given (no PCI byte, CAF0) and return the frames that arrive
        before the timeout. Only tp20.py calls this, after its own guard (tests/test_safety.py)."""
        self._connect()
        self._ids(False)
        if "r" in self._settings:
            self._set("r", "ATR1")
        self._set("caf", "ATCAF0")
        # Adaptive timing off: after fast OBD answers the adapter waits less than ATST allows, and a
        # module reached through the gateway answers later than that (Q7, 2026-12-03: no answer).
        self._set("at", "ATAT0")
        # Frames at their own length: TP2.0 modules ignore a setup frame padded to 8 bytes.
        self._set("v", "ATV1")
        self._header(send_id)
        self._set("cra", f"ATCRA{rx_filter}")
        self._timeout(timeout_ms)
        lines = check_lines(self.t.request(frame.hex(" ").upper(), timeout=5.0))
        return [parse_frame(ln) for ln in lines]

    def _send_frame(self, can_id: int, data: bytes) -> None:
        """One bus message exactly as given (ADR-0051): raw (CAF0), at its own length (V1), and with
        responses off (R0), so the adapter returns as soon as it is sent."""
        self._connect()
        self._ids(can_id > 0x7FF)
        self._set("caf", "ATCAF0")
        self._set("v", "ATV1")
        self._set("r", "ATR0")
        self._header(can_id)
        check_lines(self.t.request(data.hex(" ").upper(), timeout=2.0))

    def listen(self, can_id: int, seconds: float) -> list[tuple[float, Frame]]:
        frames: list[tuple[float, Frame]] = []
        self.monitor(seconds, lambda f: frames.append((time.monotonic(), f)), rx_filter=f"{can_id:03X}")
        return [(t, f) for t, f in frames if f.can_id == can_id]

    def _query(self, service: int, data: bytes) -> dict[int, bytes]:
        self._connect()
        self._broadcast_settings()
        cmd = f"{service:02X}{data.hex().upper()}"
        lines = check_lines(self.t.request(cmd, timeout=5.0))
        return reassemble([parse_frame(ln) for ln in lines])

    def monitor(self, seconds: float, on_frame, rx_filter: str = "") -> int:
        """Everything on the bus for `seconds`, each frame to `on_frame` (ADR-0048). The adapter is put in
        silent monitoring (ATCSM1: it acknowledges nothing) and ATMA; nothing is sent on the bus but the
        protocol search's first OBD request. A busy bus overflows the adapter's buffer (BUFFER FULL) and
        stops it; it is started again until the time is up. Returns how many times that happened."""
        monitor = getattr(self.t, "monitor", None)
        if monitor is None:
            raise LinkError("This connection can't stream (a replay?): monitoring needs the adapter.")
        self._connect()
        self._set("caf", "ATCAF0")       # raw frames, as they are on the bus
        if rx_filter:
            self._ids(len(rx_filter) == 8)
        self._set("cra", f"ATCRA{rx_filter}")   # every id, or the one asked for
        if not _ok(self.at("ATCSM1")):
            raise LinkError("The adapter refused ATCSM1 (silent monitoring); not monitoring, so that it "
                            "acknowledges nothing on the bus.")
        safety.check_at_command("ATMA")
        stops = 0
        end = time.monotonic() + seconds

        def on_line(line: str) -> None:
            nonlocal stops
            up = line.upper()
            if up.startswith(ERROR_LINES) or "ERROR" in up:
                return
            try:
                on_frame(parse_frame(line))
            except LinkError:
                pass                      # a partial line cut by the stop

        while True:
            left = end - time.monotonic()
            if left <= 0 or not monitor("ATMA", left, on_line):
                break
            stops += 1
        return stops

    def describe(self) -> dict[str, str]:
        self._connect()
        return {
            "adapter": self.version,
            "device": " ".join(self.at("AT@1")),
            "voltage": " ".join(self.at("ATRV")),
            "protocol": f"{self.protocol}: {PROTOCOLS[self.protocol]}",
            "memory": "off (nothing saved to the adapter)" if self.memory_off else "adapter refused ATM0",
        }

    def close(self) -> None:
        self.t.close()
