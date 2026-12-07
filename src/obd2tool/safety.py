"""The guard (ADR-0002, ADR-0008, ADR-0010, ADR-0011). Every request to a vehicle passes through one of
`check_obd_request` (SAE J1979), `check_uds_request` (ISO 14229, physical addressing) or
`check_kwp_request` (KWP2000 over VW TP2.0); every adapter command through `check_at_command`. All are
allowlists: anything not listed is refused before it reaches the adapter.

Reads pass on their own. A state change passes only with a `Grant`: the owner's approval of one
capability on one vehicle for a session (approvals.py), and only if the exact request is on that
capability's list in `WRITE_CAPABILITIES`.

Changing a list needs a new ADR and a test (see CLAUDE.md).
"""

import re
import time
from dataclasses import dataclass, field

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
    "V0", "V1",  # variable frame length off (the default) / on: frames go out with their own length
    "FCSM0", "FCSM1",  # flow control: automatic, or the header and data set below
    # ADR-0048: `bus record --elm`. CSM1 keeps the adapter silent while it monitors (it doesn't acknowledge
    # frames; datasheet "CAN Silent Monitoring", the default on v1.4+); MA prints every frame on the bus
    # until any character is sent. Neither sends a frame.
    "CSM1",
    "MA",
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
    # ADR-0050: Volvo's 29-bit ids on a car whose OBD-II runs on 11-bit ids. CP sets the top five bits of a
    # 29-bit header (the rest come from a 3-byte SH); TP switches to another CAN protocol in RAM. The link
    # sends TP only with memory off (ATM0), so nothing is saved to the adapter's EEPROM (TP saves a protocol
    # only with memory on, datasheet "TP h").
    re.compile(r"CP[01][0-9A-F]"),       # 29-bit priority bits, 00-1F
    re.compile(r"SH[0-9A-F]{6}"),        # 29-bit CAN header, low three bytes (with CP)
    re.compile(r"TP[6-9]"),              # CAN protocols: 11/29-bit, 500/250 kbaud
]
# ADR-0051: responses off and on. R0 lets a bus message (a button press) go out without the adapter waiting
# for an answer; R1 (the default) is set again before any request that expects one. RAM only.
READ_ONLY_AT |= {"R0", "R1"}

