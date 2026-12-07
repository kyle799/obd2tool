"""ObdLink: the boundary between how bytes reach the car and what they mean (ADR-0004).

The decoding in obd.py only uses `ObdLink.query` (SAE J1979, broadcast). Manufacturer reads (ADR-0008) use
`ObdLink.uds` (ISO 14229 to one module, physical addressing) and `ObdLink.uds_scan`. Every one of these
checks the guard in safety.py before anything is sent. An ELM327 adapter (elm327.py) is one link; a raw CAN
link (the ESP32 board later) would be another.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass

from obd2tool import safety
from obd2tool.errors import NotSupportedYet


VOLVO_TESTER = 0x0E80
VOLVO_MODULE_MASK = 0x1FFF
VOLVO_REQUEST_BASE = 0x1C000000 | (VOLVO_TESTER << 13)    # 1DD00000


@dataclass(frozen=True)
class Target:
    """One module reached by physical addressing: requests go to `tx`, answers come from `rx`."""

    tx: int
    rx: int

    @property
    def bits29(self) -> bool:
        return self.tx > 0x7FF

    def __str__(self) -> str:
        w = 8 if self.bits29 else 3
        return f"{self.tx:0{w}X}/{self.rx:0{w}X}"

    @classmethod
    def from_tx(cls, tx: int) -> "Target":
        """The usual answer id: tx + 8 for 11-bit ids (ISO 15765-4); Volvo's pair for a Volvo request id
        (1DD0xxxx, ADR-0050); swapped target and source bytes for 29-bit normal fixed addressing
        (18 DA tt F1 -> 18 DA F1 tt)."""
        if tx <= 0x7FF:
            return cls(tx, tx + 8)
        if tx & ~VOLVO_MODULE_MASK == VOLVO_REQUEST_BASE:
            return cls.volvo(tx & VOLVO_MODULE_MASK)
        return cls(tx, (tx & 0xFFFF0000) | ((tx & 0xFF) << 8) | ((tx >> 8) & 0xFF))

    @classmethod
    def volvo(cls, module: int) -> "Target":
        """Volvo SPA addressing (ADR-0050; public sources, unverified on a car): the tester is 0x0E80 and
        each module has a 13-bit number. Request 1C000000 | tester << 13 | module, answer
        1C000000 | module << 13 | tester. Engine 0x1630: 1DD01630 / 1EC60E80."""
        if not 0 <= module <= VOLVO_MODULE_MASK:
            raise ValueError(f"Volvo module number {module:X} is above {VOLVO_MODULE_MASK:X}")
        return cls(VOLVO_REQUEST_BASE | module, 0x1C000000 | (module << 13) | VOLVO_TESTER)


class ObdLink(ABC):
    # The longest request one `uds` call can send, in bytes. ISO-TP carries up to 4095; an ELM327 less.
    max_request = 4095

    def query(self, service: int, data: bytes = b"", grant: safety.Grant | None = None) -> dict[int, bytes]:
        """Send one OBD request; return each responding ECU's reassembled message, keyed by its CAN
        id. An empty dict means no ECU answered. Refuses anything that isn't read-only."""
        safety.check_obd_request(service, data, grant)
        return self._query(service, data)

    def uds(self, target: Target, payload: bytes, timeout_ms: int | None = None,
            grant: safety.Grant | None = None) -> bytes | None:
        """Send one UDS request to one module; return its reassembled answer, or None if it didn't
        answer. Refuses anything not on the UDS read list."""
        safety.check_uds_request(payload, grant)
        return self._physical(target.tx, _rx_filter(target.rx), payload, timeout_ms).get(target.rx)

    def kwp(self, target: Target, payload: bytes, timeout_ms: int | None = None,
            grant: safety.Grant | None = None) -> bytes | None:
        """Send one KWP2000 request on plain ISO-TP to one module (ADR-0049); return its answer, or None.
        Refuses anything not on the KWP2000 read list."""
        safety.check_kwp_request(payload, grant)
        return self._physical(target.tx, _rx_filter(target.rx), payload, timeout_ms).get(target.rx)

    def uds_scan(self, tx: int, rx_filter: str, payload: bytes, timeout_ms: int) -> dict[int, bytes]:
        """Send one UDS request to `tx`; return every answer whose id matches `rx_filter` (hex digits,
        X for any digit), keyed by the answering id. Used for module discovery."""
        safety.check_uds_request(payload)
        return self._physical(tx, rx_filter, payload, timeout_ms)

    def send_frame(self, can_id: int, data: bytes, grant: safety.Grant | None = None) -> None:
        """Put one normal bus message on the bus, as a module would (ADR-0051), under the guard."""
        safety.check_bus_frame(can_id, data, grant)
        self._send_frame(can_id, data)

    def listen(self, can_id: int, seconds: float) -> list:
        """(time.monotonic() on arrival, frame) for each frame with this id seen within `seconds`; sends
        nothing (ADR-0048, ADR-0051)."""
        raise NotSupportedYet("This link can't listen to the bus.")

    def _send_frame(self, can_id: int, data: bytes) -> None:
        raise NotSupportedYet("This link can't send bus messages.")

    @abstractmethod
    def _query(self, service: int, data: bytes) -> dict[int, bytes]: ...

    def _physical(self, tx: int, rx_filter: str, payload: bytes, timeout_ms: int | None) -> dict[int, bytes]:
        raise NotSupportedYet("This link can't address single modules.")

    @abstractmethod
    def describe(self) -> dict[str, str]:
        """Adapter and protocol facts for `info`."""

    def close(self) -> None:
        pass


def _rx_filter(rx: int) -> str:
    return f"{rx:08X}" if rx > 0x7FF else f"{rx:03X}"
