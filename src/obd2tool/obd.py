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
    value: float | str | dict | None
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


# Service 01 counters a clear restarts: distance and time with the MIL on, warm-ups, distance and time since
# the last clear (SAE J1979). Read before a clear, they say how long the codes had been there.
SINCE_CLEAR_PIDS = (0x21, 0x30, 0x31, 0x4D, 0x4E)


def since_clear(link: ObdLink, catalog: Catalog) -> dict[int, dict[str, str]]:
    """The SINCE_CLEAR_PIDS each ECU answers, as text by name. An ECU that answers none is left out."""
    result: dict[int, dict[str, str]] = {}
    for pid in SINCE_CLEAR_PIDS:
        for ecu, readings in read_pid(link, catalog, pid).items():
            for r in readings:
                result.setdefault(ecu, {})[r.definition.name] = r.text()
    return dict(sorted(result.items()))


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


@dataclass(frozen=True)
class Readiness:
    """PID 01 (since codes were cleared) or 41 (this drive cycle) of one ECU. `monitors` holds the
    supported ones as (name, description, complete); `ignition` and `monitors` are None when the answer
    is too short to decode. `mil_on` and `dtc_count` only mean something for PID 01."""

    mil_on: bool
    dtc_count: int
    ignition: str | None
    monitors: list[tuple[str, str, bool]] | None


def readiness(link: ObdLink, catalog: Catalog, pid: int = 0x01) -> dict[int, Readiness]:
    """Readiness monitors per ECU, decoded with the bit fields of the data file (ADR-0017)."""
    definition = catalog.by_pid[pid][0]
    result = {}
    for ecu, data in _positive(link.query(0x01, bytes([pid])), 0x01, bytes([pid])).items():
        if not data:
            continue
        fields = definition.decode_fields(data)
        ignition = monitors = None
        if fields is not None:
            ignition = next((str(f.label(v)) for f, v in fields if f.name == "ignition"), None)
            monitors = [(f.name, f.description, v == 0) for f, v in fields if f.enum == "monitor"]
        result[ecu] = Readiness(bool(data[0] & 0x80), data[0] & 0x7F, ignition, monitors)
    return result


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


# Service 09 identification (SAE J1979 / ISO 15031-5, CAN format): after "49 <infotype>" comes a count
# byte, then fixed-size items: calibration IDs 16 ASCII bytes (NUL padded), CVNs 4 bytes, ECU name 20
# ASCII bytes ("ECM" NUL-padded to 4, "-", then the long name).
def _service09_items(link: ObdLink, infotype: int, size: int) -> dict[int, list[bytes]]:
    result = {}
    for ecu, data in _positive(link.query(0x09, bytes([infotype])), 0x09, bytes([infotype])).items():
        count, body = (data[0], data[1:]) if data else (0, b"")
        items = [body[i : i + size] for i in range(0, len(body) - size + 1, size)]
        result[ecu] = items[:count]
    return result


def _ascii(raw: bytes) -> str:
    return "".join(chr(b) for b in raw if 0x20 <= b < 0x7F).strip()


def read_calibration_ids(link: ObdLink) -> dict[int, list[str]]:
    """Service 09 infotype 04: the calibration (software) IDs of each emissions-related ECU."""
    return {ecu: [_ascii(i) for i in items] for ecu, items in _service09_items(link, 0x04, 16).items()}


def read_cvns(link: ObdLink) -> dict[int, list[str]]:
    """Service 09 infotype 06: calibration verification numbers (checksums), one per calibration ID."""
    return {ecu: [i.hex().upper() for i in items] for ecu, items in _service09_items(link, 0x06, 4).items()}


def read_ecu_names(link: ObdLink) -> dict[int, str]:
    """Service 09 infotype 0A: the ECU's acronym and name, e.g. "ECM-EngineControl"."""
    return {ecu: _ascii(items[0]) for ecu, items in _service09_items(link, 0x0A, 20).items() if items}


@dataclass
class EcuIdentity:
    """What a generic OBD-II scan can learn about one ECU without changing anything (ADR-0007 phase 1)."""

    can_id: int
    name: str | None = None
    vin: str | None = None
    calibration_ids: list[str] | None = None
    cvns: list[str] | None = None
    service01: bool = False
    service09: set[int] | None = None


def identify_ecus(link: ObdLink) -> dict[int, EcuIdentity]:
    """Every ECU that answers service 01 or 09, with the service 09 identification it supports. Only
    infotypes some ECU says it supports are asked for."""
    s01 = supported(link, 0x01)
    s09 = supported(link, 0x09)
    ecus = {can_id: EcuIdentity(can_id) for can_id in sorted(set(s01) | set(s09))}
    for can_id in s01:
        ecus[can_id].service01 = True
    for can_id, infotypes in s09.items():
        ecus[can_id].service09 = {i for i in infotypes if not is_bitmap_pid(i)}
    asked = set().union(*s09.values()) if s09 else set()
    readers = ((0x02, "vin", read_vin), (0x04, "calibration_ids", read_calibration_ids),
               (0x06, "cvns", read_cvns), (0x0A, "name", read_ecu_names))
    for infotype, field, reader in readers:
        if infotype not in asked:
            continue
        for can_id, value in reader(link).items():
            ecus.setdefault(can_id, EcuIdentity(can_id))
            setattr(ecus[can_id], field, value)
    return ecus


def vin_disagreements(ecus: dict[int, EcuIdentity]) -> set[int]:
    """ECUs whose reported VIN differs from the one most ECUs report: a sign of a donor or replacement
    module (provenance, ADR-0007). With no majority (a tie), every ECU that reports a VIN is listed."""
    vins = [e.vin for e in ecus.values() if e.vin]
    if len(set(vins)) <= 1:
        return set()
    counts = {v: vins.count(v) for v in set(vins)}
    top = max(counts.values())
    majority = [v for v, n in counts.items() if n == top]
    keep = majority[0] if len(majority) == 1 else None
    return {c for c, e in ecus.items() if e.vin and e.vin != keep}
