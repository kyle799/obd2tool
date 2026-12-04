"""KWP2000 reads over a VW TP2.0 channel (ADR-0008): identification, trouble codes, measuring blocks.

Layouts follow VAG Blocks (jazdw/vag-blocks, kwp2000.cpp) where it parses them; where it doesn't (0x18),
ISO 14230-3. A module that refuses a read without a diagnostic session gets `10 89`, as VAG Blocks sends
it, and the read is tried once more (ADR-0010).
"""

from dataclasses import dataclass

from obd2tool.tp20 import Tp20
from obd2tool.uds import NRC_NAMES  # KWP2000 and UDS share most negative response codes

NEGATIVE = 0x7F
KWP_NRC = {**NRC_NAMES, 0x80: "serviceNotSupportedInActiveDiagnosticSession"}


class KwpNegative(Exception):
    def __init__(self, service: int, code: int):
        self.service, self.code = service, code
        super().__init__(f"0x{code:02X} {KWP_NRC.get(code, 'unknown')}")


def _answer(resp: bytes, service: int, prefix: bytes = b"") -> bytes:
    if len(resp) >= 3 and resp[0] == NEGATIVE and resp[1] == service:
        raise KwpNegative(service, resp[2])
    head = bytes([service + 0x40]) + prefix
    if not resp.startswith(head):
        raise KwpNegative(service, 0x10)
    return resp[len(head):]


def _ascii(raw: bytes) -> str:
    return "".join(chr(b) for b in raw if 0x20 <= b < 0x7F).strip()


def start_session(ch: Tp20) -> None:
    """startDiagnosticSession 10 89 (ADR-0010). It ends when the channel closes."""
    _answer(ch.request(b"\x10\x89"), 0x10)


def with_session(ch: Tp20, read):
    """Run `read(ch)`; if the module refuses, start a session and try once more."""
    try:
        return read(ch)
    except KwpNegative:
        start_session(ch)
        return read(ch)


def clear_dtcs(ch: Tp20, grant) -> None:
    """clearDiagnosticInformation 14 FF 00, all groups (ISO 14230-3; ADR-0012)."""
    _answer(ch.request(b"\x14\xff\x00", grant=grant), 0x14)


# Entries of the supported-functions list, as named in domnulvlad/KWP1281-VWTP2.0_converter_ESP32
# (responses.h; reference only). Unverified on a car.
FUNCTION_NAMES = {0x0101: "basic settings (KWP1281 mode)", 0x0102: "output tests, fixed sequence",
                  0x0104: "20-bit coding", 0x0105: "Coding-II", 0x0106: "measuring blocks (KWP1281 mode)",
                  0x0107: "selective output tests", 0x0118: "hex DTCs"}


def supported_functions(ch: Tp20) -> bytes:
    """31 B8 00 00 (ADR-0016): what the module says it supports, as the raw bytes after 71 B8."""
    return _answer(ch.request(b"\x31\xb8\x00\x00"), 0x31, b"\xb8")


def read_raw(ch: Tp20, request: bytes) -> bytes:
    """One read request (`1A xx`, `31 B8 00 00`) and the answer's data after the service byte and the
    echoed first parameter byte, undecoded. Used by `backup` (ADR-0034) to keep answers as they came."""
    return _answer(ch.request(request), request[0], request[1:2])


def parse_identification(data: bytes) -> dict[str, str]:
    """The data of a 1A 9B answer. VAG Blocks reads the first 16 bytes as the part number and bytes 26
    onward as a second string (the component); bytes 16-25 are shown raw."""
    return {"part_number": _ascii(data[:16]), "unnamed_16_25": data[16:26].hex(" ").upper(),
            "component": _ascii(data[26:])}


def identify(ch: Tp20) -> dict[str, str]:
    """readEcuIdentification 1A 9B (see `parse_identification`)."""
    return parse_identification(read_raw(ch, b"\x1a\x9b"))


@dataclass(frozen=True)
class KwpDtc:
    code: int      # 16 bits; VW tools show it as five decimal digits
    status: int

    def text(self) -> str:
        return f"{self.code:05d} (0x{self.code:04X}) status 0x{self.status:02X}"


def read_dtcs(ch: Tp20) -> list[KwpDtc]:
    """readDTCByStatus 18 02 FF 00 (ISO 14230-3): 58, count, then (code hi, code lo, status) each."""
    data = _answer(ch.request(b"\x18\x02\xff\x00"), 0x18)
    count, body = (data[0], data[1:]) if data else (0, b"")
    return [KwpDtc(int.from_bytes(body[i : i + 2], "big"), body[i + 2]) for i in range(0, 3 * count, 3)
            if i + 3 <= len(body)]


def read_block(ch: Tp20, block: int) -> list[tuple[int, int, int]]:
    """readDataByLocalIdentifier 21 nn: measuring block nn as (formula id, a, b) groups, undecoded
    (`blocks.py` turns them into values, ADR-0020)."""
    data = _answer(ch.request(bytes([0x21, block])), 0x21, bytes([block]))
    return [(data[i], data[i + 1], data[i + 2]) for i in range(0, len(data) - 2, 3)]
