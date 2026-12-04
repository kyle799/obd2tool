"""SAE J1979 service 06: on-board monitoring test results (ADR-0035).

The names and the unit and scaling table are data (`data/sae_j1979_service06.toml`); this module loads and
checks them, splits a CAN answer into its 9-byte records (MID TID UASID VALUE MIN MAX), scales them and
says whether each test passed. Reads only: service 06 is on the read allowlist (safety.py).
"""

import math
import tomllib
from dataclasses import dataclass
from importlib import resources

from obd2tool import obd
from obd2tool.link import ObdLink

SERVICE = 0x06
RECORD = 9            # MID, TID, UASID, value (2), min (2), max (2)
KINDS = ("linear", "boolean", "raw")
MIN_SOURCES = 2       # a scaling is decoded only when two sources agree on it


@dataclass(frozen=True)
class Named:
    """A MID or a standardized TID."""

    id: int
    name: str
    description: str
    sources: tuple[str, ...]


@dataclass(frozen=True)
class Uasid:
    id: int
    kind: str
    description: str
    sources: tuple[str, ...]
    scale: float = 1.0
    offset: float = 0.0
    unit: str = ""
    signed: bool = False
    decimals: int | None = None
    note: str = ""

    def integer(self, two: bytes) -> int:
        return int.from_bytes(two, "big", signed=self.signed)

    def decode(self, two: bytes) -> float | bool | int | str:
        """A number in the unit (linear), True/False (boolean, 0 or 1; another number stays a number), or
        the raw hex (raw)."""
        n = self.integer(two)
        if self.kind == "linear":
            return n * self.scale + self.offset
        if self.kind == "boolean":
            return {0: False, 1: True}.get(n, n)
        return two.hex().upper()

    def digits(self) -> int:
        if self.decimals is not None:
            return self.decimals
        return 0 if self.scale >= 1 else min(5, math.ceil(-math.log10(self.scale) - 1e-9))

    def format(self, value) -> str:
        if self.kind == "raw":
            return f"0x{value} (raw)"
        if isinstance(value, bool):
            return "true" if value else "false"
        if self.kind == "boolean":
            return str(value)
        return f"{value:.{self.digits()}f} {self.unit}".strip()


@dataclass(frozen=True)
class Tables:
    mids: dict[int, Named]
    tids: dict[int, Named]
    uasids: dict[int, Uasid]
    sources: dict[str, dict]


def _named(rows: list, what: str, sources: dict, bitmaps_allowed: bool) -> dict[int, Named]:
    out: dict[int, Named] = {}
    names = set()
    for row in rows:
        row = dict(row)
        try:
            n = Named(row.pop("id"), row.pop("name"), row.pop("description"), tuple(row.pop("sources")))
        except KeyError as e:
            raise ValueError(f"{what} row without {e.args[0]}: {row}") from None
        if row:
            raise ValueError(f"Unknown keys in {what} {n.id:02X}: {', '.join(row)}")
        if not 0 < n.id <= 0xFF or (not bitmaps_allowed and n.id % 0x20 == 0):
            raise ValueError(f"Bad {what} id {n.id:#x}")
        if n.id in out or n.name in names:
            raise ValueError(f"Duplicate {what} {n.id:02X} {n.name}")
        _check_sources(f"{what} {n.id:02X}", n.sources, sources, MIN_SOURCES)
        out[n.id] = n
        names.add(n.name)
    return out


def _check_sources(where: str, given: tuple, known: dict, need: int) -> None:
    unknown = [s for s in given if s not in known]
    if unknown:
        raise ValueError(f"{where}: unknown source {', '.join(unknown)}")
    if len(set(given)) < need:
        raise ValueError(f"{where}: needs at least {need} sources")


def _uasids(rows: list, sources: dict) -> dict[int, Uasid]:
    out: dict[int, Uasid] = {}
    for row in rows:
        row = dict(row)
        row["sources"] = tuple(row.get("sources", ()))
        try:
            u = Uasid(**row)
        except TypeError as e:
            raise ValueError(f"Bad uasid row {row}: {e}") from None
        where = f"uasid {u.id:02X}" if isinstance(u.id, int) else f"uasid {u.id!r}"
        if not isinstance(u.id, int) or not 0 <= u.id <= 0xFF or u.id in out:
            raise ValueError(f"Bad or duplicate {where}")
        if u.kind not in KINDS:
            raise ValueError(f"{where}: kind is one of {', '.join(KINDS)}")
        if u.kind == "linear" and not (isinstance(u.scale, (int, float)) and u.scale > 0):
            raise ValueError(f"{where}: a linear scaling needs a scale above 0")
        if u.kind != "linear" and ({"scale", "offset", "unit", "decimals"} & set(row)):
            raise ValueError(f"{where}: scale, offset, unit and decimals are for linear rows only")
        if u.kind == "raw" and not u.note:
            raise ValueError(f"{where}: a raw row says why in `note`")
        _check_sources(where, u.sources, sources, MIN_SOURCES if u.kind != "raw" else 1)
        out[u.id] = u
    return out