# ISO 14229 (UDS) services that only read, and for 0x19 and 0x3E the sub-functions allowed.
# Names: ISO 14229-1, as named in python-udsoncan (MIT) v1.26.1.
UDS_READ_SERVICES = {
    0x10: "DiagnosticSessionControl: default and extended only (ADR-0010)",
    0x22: "ReadDataByIdentifier",
    0x19: "ReadDTCInformation",
    0x3E: "TesterPresent",
}
UDS_READ_SUBFUNCTIONS = {
    0x10: {0x01: "defaultSession", 0x03: "extendedDiagnosticSession"},
    0x19: {0x01: "reportNumberOfDTCByStatusMask", 0x02: "reportDTCByStatusMask",
           0x04: "reportDTCSnapshotRecordByDTCNumber", 0x06: "reportDTCExtendedDataRecordByDTCNumber",
           0x0A: "reportSupportedDTCs"},
    0x3E: {0x00: "zeroSubFunction", 0x80: "zeroSubFunction, no response"},
}
UDS_KNOWN_WRITES = {
    0x11: "resets the ECU",
    0x14: "clears DTCs (RO-1)",
    0x27: "security access (RO-3)",
    0x28: "disables communication",
    0x2E: "writes a data identifier: coding or adaptation (RO-4)",
    0x2F: "controls an input or output: active test (RO-2)",
    0x31: "runs a routine (RO-2)",
    0x23: "reads memory by address: firmware read (RO-7)",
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
# ADR-0010: the one session VAG Blocks starts before reading (10 89). Other sessions stay refused.
KWP_READ_SESSIONS = {0x89: "standard diagnostic session, as VAG Blocks starts it"}
# ADR-0016: the one routine request that only asks a module what it supports.
KWP_READ_REQUESTS = {b"\x31\xb8\x00\x00": "supported functions query"}
KWP_KNOWN_WRITES = {
    0x10: "starts a diagnostic session other than 10 89",
    0x14: "clears DTCs (RO-1)",
    0x27: "security access (RO-3)",
    0x2E: "writes data by identifier (RO-4)",
    0x3B: "writes data by local identifier: coding or adaptation (RO-4)",
    0x31: "starts a routine (RO-2)",
    0x30: "input/output control (RO-2)",
    0x34: "requests a download (RO-8)",
    0x36: "transfers data (RO-8)",
}


@dataclass(frozen=True)
class WriteCapability:
    """One state-changing operation: what it does, what it can't undo, and the exact requests it may
    send per protocol ("obd", "uds", "kwp"). Each entry is added by an ADR."""
    name: str
    restricted_operation: str
    effect: str
    lasting: str
    requests: dict[str, frozenset[bytes]]
    patterns: dict[str, tuple[re.Pattern, ...]] = field(default_factory=dict)  # over the request as hex
    any_request: bool = False   # ADR-0031: every request on every protocol, the owner's own `send`
    runner_only: bool = False   # ADR-0043: only its own commands take it (`flash`, `fw read`), never a profile row


WRITE_CAPABILITIES = {
    # ADR-0012. OBD: SAE J1979 service 04. UDS: ClearDiagnosticInformation, all groups (ISO 14229-1).
    # KWP2000: clearDiagnosticInformation, all groups FF00 (ISO 14230-3); not yet tried on a car.
    "clear-codes": WriteCapability(
        "clear-codes", "RO-1", "Clears stored trouble codes",
        "Freeze frames are erased and readiness monitors reset: an emissions inspection can fail until "
        "the drive cycles complete. Permanent codes stay until the fault is gone.",
        {"obd": frozenset({b"\x04"}), "uds": frozenset({b"\x14\xff\xff\xff"}),
         "kwp": frozenset({b"\x14\xff\x00"})}),
    # ADR-0014. UDS WriteDataByIdentifier to one module. Identifiers F180-F19F (ISO 14229-1: VIN, serial
    # and part numbers, software identification) are not coding and are left out (RO-6 is separate).
    "coding": WriteCapability(
        "coding", "RO-4", "Writes one data identifier (coding or adaptation value) in one module",
        "The module behaves differently until the old value is written back. The old value is saved in "
        "the run log first.",
        {}, {"uds": (re.compile(r"2E(?!F1[89])[0-9A-F]{4}(?:[0-9A-F]{2})+"),)}),
    # ADR-0015. UDS InputOutputControlByIdentifier (control parameters 00-03) and RoutineControl (start,
    # stop, results) on one module. Routine identifiers ISO 14229-1 reserves for other things are left
    # out: E200-E2FF (DeployLoopRoutineID and the safety system routines: airbag deployment) and
    # FF00-FFFF (eraseMemory, checkProgrammingDependencies, eraseMirrorMemoryDTCs: programming).
    # Names as in python-udsoncan v1.26.1 (Routine).
    "active-test": WriteCapability(
        "active-test", "RO-2", "Drives an output or runs a routine in one module",
        "An output moves while it is controlled (fan, valve, pump, lamp). Control goes back to the module "
        "when the test ends. A routine may change learned values; what it does depends on the module.",
        {}, {"uds": (re.compile(r"2F[0-9A-F]{4}0[0-3](?:[0-9A-F]{2})*"),
                     re.compile(r"310[123](?!E2|FF)[0-9A-F]{4}(?:[0-9A-F]{2})*"))}),
    # ADR-0031. The guard prevents accidents; it does not limit the owner. Under this approval `send`
    # sends whatever request the owner types, on any protocol, to any module, programming included.
    # Still: shown and decoded before it goes, never while the vehicle moves, logged with what came back.
    "raw": WriteCapability(
        "raw", "any", "Sends any request the owner types (send)",
        "Whatever the request does. Writes, routines, security access, resets and programming are all "
        "possible; a failed programming request can leave a module that will not start.",
        {}, any_request=True),
    # ADR-0043. The programming runner (`flash`, from a hashed and confirmed plan) and firmware reads
    # (`fw read`). UDS (ISO 14229-1, names as in python-udsoncan v1.26.1): programming session 10 02;
    # SecurityAccess 27 (seed and key, any level); RoutineControl 31 01 (start) and 31 03 (results) for
    # eraseMemory FF00, checkProgrammingDependencies FF01 and the plan's pre-check routine, any identifier
    # outside E200-E2FF (airbag deployment); RequestDownload 34, RequestUpload 35, TransferData 36,
    # RequestTransferExit 37, ReadMemoryByAddress 23; ECUReset 11 01 (hard reset).
    "programming": WriteCapability(
        "programming", "RO-7, RO-8", "Reads or rewrites a module's memory (firmware or calibration)",
        "Flashing: the module's memory is erased and rewritten; it runs the new software after the reset. "
        "A run that stops part way leaves the memory part written until a run completes.",
        {"uds": frozenset({b"\x10\x02", b"\x37", b"\x11\x01"})},
        {"uds": (re.compile(r"27[0-9A-F]{2}(?:[0-9A-F]{2})*"),
                 re.compile(r"310[13](?!E2)[0-9A-F]{4}(?:[0-9A-F]{2})*"),
                 re.compile(r"3[45][0-9A-F]{4}(?:[0-9A-F]{2})+"),
                 re.compile(r"36[0-9A-F]{2}(?:[0-9A-F]{2})*"),
                 re.compile(r"37(?:[0-9A-F]{2})+"),
                 re.compile(r"23[0-9A-F]{2}(?:[0-9A-F]{2})+"))},
        runner_only=True),
}


# ADR-0051: a bus message is checked as its 11-bit id (two bytes) followed by its data, under protocol "bus".
WRITE_CAPABILITIES["cruise-buttons"] = WriteCapability(
    "cruise-buttons", "RO-2", "Presses a cruise control button by sending the steering column's button message",
    "The engine computer acts on it as on the switch: cruise on or off, set, faster or slower; parked, the "
    "truck's high idle (set, raise, lower, cancel). Cancel, the brake or the key off ends it.",
    {}, {"bus": (re.compile(r"023A(?:00|01|04|08|40)[0-9A-F]0[0-9A-F]{2}"),)})


@dataclass(frozen=True)
class Grant:
    """The owner's approval of one capability on one vehicle until `expires` (ADR-0011). Made by
    approvals.Approvals after a person answers at a terminal."""
    capability: str
    vehicle: str
    expires: float
    source: str = "terminal"   # or "relayed: <the owner's words>" (ADR-0013)


def _granted(grant: Grant | None, protocol: str, payload: bytes) -> bool:
    if grant is None or time.time() >= grant.expires:
        return False
    cap = WRITE_CAPABILITIES.get(grant.capability)
    if cap is None:
        return False
    if cap.any_request:
        return bool(payload)
    text = payload.hex().upper()
    return payload in cap.requests.get(protocol, ()) or any(p.fullmatch(text) for p in cap.patterns.get(protocol, ()))


def check_obd_request(service: int, data: bytes = b"", grant: Grant | None = None) -> None:
    if service in READ_ONLY_SERVICES or _granted(grant, "obd", bytes([service]) + data):
        return
    reason = KNOWN_WRITES.get(service, "not on the read-only list")
    raise WriteBlocked(
        f"Refused OBD service 0x{service:02X}: {reason}. Needs the owner's approval of a registered capability (ADR-0011)."
    )


def check_uds_request(payload: bytes, grant: Grant | None = None) -> None:
    if not payload:
        raise WriteBlocked("Refused an empty UDS request.")
    if _granted(grant, "uds", payload):
        return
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
    raise WriteBlocked(f"Refused UDS service 0x{sid:02X}: {reason}. Not a read, and no approved capability covers it.")


def check_kwp_request(payload: bytes, grant: Grant | None = None) -> None:
    if payload and payload[0] in KWP_READ_SERVICES:
        return
    if len(payload) == 2 and payload[0] == 0x10 and payload[1] in KWP_READ_SESSIONS:
        return
    if payload in KWP_READ_REQUESTS:
        return
    if payload and _granted(grant, "kwp", payload):
        return
    sid = payload[0] if payload else None
    reason = KWP_KNOWN_WRITES.get(sid, "not on the read-only list") if sid is not None else "empty"
    name = f"0x{sid:02X}" if sid is not None else "(empty)"
    raise WriteBlocked(f"Refused KWP2000 service {name}: {reason}. Not a read, and no approved capability covers it.")


def check_bus_frame(can_id: int, data: bytes, grant: Grant | None = None) -> None:
    """ADR-0051: a normal bus message (not a diagnostic request) goes out only under a grant whose
    capability lists it. Nothing is on a read list."""
    if 0 <= can_id <= 0x7FF and _granted(grant, "bus", can_id.to_bytes(2, "big") + data):
        return
    raise WriteBlocked(f"Refused bus message {can_id:03X} {data.hex(' ').upper()}: no approved capability "
                       "covers it (ADR-0051).")


def check_at_command(cmd: str, grant: Grant | None = None) -> None:
    body = cmd.replace(" ", "").upper()
    if body.startswith("AT"):
        body = body[2:]
    if body in READ_ONLY_AT or any(p.fullmatch(body) for p in READ_ONLY_AT_PATTERNS):
        return
    # ADR-0032: the owner's own adapter commands (send --at), under the `raw` approval.
    if body and grant is not None and grant.capability == "raw" and time.time() < grant.expires:
        return
    raise WriteBlocked(f"Refused adapter command AT{body}: not on the read-only list (ADR-0002).")


# ADR-0031: names for requests `send` shows before sending. Information only; nothing here allows or refuses.
OBD_NAMES = {**READ_ONLY_SERVICES, **KNOWN_WRITES}
UDS_NAMES = {**{k: v.split(":")[0] for k, v in UDS_READ_SERVICES.items()}, **UDS_KNOWN_WRITES,
             0x37: "ends a transfer: programming (RO-8)", 0x23: "ReadMemoryByAddress",
             0x24: "ReadScalingDataByIdentifier", 0x2C: "defines a dynamic identifier", 0x87: "link control"}
KWP_NAMES = {**KWP_READ_SERVICES, **KWP_KNOWN_WRITES, 0x37: "requestTransferExit (RO-8)", 0x11: "resets the ECU",
             0x27: "securityAccess (RO-3)", 0x31: "startRoutineByLocalIdentifier (RO-2)",
             0x32: "stopRoutineByLocalIdentifier", 0x33: "requestRoutineResultsByLocalIdentifier",
             0x3B: "writeDataByLocalIdentifier: coding or adaptation (RO-4)"}
PROGRAMMING = {"uds": {0x34, 0x36, 0x37, 0x3D}, "kwp": {0x34, 0x36, 0x37, 0x3D}}


def describe(protocol: str, payload: bytes) -> str:
    """What a request is, for the screen: the service's name, whether it is a read, and a warning for
    programming requests and memory erase."""
    if not payload:
        return "empty"
    if protocol == "at":
        text = payload.decode("ascii", "replace")
        try:
            check_at_command(text)
            return "read: adapter session setting or query"
        except WriteBlocked:
            return "CHANGE: adapter setting; it may be kept in the adapter's memory (RO-11)"
    names = {"obd": OBD_NAMES, "uds": UDS_NAMES, "kwp": KWP_NAMES}[protocol]
    name = names.get(payload[0], "service not known to this tool")
    try:
        {"obd": lambda: check_obd_request(payload[0], payload[1:]), "uds": lambda: check_uds_request(payload),
         "kwp": lambda: check_kwp_request(payload)}[protocol]()
        kind = "read"
    except Exception:
        kind = "CHANGE"
    text = f"{kind}: {name}"
    if protocol == "kwp":   # ADR-0044: what the VW/Audi request is, from the data file
        from obd2tool import vagkwp
        vag = vagkwp.table().name(payload)
        if vag:
            text += f": {vag}"
    erase = protocol == "uds" and payload[:4] == b"\x31\x01\xff\x00"
    if payload[0] in PROGRAMMING.get(protocol, ()) or erase:
        text += ". PROGRAMMING: if it fails part way, the module may not start"
    return text
