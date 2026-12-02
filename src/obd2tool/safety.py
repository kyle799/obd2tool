"""The read-only guard (ADR-0002, ADR-0008). Every request to a vehicle passes through one of
`check_obd_request` (SAE J1979), `check_uds_request` (ISO 14229, physical addressing) or
`check_kwp_request` (KWP2000 over VW TP2.0); every adapter command through `check_at_command`. All are
allowlists: anything not listed is refused before it reaches the adapter.

Changing either list needs a new ADR and a test (see CLAUDE.md).
"""

import re

from obd2tool.errors import WriteBlocked

# SAE J1979 services that only read.
READ_ONLY_SERVICES = {
    0x01: "current data",
    0x02: "freeze frame data",
    0x03: "stored DTCs",
    0x06: "on-board monitoring test results",
    0x07: "pending DTCs",
    0x09: "vehicle information",
    0x0A: "permanent DTCs",
}

# Services that are refused, with the reason printed to the user.
KNOWN_WRITES = {
    0x04: "clears DTCs, freeze frames and readiness monitors",
    0x08: "requests control of an on-board system or test (active test)",
}

# ELM327 commands that only configure the session or read the adapter. None writes the adapter's
# EEPROM or anything on the vehicle. Compared without spaces, upper case, without the "AT" prefix.
READ_ONLY_AT = {
    "Z",      # reset the adapter
    "WS",     # warm start
    "E0", "E1",  # echo
    "L0", "L1",  # linefeeds
    "S0", "S1",  # spaces
    "H0", "H1",  # headers
    "SP0",    # protocol: automatic
    "DP", "DPN",  # describe protocol
    "I", "@1",  # version, device description
    "RV",     # input voltage
    "AT0", "AT1", "AT2",  # adaptive timing
    "CAF1",   # CAN auto formatting on (the default)
    # ADR-0008: manufacturer reads. Each of these only changes the adapter's session settings in RAM;
    # AT D / AT Z restore them (ELM327 datasheet ELM327DSK, pages 14-26, 61).
    "M0",     # memory off: a protocol found by the search is not saved to the adapter's EEPROM
    "CAF0",   # CAN auto formatting off (raw frames, for VW TP2.0)
    "CRA",    # reset the receive filter
    "FCSM0", "FCSM1",  # flow control: automatic, or the header and data set below
}

# ADR-0008: commands with an argument. The argument shape is part of the allowlist.
READ_ONLY_AT_PATTERNS = [
    re.compile(r"SH[0-9A-F]{3}"),        # 11-bit CAN header (the id requests are sent with)
    re.compile(r"SH[0-9A-F]{8}"),        # 29-bit CAN header
    re.compile(r"CRA[0-9A-FX]{3}"),      # receive only this 11-bit id (X: any digit)
    re.compile(r"CRA[0-9A-FX]{8}"),      # same, 29-bit
    re.compile(r"FCSH[0-9A-F]{3}"),      # flow control header, 11-bit
    re.compile(r"FCSH[0-9A-F]{8}"),      # flow control header, 29-bit
    re.compile(r"FCSD30[0-9A-F]{4}"),    # flow control data: only "continue to send" (0x30), BS, STmin
    re.compile(r"ST[0-9A-F]{2}"),        # response timeout, x 4 ms
]

# ISO 14229 (UDS) services that only read, and for 0x19 and 0x3E the sub-functions allowed.
# Names: ISO 14229-1, as named in python-udsoncan (MIT) v1.26.1.
UDS_READ_SERVICES = {
    0x22: "ReadDataByIdentifier",
    0x19: "ReadDTCInformation",
    0x3E: "TesterPresent",
}
UDS_READ_SUBFUNCTIONS = {
    0x19: {0x01: "reportNumberOfDTCByStatusMask", 0x02: "reportDTCByStatusMask",
           0x04: "reportDTCSnapshotRecordByDTCNumber", 0x06: "reportDTCExtendedDataRecordByDTCNumber",
           0x0A: "reportSupportedDTCs"},
    0x3E: {0x00: "zeroSubFunction", 0x80: "zeroSubFunction, no response"},
}
UDS_KNOWN_WRITES = {
    0x10: "changes the diagnostic session (RO-3)",
    0x11: "resets the ECU",
    0x14: "clears DTCs (RO-1)",
    0x27: "security access (RO-3)",
    0x28: "disables communication",
    0x2E: "writes a data identifier: coding or adaptation (RO-4)",
    0x2F: "controls an input or output: active test (RO-2)",
    0x31: "runs a routine (RO-2)",
    0x34: "starts a download: programming (RO-8)",
    0x35: "starts an upload: firmware read (RO-7)",
    0x36: "transfers data: programming (RO-8)",
    0x3D: "writes memory",
    0x85: "turns DTC recording off or on",
}

# KWP2000 services that only read, as used over VW TP2.0 (VAG Blocks, jazdw/vag-blocks, as a reference).
KWP_READ_SERVICES = {
    0x1A: "readEcuIdentification",
    0x18: "readDTCByStatus",
    0x21: "readDataByLocalIdentifier (measuring blocks)",
    0x3E: "testerPresent",
}
KWP_KNOWN_WRITES = {
    0x10: "starts a diagnostic session (RO-3)",
    0x14: "clears DTCs (RO-1)",
    0x27: "security access (RO-3)",
    0x2E: "writes data by identifier (RO-4)",
    0x3B: "writes data by local identifier: coding or adaptation (RO-4)",
    0x31: "starts a routine (RO-2)",
    0x30: "input/output control (RO-2)",
    0x34: "requests a download (RO-8)",
    0x36: "transfers data (RO-8)",
}


def check_obd_request(service: int) -> None:
    if service in READ_ONLY_SERVICES:
        return
    reason = KNOWN_WRITES.get(service, "not on the read-only list")
    raise WriteBlocked(
        f"Refused OBD service 0x{service:02X}: {reason}. This tool is read-only (ADR-0002)."
    )


def check_uds_request(payload: bytes) -> None:
    if not payload:
        raise WriteBlocked("Refused an empty UDS request.")
    sid = payload[0]
    if sid in UDS_READ_SERVICES:
        allowed = UDS_READ_SUBFUNCTIONS.get(sid)
        if allowed is None:
            return
        if len(payload) >= 2 and payload[1] in allowed:
            return
        sub = f"0x{payload[1]:02X}" if len(payload) >= 2 else "none"
        raise WriteBlocked(f"Refused UDS 0x{sid:02X} sub-function {sub}: not on the read-only list (ADR-0008).")
    reason = UDS_KNOWN_WRITES.get(sid, "not on the read-only list")
    raise WriteBlocked(f"Refused UDS service 0x{sid:02X}: {reason}. Reads only (ADR-0002, ADR-0008).")


def check_kwp_request(payload: bytes) -> None:
    if payload and payload[0] in KWP_READ_SERVICES:
        return
    sid = payload[0] if payload else None
    reason = KWP_KNOWN_WRITES.get(sid, "not on the read-only list") if sid is not None else "empty"
    name = f"0x{sid:02X}" if sid is not None else "(empty)"
    raise WriteBlocked(f"Refused KWP2000 service {name}: {reason}. Reads only (ADR-0002, ADR-0008).")


def check_at_command(cmd: str) -> None:
    body = cmd.replace(" ", "").upper()
    if body.startswith("AT"):
        body = body[2:]
    if body in READ_ONLY_AT or any(p.fullmatch(body) for p in READ_ONLY_AT_PATTERNS):
        return
    raise WriteBlocked(f"Refused adapter command AT{body}: not on the read-only list (ADR-0002).")
