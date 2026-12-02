"""Builds synthetic_can11.json: a made-up ELM327 session on an 11-bit 500 kbaud CAN car with two ECUs
(7E8, 7E9). Not recorded from any vehicle; every value here is invented for tests (ADR-0006).

Run: make shell, then python tests/fixtures/make_synthetic.py
"""

import json
from pathlib import Path


def frames(can_id: str, payload: bytes) -> list[str]:
    """ISO-TP frames as the ELM327 prints them with ATS1 ATH1, padded to 8 bytes with 00."""
    def line(data: bytes) -> str:
        return " ".join([can_id] + [f"{b:02X}" for b in data.ljust(8, b"\x00")])

    if len(payload) <= 7:
        return [line(bytes([len(payload)]) + payload)]
    out = [line(bytes([0x10 | (len(payload) >> 8), len(payload) & 0xFF]) + payload[:6])]
    rest, seq = payload[6:], 1
    while rest:
        out.append(line(bytes([0x20 | seq]) + rest[:7]))
        rest, seq = rest[7:], (seq + 1) & 0x0F
    return out


def bitmap(base: int, pids: set[int]) -> bytes:
    bits = 0
    for p in pids:
        if base < p <= base + 0x20:
            bits |= 1 << (31 - (p - base - 1))
    return bits.to_bytes(4, "big")


ENGINE = {0x01, 0x03, 0x04, 0x05, 0x06, 0x07, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F, 0x10, 0x11, 0x1C, 0x1F,
          0x20, 0x21, 0x2F, 0x31, 0x33, 0x40, 0x42, 0x46, 0x5C}
TRANS = {0x01, 0x05, 0x0D}
FREEZE = {0x02, 0x04, 0x05, 0x0C, 0x0D}
VIN = b"REDACTED000000000"

ex: list[tuple[str, list[str]]] = [
    ("ATZ", ["ELM327 v1.5"]),
    ("ATE0", ["OK"]), ("ATL0", ["OK"]), ("ATS1", ["OK"]), ("ATH1", ["OK"]), ("ATM0", ["OK"]), ("ATSP0", ["OK"]),
    ("0100", ["SEARCHING..."] + frames("7E8", b"\x41\x00" + bitmap(0x00, ENGINE))
     + frames("7E9", b"\x41\x00" + bitmap(0x00, TRANS))),
    ("ATDPN", ["A6"]),
    ("ATI", ["ELM327 v1.5"]),
    ("AT@1", ["SYNTHETIC ADAPTER"]),
    ("ATRV", ["12.6V"]),
    ("0100", frames("7E8", b"\x41\x00" + bitmap(0x00, ENGINE)) + frames("7E9", b"\x41\x00" + bitmap(0x00, TRANS))),
    ("0120", frames("7E8", b"\x41\x20" + bitmap(0x20, ENGINE))),
    ("0140", frames("7E8", b"\x41\x40" + bitmap(0x40, ENGINE))),
    ("0900", frames("7E8", b"\x49\x00" + bitmap(0x00, {0x02, 0x04, 0x06, 0x0A}))
     + frames("7E9", b"\x49\x00" + bitmap(0x00, {0x04, 0x06, 0x0A}))),
    ("0902", frames("7E8", b"\x49\x02\x01" + VIN)),
    ("0904", frames("7E8", b"\x49\x04\x02" + b"SYNTHCAL0001".ljust(16, b"\x00") + b"SYNTHCAL0002".ljust(16, b"\x00"))
     + frames("7E9", b"\x49\x04\x01" + b"SYNTHTCM01".ljust(16, b"\x00"))),
    ("0906", frames("7E8", b"\x49\x06\x02\x12\x34\x56\x78\x9A\xBC\xDE\xF0")
     + frames("7E9", b"\x49\x06\x01\x0F\x1E\x2D\x3C")),
    ("090A", frames("7E8", b"\x49\x0A\x01" + b"ECM\x00-EngineControl".ljust(20, b"\x00"))
     + frames("7E9", b"\x49\x0A\x01" + b"TCM\x00-TransmissionCtl".ljust(20, b"\x00")[:20])),
    ("010C", frames("7E8", b"\x41\x0C\x1A\xF8")),
    ("010C", frames("7E8", b"\x41\x0C\x0C\x80")),
    ("010D", frames("7E8", b"\x41\x0D\x00") + frames("7E9", b"\x41\x0D\x00")),
    ("0105", frames("7E8", b"\x41\x05\x7B") + frames("7E9", b"\x41\x05\x7B")),
    ("0104", frames("7E8", b"\x41\x04\x33")),
    ("0142", frames("7E8", b"\x41\x42\x36\xB0")),
    ("0101", frames("7E8", b"\x41\x01\x81\x07\x65\x04") + frames("7E9", b"\x41\x01\x00\x00\x00\x00")),
    ("0103", frames("7E8", b"\x41\x03\x02\x00")),
    ("03", frames("7E8", b"\x43\x01\x01\x33") + frames("7E9", b"\x43\x00")),
    ("07", frames("7E8", b"\x47\x00") + frames("7E9", b"\x47\x00")),
    ("0A", frames("7E8", b"\x4A\x01\x01\x33")),
    ("020000", frames("7E8", b"\x42\x00\x00" + bitmap(0x00, FREEZE))),
    ("020200", frames("7E8", b"\x42\x02\x00\x01\x33")),
    ("020400", frames("7E8", b"\x42\x04\x00\x4C")),
    ("020500", frames("7E8", b"\x42\x05\x00\x6E")),
    ("020C00", frames("7E8", b"\x42\x0C\x00\x0F\xA0")),
    ("020D00", frames("7E8", b"\x42\x0D\x00\x00")),
]

doc = {
    "description": "Two-ECU CAN 11-bit session for tests: MIL on with P0133 stored and permanent.",
    "source": "synthetic (tests/fixtures/make_synthetic.py), not recorded from a vehicle",
    "exchanges": [{"cmd": c, "lines": l} for c, l in ex],
}
Path(__file__).with_name("synthetic_can11.json").write_text(json.dumps(doc, indent=1) + "\n")