def load_tables(text: str | None = None) -> Tables:
    """Load and check the service 06 data file. Refuses rows without enough sources, unknown kinds or
    keys, duplicates, bitmap MIDs, and scalings on rows that are not linear."""
    if text is None:
        text = resources.files("obd2tool.data").joinpath("sae_j1979_service06.toml").read_text("utf-8")
    doc = tomllib.loads(text)
    sources = doc.get("source", {})
    return Tables(_named(doc.get("mid", []), "mid", sources, False),
                  _named(doc.get("tid", []), "tid", sources, True),
                  _uasids(doc.get("uasid", []), sources), sources)


@dataclass(frozen=True)
class TestResult:
    __test__ = False    # not a pytest class

    mid: int
    tid: int
    uasid: int
    raw: bytes          # the 6 bytes: value, min, max
    value: object
    min: object
    max: object
    passed: bool | None    # None: the UASID is not in the table, so its signedness is unknown

    def verdict(self) -> str:
        return {True: "PASS", False: "FAIL", None: "?"}[self.passed]


def split_records(data: bytes) -> tuple[list[bytes], int]:
    """The 9-byte records of an answer (after the 46), and how many bytes were left over."""
    n = len(data) // RECORD
    return [data[i * RECORD:(i + 1) * RECORD] for i in range(n)], len(data) - n * RECORD


def decode_record(record: bytes, tables: Tables) -> TestResult:
    mid, tid, uid = record[0], record[1], record[2]
    v, lo, hi = record[3:5], record[5:7], record[7:9]
    u = tables.uasids.get(uid)
    if u is None:
        raw = lambda b: b.hex().upper()
        return TestResult(mid, tid, uid, record[3:], raw(v), raw(lo), raw(hi), None)
    iv, ilo, ihi = u.integer(v), u.integer(lo), u.integer(hi)
    return TestResult(mid, tid, uid, record[3:], u.decode(v), u.decode(lo), u.decode(hi), ilo <= iv <= ihi)


def decode_answer(data: bytes, tables: Tables, mid: int | None = None) -> tuple[list[TestResult], int]:
    """`data` is a positive answer without the 46. With `mid`, records of any other MID are left out.
    Returns the results and how many bytes did not make a whole record."""
    records, extra = split_records(data)
    return [decode_record(r, tables) for r in records if mid is None or r[0] == mid], extra


def format_value(result: TestResult, tables: Tables, which: str) -> str:
    value = getattr(result, which)
    u = tables.uasids.get(result.uasid)
    if u is None:
        return f"0x{value} (raw)"
    return u.format(value)


def supported_mids(link: ObdLink) -> dict[int, set[int]]:
    """The MIDs each ECU lists in its 06 00, 06 20, ... bitmaps, without the bitmap MIDs themselves."""
    return {ecu: {m for m in mids if not obd.is_bitmap_pid(m)}
            for ecu, mids in obd.supported(link, SERVICE).items()}


def read_tests(link: ObdLink, tables: Tables, only: set[int] | None = None
               ) -> dict[int, dict[int, tuple[list[TestResult], int]]]:
    """Per ECU, per supported MID: the decoded test results and the leftover byte count. Each MID is asked
    once (a broadcast); an ECU's answer is kept only for MIDs it listed."""
    listed = supported_mids(link)
    result: dict[int, dict[int, tuple[list[TestResult], int]]] = {ecu: {} for ecu in listed}
    for mid in sorted(set().union(*listed.values()) if listed else ()):
        if only is not None and mid not in only:
            continue
        answers = link.query(SERVICE, bytes([mid]))
        for ecu, payload in answers.items():
            if ecu in listed and mid in listed[ecu] and payload[:1] == bytes([SERVICE + 0x40]):
                result[ecu][mid] = decode_answer(payload[1:], tables, mid)
    return result
