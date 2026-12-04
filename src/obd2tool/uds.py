"""ISO 14229 (UDS) reads on one module: data identifiers and trouble codes (ADR-0008).

Vehicle-neutral: a module is a `Target` (request and answer CAN ids). Which modules a car has is found by
discovery.py; what a make's own identifiers mean lives in its manufacturer module, not here.
"""

import tomllib
from dataclasses import dataclass
from importlib import resources

from obd2tool.errors import LinkError
from obd2tool.link import ObdLink, Target

NEGATIVE = 0x7F

# Negative response codes, ISO 14229-1, as named in python-udsoncan v1.26.1 (ResponseCode.py).
NRC_NAMES = {
    0x10: "generalReject", 0x11: "serviceNotSupported", 0x12: "subFunctionNotSupported",
    0x13: "incorrectMessageLengthOrInvalidFormat", 0x14: "responseTooLong", 0x21: "busyRepeatRequest",
    0x22: "conditionsNotCorrect", 0x24: "requestSequenceError", 0x25: "noResponseFromSubnetComponent",
    0x26: "failurePreventsExecutionOfRequestedAction", 0x31: "requestOutOfRange",
    0x33: "securityAccessDenied", 0x34: "authenticationRequired", 0x35: "invalidKey",
    0x36: "exceedNumberOfAttempts", 0x37: "requiredTimeDelayNotExpired",
    0x70: "uploadDownloadNotAccepted", 0x71: "transferDataSuspended", 0x72: "generalProgrammingFailure",
    0x73: "wrongBlockSequenceCounter", 0x78: "requestCorrectlyReceived-ResponsePending",
    0x7E: "subFunctionNotSupportedInActiveSession", 0x7F: "serviceNotSupportedInActiveSession",
    0x81: "rpmTooHigh", 0x82: "rpmTooLow", 0x83: "engineIsRunning", 0x84: "engineIsNotRunning",
    0x88: "vehicleSpeedTooHigh", 0x92: "voltageTooHigh", 0x93: "voltageTooLow",
}

# DTC status bits, ISO 14229-1 (python-udsoncan Dtc.Status).
STATUS_BITS = ["test_failed", "test_failed_this_cycle", "pending", "confirmed",
               "not_completed_since_clear", "failed_since_clear", "not_completed_this_cycle",
               "warning_indicator"]


class NegativeResponse(Exception):
    def __init__(self, service: int, code: int):
        self.service, self.code = service, code
        super().__init__(f"0x{code:02X} {NRC_NAMES.get(code, 'unknown')}")


@dataclass(frozen=True)
class DidDef:
    did: int
    name: str
    description: str
    default: bool = False
    vin: bool = False


def load_dids() -> list[DidDef]:
    text = resources.files("obd2tool.data").joinpath("iso14229_identification.toml").read_text()
    return [DidDef(**d) for d in tomllib.loads(text)["did"]]


def _answer(resp: bytes | None, service: int, prefix: bytes = b"") -> bytes | None:
    """The data after the positive response header; None if no answer; raise on a negative answer."""
    if resp is None:
        return None
    if len(resp) >= 3 and resp[0] == NEGATIVE and resp[1] == service:
        raise NegativeResponse(service, resp[2])
    head = bytes([service + 0x40]) + prefix
    if not resp.startswith(head):
        raise LinkError(f"Unexpected answer to 0x{service:02X}: {resp.hex(' ')}")
    return resp[len(head):]


def tester_present(link: ObdLink, target: Target) -> bool:
    try:
        return _answer(link.uds(target, b"\x3e\x00"), 0x3E) is not None
    except NegativeResponse:
        return True  # it answered


def extended_session(link: ObdLink, target: Target) -> None:
    """DiagnosticSessionControl 10 03 (ADR-0010): some modules only answer reads in it. It lapses by
    itself when the tester goes quiet."""
    _answer(link.uds(target, b"\x10\x03"), 0x10, b"\x03")


