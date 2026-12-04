"""State-changing operations (ADR-0011): each checks that the vehicle is parked, saves what it is about to
change, sends only its capability's requests under a grant, reads back, and writes a run log under
`$OBD2TOOL_DATA_DIR/runs/`. First operation: clearing trouble codes (ADR-0012).
"""

import time
from datetime import datetime

from obd2tool import kwp, obd, uds
from obd2tool.errors import WriteBlocked
from obd2tool.link import ObdLink, Target
from obd2tool.logfile import JsonlLog, data_dir
from obd2tool.safety import Grant
from obd2tool.tp20 import Tp20


def run_log(capability: str) -> JsonlLog:
    return JsonlLog(data_dir() / "runs" / f"{datetime.now().strftime('%Y-%m-%dT%H%M%S')}-{capability}.jsonl")


def check_parked(link: ObdLink, allow_idle: bool = False, assume_parked: bool = False) -> str:
    """Refuse unless the vehicle reports 0 km/h (PID 0D) and, unless `allow_idle`, 0 rpm (PID 0C).
    If no ECU reports them (a bench ECU, a module-only bus), the owner has to say so with
    `assume_parked`. Returns what was found, for the screen and the log."""
    speed = [d[0] for d in obd._positive(link.query(0x01, b"\x0d"), 0x01, b"\x0d").values() if d]
    rpm = [int.from_bytes(d[:2], "big") / 4 for d in obd._positive(link.query(0x01, b"\x0c"), 0x01, b"\x0c").values()
           if len(d) >= 2]
    if any(speed):
        raise WriteBlocked(f"The vehicle is moving ({max(speed)} km/h); nothing was sent.")
    if any(rpm) and not allow_idle:
        raise WriteBlocked(f"The engine is running ({max(rpm):.0f} rpm). Switch it off, or pass --idle.")
    if not speed and not assume_parked:
        raise WriteBlocked("No ECU reported vehicle speed. If this is a bench ECU or the vehicle is parked, "
                           "pass --parked.")
    if not speed:
        return "speed not reported; parked on the owner's word"
    return "0 km/h, " + ("engine off" if not any(rpm) else f"idling at {max(rpm):.0f} rpm")


def check_regen_vehicle(link: ObdLink, mode: str, assume_parked: bool = False) -> str:
    """The vehicle check for `regen` (ADR-0036), and the one exception to "nothing changes while the vehicle
    moves": a profile row with `mode = "driving"` may start its regeneration at speed. Every other change,
    a parked regeneration included, goes through `check_parked` (here with the engine allowed to idle,
    which a parked regeneration needs). Returns what was found, for the screen and the log."""
    if mode != "driving":
        return check_parked(link, allow_idle=True, assume_parked=assume_parked)
    speed = [d[0] for d in obd._positive(link.query(0x01, b"\x0d"), 0x01, b"\x0d").values() if d]
    rpm = [int.from_bytes(d[:2], "big") / 4 for d in obd._positive(link.query(0x01, b"\x0c"), 0x01, b"\x0c").values()
           if len(d) >= 2]
    shown = (f"{max(speed)} km/h" if speed else "speed not reported") + (f", {max(rpm):.0f} rpm" if rpm else "")
    return shown + ("; a driving regeneration may start while moving (ADR-0036)" if any(speed) else "")


# --- clear codes: what is there now (shown and saved first), then the clear, then what is left ---

def obd_codes(link: ObdLink) -> dict:
    name = lambda ecu: f"{ecu:03X}" if ecu <= 0x7FF else f"{ecu:08X}"
    out = {}
    for label, service in (("stored", 0x03), ("pending", 0x07), ("permanent", 0x0A)):
        out[label] = {name(ecu): codes for ecu, codes in sorted(obd.read_dtcs(link, service).items())}
    return out


def obd_freeze_frame(link: ObdLink, catalog) -> dict:
    """Freeze frame 0 per ECU, as text, for the run log: a clear erases it."""
    return {f"{ecu:03X}" if ecu <= 0x7FF else f"{ecu:08X}":
            {"dtc": trigger, "values": {r.definition.name: r.text() for r in readings}}
            for ecu, (trigger, readings) in sorted(obd.freeze_frame(link, catalog).items())}


def clear_obd(link: ObdLink, grant: Grant) -> list[int]:
    """Service 04 to every emissions ECU. Returns the ids that confirmed."""
    return sorted(obd._positive(link.query(0x04, grant=grant), 0x04))


def uds_codes(link: ObdLink, target: Target) -> list[dict]:
    return [{"code": c.code, "status": c.status} for c in uds.read_dtcs(link, target)]


def clear_uds(link: ObdLink, target: Target, grant: Grant) -> bool:
    return uds.clear_dtcs(link, target, grant)


def write_did(link: ObdLink, target: Target, did: int, value: bytes, old: bytes, grant: Grant) -> bytes | None:
    """Write one identifier and read it back (ADR-0014). `old` is the value read just before, already
    shown and logged by the caller. Returns the value read back."""
    if len(value) != len(old):
        raise WriteBlocked(f"The new value is {len(value)} bytes; the module holds {len(old)}. Nothing was sent.")
    try:
        uds.write_did(link, target, did, value, grant)
    except uds.NegativeResponse as e:
        if e.code in (0x33, 0x34):
            raise WriteBlocked(f"The module wants security access for {did:04X} ({e}). That is decided per "
                               "module (ADR-0011); nothing was changed.") from e
        raise
    return uds.read_did(link, target, did)


MAX_HOLD_S = 30.0
PRESENT_EVERY_S = 2.0


def drive_output(link: ObdLink, target: Target, did: int, state: bytes, seconds: float, grant: Grant,
                 sleep=time.sleep) -> tuple[bytes | None, bytes | None]:
    """Hold one output at `state` for `seconds` (at most 30), then give control back to the module
    (ADR-0015). Control is returned whatever happens in between: an error, Ctrl-C, a refused request.
    TesterPresent keeps the session alive while holding. Returns (status while driven, status after)."""
    seconds = max(0.0, min(seconds, MAX_HOLD_S))
    try:
        during = uds.io_control(link, target, did, 0x03, state, grant)
        left = seconds
        while left > 0:
            step = min(PRESENT_EVERY_S, left)
            sleep(step)
            left -= step
            if left > 0:
                uds.tester_present(link, target)
    finally:
        after = uds.io_control(link, target, did, 0x00, b"", grant)
    return during, after


def kwp_codes(ch: Tp20) -> list[dict]:
    return [{"code": c.code, "status": c.status} for c in kwp.with_session(ch, kwp.read_dtcs)]


def clear_kwp(ch: Tp20, grant: Grant) -> None:
    kwp.clear_dtcs(ch, grant)
