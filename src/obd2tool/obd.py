"""SAE J1979 services on top of any ObdLink: supported PIDs, live values, DTCs, freeze frame, VIN.

Every function returns results per responding ECU (keyed by its CAN id): a car can have several
emissions-related ECUs answering the same broadcast request.
"""

from dataclasses import dataclass

from obd2tool.link import ObdLink
from obd2tool.pids import Catalog, PidDef

NEGATIVE = 0x7F


@dataclass(frozen=True)
class Reading:
    definition: PidDef
    value: float | str | None
    raw: bytes

    def text(self) -> str:
        return self.definition.format(self.value)


def _positive(resp: dict[int, bytes], service: int, prefix: bytes = b"") -> dict[int, bytes]:
    """Keep the positive answers to `service` that start with `prefix`; return what follows it."""
    head = bytes([service + 0x40]) + prefix
    return {ecu: p[len(head):] for ecu, p in resp.items() if p.startswith(head)}


def negative(resp: dict[int, bytes]) -> dict[int, int]:
    """ECUs that answered with a negative response: CAN id -> response code."""
    return {ecu: p[2] for ecu, p in resp.items() if len(p) >= 3 and p[0] == NEGATIVE}


def supported(link: ObdLink, service: int = 0x01, frame: int | None = None) -> dict[int, set[int]]:
    """PIDs each ECU says it supports (the 0x00, 0x20, ... bitmaps). For service 02 pass frame=0."""
    result: dict[int, set[int]] = {}
    base = 0x00
    while base <= 0xE0:
        suffix = b"" if frame is None else bytes([frame])
        answers = _positive(link.query(service, bytes([base]) + suffix), service, bytes([base]) + suffix)
        more = False
        for ecu, data in answers.items():
            if len(data) < 4:
                continue
            bits = int.from_bytes(data[:4], "big")
            pids = result.setdefault(ecu, set())
            for i in range(32):
                if bits & (1 << (31 - i)):
                    pids.add(base + i + 1)
            more = more or bool(bits & 1)
        if not more:
            break
        base += 0x20
    return result


def is_bitmap_pid(pid: int) -> bool:
    return pid % 0x20 == 0


def read_pid(link: ObdLink, catalog: Catalog, pid: int) -> dict[int, list[Reading]]:
    answers = _positive(link.query(0x01, bytes([pid])), 0x01, bytes([pid]))
    defs = catalog.by_pid.get(pid, [])
    return {ecu: [Reading(d, d.decode(data), data) for d in defs] for ecu, data in answers.items()}


def decode_dtc(two: bytes) -> str:
    letter = "PCBU"[two[0] >> 6]
    return f"{letter}{(two[0] >> 4) & 0x3}{two[0] & 0xF:X}{two[1]:02X}"


def read_dtcs(link: ObdLink, service: int) -> dict[int, list[str]]:
    """Service 03 (stored), 07 (pending) or 0A (permanent). On CAN the answer is a count byte, then two
    bytes per code."""
    result = {}
    for ecu, data in _positive(link.query(service), service).items():
        body = data[1:] if data and len(data) - 1 == 2 * data[0] else data
        codes = [body[i : i + 2] for i in range(0, len(body) - 1, 2)]
        result[ecu] = [decode_dtc(c) for c in codes if c != b"\x00\x00"]
    return result


@dataclass(frozen=True)
class MonitorStatus:
    mil_on: bool
    dtc_count: int


def monitor_status(link: ObdLink) -> dict[int, MonitorStatus]:
    answers = _positive(link.query(0x01, b"\x01"), 0x01, b"\x01")
    return {ecu: MonitorStatus(bool(d[0] & 0x80), d[0] & 0x7F) for ecu, d in answers.items() if d}


def freeze_frame(link: ObdLink, catalog: Catalog) -> dict[int, tuple[str | None, list[Reading]]]:
    """Frame 0 of service 02: the DTC that stored it and the values each ECU kept with it."""
    result: dict[int, tuple[str | None, list[Reading]]] = {}
    for ecu, pids in supported(link, 0x02, frame=0).items():
        trigger = None
        readings: list[Reading] = []
        for pid in sorted(pids):
            if is_bitmap_pid(pid):
                continue
            answers = _positive(link.query(0x02, bytes([pid, 0])), 0x02, bytes([pid, 0]))
            data = answers.get(ecu)
            if data is None:
                continue
            if pid == 0x02:
                trigger = decode_dtc(data[:2]) if len(data) >= 2 and data[:2] != b"\x00\x00" else None
                continue
            readings += [Reading(d, d.decode(data), data) for d in catalog.by_pid.get(pid, [])]
        result[ecu] = (trigger, readings)
    return result


def read_vin(link: ObdLink) -> dict[int, str]:
    """Service 09 PID 02. On CAN: 49 02 01 then 17 ASCII characters."""
    result = {}
    for ecu, data in _positive(link.query(0x09, b"\x02"), 0x09, b"\x02").items():
        body = data[1:] if data and data[0] == 0x01 else data
        result[ecu] = "".join(chr(b) for b in body if 0x20 < b < 0x7F)
    return result