def clear_dtcs(link: ObdLink, target: Target, grant) -> bool:
    """ClearDiagnosticInformation 14 FF FF FF, all groups (ADR-0012). True if the module confirmed."""
    return _answer(link.uds(target, b"\x14\xff\xff\xff", timeout_ms=2000, grant=grant), 0x14) is not None


def write_did(link: ObdLink, target: Target, did: int, value: bytes, grant) -> bool:
    """WriteDataByIdentifier 2E (ADR-0014). True if the module confirmed; raises NegativeResponse."""
    request = bytes([0x2E, did >> 8, did & 0xFF]) + value
    return _answer(link.uds(target, request, timeout_ms=2000, grant=grant), 0x2E, did.to_bytes(2, "big")) is not None


def io_control(link: ObdLink, target: Target, did: int, parameter: int, state: bytes, grant) -> bytes | None:
    """InputOutputControlByIdentifier 2F (ADR-0015). parameter: 00 return control to the module,
    01 reset to default, 02 freeze, 03 short-term adjustment to `state`. Returns the status bytes."""
    request = bytes([0x2F, did >> 8, did & 0xFF, parameter]) + state
    return _answer(link.uds(target, request, timeout_ms=1000, grant=grant), 0x2F,
                   bytes([did >> 8, did & 0xFF, parameter]))


def routine(link: ObdLink, target: Target, action: int, rid: int, data: bytes, grant) -> bytes | None:
    """RoutineControl 31 (ADR-0015). action: 01 start, 02 stop, 03 request results. Returns what the
    module sends back after the routine identifier."""
    request = bytes([0x31, action, rid >> 8, rid & 0xFF]) + data
    return _answer(link.uds(target, request, timeout_ms=2000, grant=grant), 0x31,
                   bytes([action, rid >> 8, rid & 0xFF]))


def read_did(link: ObdLink, target: Target, did: int) -> bytes | None:
    """The value of one data identifier; None if the module didn't answer. Raises NegativeResponse
    (requestOutOfRange: the module doesn't have it)."""
    return _answer(link.uds(target, bytes([0x22, did >> 8, did & 0xFF])), 0x22, did.to_bytes(2, "big"))


def text(value: bytes) -> str:
    """ASCII if the value is printable text (padding dropped), else hex."""
    stripped = value.rstrip(b"\x00\xff ").lstrip(b"\x00")
    if stripped and all(0x20 <= b < 0x7F for b in stripped):
        return stripped.decode("ascii").strip()
    return value.hex(" ").upper()


def identify(link: ObdLink, target: Target, dids: list[DidDef]) -> dict[str, str]:
    """Each identifier's value as text; identifiers the module refuses are left out."""
    out = {}
    for d in dids:
        try:
            value = read_did(link, target, d.did)
        except NegativeResponse:
            continue
        if value is not None:
            out[d.name] = text(value)
    return out


@dataclass(frozen=True)
class Dtc:
    code: str       # SAE J2012 form plus failure type: P0133-00
    status: int

    def failed(self) -> bool:
        """Any failure bit: failed now or this cycle, pending, confirmed, failed since the last clear, or
        the warning lamp. Codes with only "not completed" bits are tests the module can run, not faults."""
        return bool(self.status & 0xAF)

    def flags(self) -> list[str]:
        return [name for bit, name in enumerate(STATUS_BITS) if self.status & (1 << bit)]


def decode_dtc(three: bytes) -> str:
    letter = "PCBU"[three[0] >> 6]
    return f"{letter}{(three[0] >> 4) & 0x3}{three[0] & 0xF:X}{three[1]:02X}-{three[2]:02X}"


def read_dtcs(link: ObdLink, target: Target, mask: int = 0xFF) -> list[Dtc]:
    """ReadDTCInformation reportDTCByStatusMask (19 02): every code whose status matches `mask`."""
    data = _answer(link.uds(target, bytes([0x19, 0x02, mask]), timeout_ms=1000), 0x19, b"\x02")
    if data is None:
        return []
    records = data[1:]  # after the status availability mask
    return [Dtc(decode_dtc(records[i : i + 3]), records[i + 3]) for i in range(0, len(records) - 3, 4)]
