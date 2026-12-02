"""Builds synthetic_can11.json: a made-up ELM327 session on an 11-bit 500 kbaud CAN car with two ECUs
(7E8, 7E9), and synthetic_diesel.json: one made-up ECU answering the diesel and aftertreatment PIDs
(ADR-0023). Not recorded from any vehicle; every value here is invented for tests (ADR-0006).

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


# --- synthetic_diesel.json: one ECU (7E8) with the multi-field diesel PIDs of ADR-0023. It models no
# vehicle: round numbers, bank 1 and turbocharger A only (no 76, 79, 7B), and FF bytes in some values
# that byte A flags as not supported, to show that they are not decoded.
DIESEL = {
    0x0C: "0C80",                                   # 800 rpm
    0x5C: "8C",                                     # 100 °C
    0x5E: "00C8",                                   # 10.00 L/h
    0x61: "96", 0x62: "91", 0x63: "03E8",           # 25 %, 20 %, 1000 N·m
    0x69: "07" "33" "30" "80" "FFFFFF",             # EGR A: 20.0 %, 18.8 %, error 0 %; B not supported
    0x6B: "01" "8C" "000000",                       # sensor A 100 °C
    0x6D: "07" "1388" "1324" "50" "0000000000",     # 50000 kPa commanded, 49000 kPa, 40 °C; B not supported
    0x70: "07" "1900" "1880" "0000" "0000" "02",    # 200 kPa commanded, 196 kPa, A closed loop
    0x71: "07" "80" "7B" "0000" "01",               # 50.2 %, 48.2 %, A open loop
    0x73: "01" "2710" "0000",                       # 100.00 kPa
    0x74: "01" "1388" "0000",                       # 50000 rpm
    0x75: "0F" "3C" "8C" "1130" "0F3C",             # 20 °C, 100 °C, 400.0 °C, 350.0 °C
    0x77: "01" "50" "000000",                       # 40 °C
    0x78: "07" "1130" "0F3C" "0DAC" "FFFF",         # 400.0, 350.0, 310.0 °C; sensor 4 not supported
    0x7A: "01" "01F4" "0000" "0000",                # 5.00 kPa
    0x7C: "03" "0F3C" "0ED8" "0000" "0000",         # 350.0, 340.0 °C
    0x7F: "03" "00015180" "00000E10" "00000000",    # 86400 s, 3600 s
    0x83: "23" "0064" "FFFF" "0000" "0000",         # 100 ppm; sensor 2 supported, no result
    0x85: "0F" "00C8" "00C8" "CC" "00000000",       # 1.000 L/h, 1.000 L/h, 80.0 %, 0 s
    0x88: "00" "0000" "0000" "03E8" "000000000000",  # nothing active, 1000 km into the block
    0x8B: "73" "03" "80" "012C" "01F4",             # regenerating, active, 50.2 %, 300 min, 500 km
    0x9B: "3F" "82" "3C" "CC",                      # proper mixture, 32.50 %, 20 °C, 80.0 %
    0xA1: "01" "005A" "0000" "0000" "0000",         # 90 ppm
    0xA4: "03" "40" "03E8",                         # gear 4, ratio 1.000
}
DIESEL_PIDS = set(DIESEL) | {0x20, 0x40, 0x60, 0x80, 0xA0}
diesel: list[tuple[str, list[str]]] = [
    ("ATZ", ["ELM327 v1.5"]),
    ("ATE0", ["OK"]), ("ATL0", ["OK"]), ("ATS1", ["OK"]), ("ATH1", ["OK"]), ("ATM0", ["OK"]), ("ATSP0", ["OK"]),
    ("0100", ["SEARCHING..."] + frames("7E8", b"\x41\x00" + bitmap(0x00, DIESEL_PIDS))),
    ("ATDPN", ["A6"]),
    ("ATI", ["ELM327 v1.5"]),
    ("AT@1", ["SYNTHETIC ADAPTER"]),
    ("ATRV", ["12.6V"]),
]
diesel += [(f"01{base:02X}", frames("7E8", bytes([0x41, base]) + bitmap(base, DIESEL_PIDS)))
           for base in (0x00, 0x20, 0x40, 0x60, 0x80, 0xA0)]
diesel += [(f"01{pid:02X}", frames("7E8", bytes([0x41, pid]) + bytes.fromhex(data))) for pid, data in DIESEL.items()]

doc = {
    "description": "One made-up ECU answering the SAE J1979 diesel and aftertreatment PIDs (ADR-0023).",
    "source": "synthetic (tests/fixtures/make_synthetic.py), not recorded from a vehicle",
    "exchanges": [{"cmd": c, "lines": l} for c, l in diesel],
}
Path(__file__).with_name("synthetic_diesel.json").write_text(json.dumps(doc, indent=1) + "\n")
