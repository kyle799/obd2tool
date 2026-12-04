"""Vehicle profiles (ADR-0019): what is known about one vehicle, as data in `data/vehicles/*.toml`.

Offline: nothing here talks to the adapter. A profile gives names and meanings; it never decides what
may be sent (that is `safety.py`). Every fact row carries `source` and `verified`, and a profile never
holds a VIN.

Findings from a car go first into a local file outside the repo, `$OBD2TOOL_DATA_DIR/vehicles/<slug>.toml`,
which is laid over the packaged profile of the same slug (ADR-0022): its rows are added, and a row with
the same key replaces the packaged one. Only `add_local` writes, and only to that local file."""

import os
import re
import tomllib
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from obd2tool.errors import Obd2ToolError
from obd2tool.logfile import data_dir

PROTOCOLS = ("obd", "uds", "kwp-tp20")
SLUG = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
DATE = re.compile(r"\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])")
# 17 characters of the VIN alphabet (no I, O, Q) standing alone.
VIN_LIKE = re.compile(r"(?<![A-Za-z0-9])[A-HJ-NPR-Z0-9]{17}(?![A-Za-z0-9])")

# table -> (required keys, optional keys), besides `source` and `verified`, which every table needs.
SCHEMA: dict[str, tuple[dict[str, type], dict[str, type]]] = {
    "vehicle": ({"slug": str, "name": str, "make": str, "model": str, "year": int}, {"notes": str}),
    "fact": ({"about": str, "text": str}, {}),
    # ADR-0039: `sweep` (the range `visit` sweeps: groups, decimal, on a kwp-tp20 module; identifiers, hex, on a
    # uds one) and `backup_dids` (identifier ranges, hex, comma-separated, that `visit` backs up besides F180-F19F).
    "module": ({"id": str, "name": str, "protocol": str},
               {"address": int, "tx": int, "rx": int, "notes": str, "sweep": str, "backup_dids": str}),
    "identifier": ({"module": str, "did": int, "name": str, "meaning": str}, {"values": str}),
    "output": ({"module": str, "did": int, "name": str, "does": str}, {"safe_state": str, "duration": str}),
    "routine": ({"module": str, "rid": int, "name": str, "does": str}, {"safe_state": str, "duration": str}),
    "security_access": ({"module": str, "method": str}, {"owner_ok": str}),
    "block_field": ({"module": str, "group": int, "field": int, "name": str}, {"unit_note": str, "notes": str}),
    # ADR-0030: a service counter (oil life, filter life, distance to service) held in a UDS identifier.
    # value = big-endian integer of the identifier's bytes * scale + offset. `reset_write` (hex, the bytes a
    # reset writes to the identifier) or `reset_routine` (the routine a reset starts): at most one of them.
    "service_interval": ({"module": str, "did": int, "name": str},
                         {"unit": str, "scale": float, "offset": float, "reset_write": str, "reset_routine": int,
                          "notes": str}),
    # ADR-0036: a DPF regeneration procedure. `start`/`stop`: the requests, hex, several separated by spaces
    # ("1003 3101ABCD"), sent in order; none when not known. Conditions are checked from live readings
    # before the start; `drive_*` are the targets shown while a driving regeneration runs.
    "regen": ({"module": str, "name": str, "mode": str, "procedure": str},
              {"protocol": str, "start": str, "stop": str, "duration": str, "coolant_min_c": float,
               "fuel_min_pct": float, "engine_running": bool, "conditions": str, "pids": str, "blocks": str,
               "drive_speed_min_kmh": float, "drive_rpm_min": float, "drive_rpm_max": float, "notes": str}),
    # ADR-0040: a stationary maintenance procedure (parking brake service position, ABS bleed, ...). `steps`:
    # an array of inline tables, each `description` and optionally `request` (hex, several separated by
    # spaces, sent in order), `wait_s` (seconds to wait after it) and `pause` (the owner presses Enter
    # before it). No step has a request while none is known.
    "procedure": ({"module": str, "name": str, "kind": str, "procedure": str},
                  {"protocol": str, "steps": list, "conditions": str, "duration": str, "notes": str}),
}
STEP_KEYS = {"description": str, "request": str, "wait_s": float, "pause": bool}
REGEN_MODES = ("parked", "driving")
REQUESTS = re.compile(r"([0-9A-Fa-f]{2})+( +([0-9A-Fa-f]{2})+)*")
PID_LIST = re.compile(r"[0-9A-Fa-f]{2}( *, *[0-9A-Fa-f]{2})*")
GROUP_LIST = re.compile(r"\d{1,3}( *, *\d{1,3})*")
GROUP_RANGE = re.compile(r"(\d{1,3})(?:-(\d{1,3}))?")
DID_RANGE = re.compile(r"([0-9A-Fa-f]{1,4})(?:-([0-9A-Fa-f]{1,4}))?")
LISTS = tuple(t for t in SCHEMA if t != "vehicle")
# What makes two rows of a table the same row: a local row with the same key replaces the packaged one.
KEYS = {"fact": ("about",), "module": ("id",), "identifier": ("module", "did"), "output": ("module", "did"),
        "routine": ("module", "rid"), "security_access": ("module",), "block_field": ("module", "group", "field"),
        "service_interval": ("module", "did"), "regen": ("name",), "procedure": ("name",)}
HEX_WIDTH = {"did": 4, "rid": 4, "tx": 3, "rx": 3, "address": 2, "reset_routine": 4}   # written as hex; other numbers as decimal


class ProfileError(Obd2ToolError):
    """A vehicle profile failed validation. `errors` holds one line per problem."""

    def __init__(self, name: str, errors: list[str]):
        super().__init__(f"Profile {name} is not valid:\n  " + "\n  ".join(errors))
        self.errors = errors


@dataclass(frozen=True)
class Fact:
    about: str
    text: str
    source: str
    verified: bool
    origin: str = "repo"         # "local": from the local findings file (ADR-0022)


@dataclass(frozen=True)
class Module:
    id: str
    name: str
    protocol: str
    source: str
    verified: bool
    address: int | None = None
    tx: int | None = None
    rx: int | None = None
    notes: str = ""
    sweep: str = ""              # ADR-0039
    backup_dids: str = ""
    origin: str = "repo"

    def where(self) -> str:
        if self.address is not None:
            return f"address {self.address:02X}"
        return f"tx {self.tx:X}" + (f" rx {self.rx:X}" if self.rx is not None else "")


@dataclass(frozen=True)
class Identifier:
    module: str
    did: int
    name: str
    meaning: str
    source: str
    verified: bool
    values: str = ""
    origin: str = "repo"


@dataclass(frozen=True)
class Output:
    module: str
    did: int
    name: str
    does: str
    source: str
    verified: bool
    safe_state: str = ""
    duration: str = ""
    origin: str = "repo"


@dataclass(frozen=True)
class Routine:
    module: str
    rid: int
    name: str
    does: str
    source: str
    verified: bool
    safe_state: str = ""
    duration: str = ""
    origin: str = "repo"


@dataclass(frozen=True)
class SecurityAccess:
    module: str
    method: str
    source: str
    verified: bool
    owner_ok: str = ""
    origin: str = "repo"

    @property
    def usable(self) -> bool:
        """Only an entry the owner has OKed, with the date, may ever be used (ADR-0011)."""
        return bool(self.owner_ok)


@dataclass(frozen=True)
class BlockField:
    """What one field of one VW/Audi measuring block group is, in one module (ADR-0022)."""
    module: str
    group: int
    field: int                   # position in the group, from 1
    name: str
    source: str
    verified: bool
    unit_note: str = ""
    notes: str = ""
    origin: str = "repo"

    def label(self) -> str:
        """As `blocks --vehicle` prints it next to the field."""
        return (self.name + (f", {self.unit_note}" if self.unit_note else "")
                + ("" if self.verified else " (UNVERIFIED)"))


@dataclass(frozen=True)
class ServiceInterval:
    """A service counter in one UDS identifier, and how it is reset if that is known (ADR-0030)."""

    module: str
    did: int
    name: str
    source: str
    verified: bool
    unit: str = ""
    scale: float = 1.0
    offset: float = 0.0
    reset_write: str = ""
    reset_routine: int | None = None
    notes: str = ""
    origin: str = "repo"

    def value(self, raw: bytes) -> float:
        return int.from_bytes(raw, "big") * self.scale + self.offset

    def text(self, raw: bytes) -> str:
        return f"{self.value(raw):g} {self.unit}".strip()

    def reset_bytes(self) -> bytes:
        return bytes.fromhex(self.reset_write)

    def reset_text(self) -> str:
        if self.reset_write:
            return f"reset: write {self.reset_bytes().hex(' ').upper()}"
        if self.reset_routine is not None:
            return f"reset: routine {self.reset_routine:04X}"
        return "reset: not known"


@dataclass(frozen=True)
class Regen:
    """A DPF regeneration procedure on one module, parked or while driving, and its start request if that
    is known (ADR-0036)."""

    module: str
    name: str
    mode: str                    # "parked" or "driving"
    procedure: str
    source: str
    verified: bool
    protocol: str = ""           # "uds", or for a kwp-tp20 module "kwp" (default) or "uds" (inside TP2.0)
    start: str = ""
    stop: str = ""
    duration: str = ""
    coolant_min_c: float | None = None
    fuel_min_pct: float | None = None
    engine_running: bool = False
    conditions: str = ""
    pids: str = ""
    blocks: str = ""
    drive_speed_min_kmh: float | None = None
    drive_rpm_min: float | None = None
    drive_rpm_max: float | None = None
    notes: str = ""
    origin: str = "repo"

    @staticmethod
    def _requests(text: str) -> list[bytes]:
        return [bytes.fromhex(t) for t in text.split()]

    def start_requests(self) -> list[bytes]:
        return self._requests(self.start)

    def stop_requests(self) -> list[bytes]:
        return self._requests(self.stop)

    def pid_list(self) -> list[int]:
        return [int(x, 16) for x in self.pids.split(",") if x.strip()]

    def block_list(self) -> list[int]:
        return [int(x) for x in self.blocks.split(",") if x.strip()]

    def summary(self) -> str:
        return (f"{self.name}: {self.mode}, module {self.module}, "
                + ("start request known" if self.start else "start request NOT KNOWN"))


@dataclass(frozen=True)
class Step:
    """One step of a procedure: what it does, and its request(s) when they are known (ADR-0040)."""
    description: str
    request: str = ""
    wait_s: float = 0.0
    pause: bool = False

    def requests(self) -> list[bytes]:
        return [bytes.fromhex(t) for t in self.request.split()]


@dataclass(frozen=True)
class Procedure:
    """A stationary maintenance procedure on one module, as documented, with its steps (ADR-0040)."""

    module: str
    name: str
    kind: str                    # what it is for, e.g. "parking-brake", "abs-bleed"
    procedure: str
    source: str
    verified: bool
    protocol: str = ""           # as on [[regen]]: "uds", or for a kwp-tp20 module "kwp" (default) or "uds"
    steps: tuple = ()
    conditions: str = ""
    duration: str = ""
    notes: str = ""
    origin: str = "repo"

    def __post_init__(self):
        object.__setattr__(self, "steps", tuple(s if isinstance(s, Step) else Step(**s) for s in self.steps))

    def requests(self) -> list[bytes]:
        return [p for s in self.steps for p in s.requests()]

    def summary(self) -> str:
        known = sum(bool(s.request) for s in self.steps)
        return (f"{self.name}: {self.kind}, module {self.module}, {len(self.steps)} step(s), "
                + (f"requests known for {known}" if known else "requests NOT KNOWN"))


ROWS = {"fact": Fact, "module": Module, "identifier": Identifier, "output": Output, "routine": Routine,
        "security_access": SecurityAccess, "block_field": BlockField, "service_interval": ServiceInterval,
        "regen": Regen, "procedure": Procedure}


def _provenance(row) -> str:
    return f"{'verified' if row.verified else 'UNVERIFIED'}; source: {row.source}"


@dataclass(frozen=True)
class Profile:
    slug: str
    name: str
    make: str
    model: str
    year: int
    source: str
    verified: bool
    notes: str = ""
    facts: tuple[Fact, ...] = ()
    modules: tuple[Module, ...] = ()
    identifiers: tuple[Identifier, ...] = ()
    outputs: tuple[Output, ...] = ()
    routines: tuple[Routine, ...] = ()
    security_access: tuple[SecurityAccess, ...] = ()
    block_fields: tuple[BlockField, ...] = ()
    service_intervals: tuple[ServiceInterval, ...] = ()
    regens: tuple[Regen, ...] = ()
    procedures: tuple[Procedure, ...] = ()
    local_file: str = ""         # the local findings file that was laid over it, if there is one

    @property
    def local_rows(self) -> int:
        tables = (self.facts, self.modules, self.identifiers, self.outputs, self.routines, self.security_access,
                  self.block_fields, self.service_intervals, self.regens, self.procedures)
        return sum(r.origin == "local" for rows in tables for r in rows)

    def tp20_module(self, address: int) -> Module | None:
        """The kwp-tp20 module at this TP2.0 address."""
        return next((m for m in self.modules if m.protocol == "kwp-tp20" and m.address == address), None)

    def block_field(self, address: int, group: int, field: int) -> BlockField | None:
        """What field `field` (from 1) of measuring block `group` is in the module at this TP2.0 address."""
        m = self.tp20_module(address)
        return next((r for r in self.block_fields
                     if m and (r.module, r.group, r.field) == (m.id, group, field)), None)

    def module(self, key: str | int) -> Module | None:
        """A module by its id, or by its request id / TP2.0 address as a number."""
        for m in self.modules:
            if key == m.id or (isinstance(key, int) and key in (m.tx, m.address)):
                return m
        return None

    def _find(self, rows, attr: str, module: str | int, number: int):
        m = self.module(module)
        return next((r for r in rows if m and r.module == m.id and getattr(r, attr) == number), None)

    def identifier(self, module: str | int, did: int) -> Identifier | None:
        """What data identifier `did` is in `module` (its id, request id or address); None if unknown."""
        return self._find(self.identifiers, "did", module, did)

    def output(self, module: str | int, did: int) -> Output | None:
        return self._find(self.outputs, "did", module, did)

    def routine(self, module: str | int, rid: int) -> Routine | None:
        return self._find(self.routines, "rid", module, rid)

    def service_interval(self, name: str) -> ServiceInterval | None:
        return next((r for r in self.service_intervals if r.name == name), None)

    def regen(self, name: str) -> Regen | None:
        return next((r for r in self.regens if r.name == name), None)

    def procedure(self, name: str) -> Procedure | None:
        return next((r for r in self.procedures if r.name == name), None)

    def security(self, module: str | int) -> SecurityAccess | None:
        """The security access entry for a module, only if the owner has OKed it."""
        m = self.module(module)
        return next((e for e in self.security_access if m and e.module == m.id and e.usable), None)

    def describe(self, kind: str, module: int, number: int) -> str:
        """One or two lines for the change commands: what the profile says `number` is in the module with
        request id `module`. `kind` is 'identifier', 'output' or 'routine'."""
        m = self.module(module)
        row = getattr(self, kind)(module, number)
        head = f"Profile {self.slug}: {kind} {number:04X} in module {m.name if m else f'{module:X}'}"
        if row is None:
            return f"{head}: not in the profile (meaning unknown)"
        text = f"{head}: {row.name}: {row.meaning if kind == 'identifier' else row.does} ({_provenance(row)})"
        extra = [("values", getattr(row, "values", "")), ("safe state", getattr(row, "safe_state", "")),
                 ("duration", getattr(row, "duration", ""))]
        return text + "".join(f"\n  {label}: {value}" for label, value in extra if value)

    def show(self) -> str:
        lines = [f"{self.slug}: {self.name}", f"  make {self.make}, model {self.model}, year {self.year}"
                 f"  ({_provenance(self)})"]
        if self.notes:
            lines.append(f"  notes: {self.notes}")
        lines.append(f"  local findings: {self.local_file} ({self.local_rows} row(s), marked `local` below)"
                     if self.local_file else "  local findings: none (every row below is from the repo)")
        sections = [
            ("Facts", self.facts, lambda r: f"{r.about}: {r.text}"),
            ("Modules", self.modules, lambda r: f"{r.id}: {r.name}, {r.protocol}, {r.where()}"
             + (f", visit sweeps {r.sweep}" if r.sweep else "") + (f", backup also {r.backup_dids}" if r.backup_dids else "")),
            ("Identifiers", self.identifiers, lambda r: f"{r.module} {r.did:04X} {r.name}: {r.meaning}"),
            ("Outputs", self.outputs, lambda r: f"{r.module} {r.did:04X} {r.name}: {r.does}"),
            ("Routines", self.routines, lambda r: f"{r.module} {r.rid:04X} {r.name}: {r.does}"),
            ("Security access", self.security_access, lambda r: f"{r.module}: {r.method}, " + (
                f"owner OK {r.owner_ok}" if r.usable else "NOT USABLE (no owner_ok)")),
            ("Block fields", self.block_fields, lambda r: f"{r.module} group {r.group:03d} field {r.field} {r.name}"
             + (f", {r.unit_note}" if r.unit_note else "")),
            ("Service intervals", self.service_intervals, lambda r: f"{r.module} {r.did:04X} {r.name}"
             + (f" [{r.unit}]" if r.unit else "") + f", {r.reset_text()}"),
            ("Regeneration", self.regens, lambda r: r.summary()),
            ("Procedures", self.procedures, lambda r: r.summary()),
        ]
        for title, rows, text in sections:
            lines.append(f"{title}:" + ("" if rows else " (none)"))
            lines += [f"  {r.origin:5}  {text(r)}  ({_provenance(r)})" for r in rows]
        return "\n".join(lines)


def _strings(value, path: str):
    """Every key and string value in the document, with where it is."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield f"{path}.{k}" if path else k, k, None
            yield from _strings(v, f"{path}.{k}" if path else k)
    elif isinstance(value, list):
        for i, v in enumerate(value, 1):
            yield from _strings(v, f"{path}[{i}]")
    elif isinstance(value, str):
        yield path, None, value


def _check_row(table: str, where: str, row, errors: list[str]) -> bool:
    if not isinstance(row, dict):
        errors.append(f"{where}: must be a table")
        return False
    required, optional = SCHEMA[table]
    types = {**required, **optional, "source": str, "verified": bool}
    before = len(errors)
    for key in (*required, "source", "verified"):
        if key not in row:
            errors.append(f"{where}: missing `{key}`")
    for key, value in row.items():
        if key not in types:
            errors.append(f"{where}: unknown key `{key}`")
        elif type(value) is not types[key]:  # bool is not an int here
            errors.append(f"{where}: `{key}` must be {types[key].__name__}")
        elif types[key] is str and not value.strip() and key in (*required, "source"):
            errors.append(f"{where}: `{key}` is empty")
        elif types[key] is int and value < 0:
            errors.append(f"{where}: `{key}` is negative")
    return len(errors) == before


def validate(doc: dict, slug: str | None = None, base: dict | None = None) -> list[str]:
    """Every problem in a parsed profile, one line each; empty when it is valid. `slug` is the file's
    name without `.toml`, which the profile's own slug must match. With `base` (a valid packaged profile),
    `doc` is that vehicle's local findings file: rows only, which may name the packaged modules."""
    errors: list[str] = []
    for where, key, text in _strings(doc, ""):
        if key is not None and key.lower() == "vin":
            errors.append(f"{where}: a profile never holds a VIN (the repo is public)")
        if text is not None and VIN_LIKE.search(text):
            errors.append(f"{where}: looks like a VIN (17 characters); a profile never holds one")
    for key in doc:
        if key not in SCHEMA and key.lower() != "vin":
            errors.append(f"unknown table `{key}`")
    if base is not None:
        if "vehicle" in doc:
            errors.append("[vehicle]: a local file holds findings only; the vehicle is described by the "
                          "packaged profile (remove this table)")
    elif "vehicle" not in doc:
        errors.append("missing [vehicle]")
    elif _check_row("vehicle", "[vehicle]", doc["vehicle"], errors):
        v = doc["vehicle"]
        if not SLUG.fullmatch(v["slug"]):
            errors.append("[vehicle]: `slug` must be lower-case letters, digits and dashes")
        elif slug is not None and v["slug"] != slug:
            errors.append(f"[vehicle]: `slug` is {v['slug']!r} but the file is {slug}.toml")
    good: dict[str, list[tuple[str, dict]]] = {t: [] for t in LISTS}
    for table in LISTS:
        rows = doc.get(table, [])
        if not isinstance(rows, list):
            errors.append(f"`{table}` must be written [[{table}]]")
            continue
        for i, row in enumerate(rows, 1):
            where = f"[[{table}]] #{i}"
            if _check_row(table, where, row, errors):
                good[table].append((where, row))
    modules: dict[str, dict] = {m["id"]: m for m in (base or {}).get("module", [])}
    module_ids: set[str] = set()
    for where, m in good["module"]:
        if m["id"] in module_ids:
            errors.append(f"{where}: duplicate module id {m['id']!r}")
        module_ids.add(m["id"])
        modules[m["id"]] = m
        if m["protocol"] not in PROTOCOLS:
            errors.append(f"{where}: `protocol` must be one of {', '.join(PROTOCOLS)}")
        elif m["protocol"] == "kwp-tp20" and ("address" not in m or "tx" in m or "rx" in m):
            errors.append(f"{where}: a kwp-tp20 module has `address` (and no tx/rx)")
        elif m["protocol"] != "kwp-tp20" and ("tx" not in m or "address" in m):
            errors.append(f"{where}: a {m['protocol']} module has `tx` (and optionally `rx`), no `address`")
        _check_visit_keys(where, m, errors)
    for table in ("identifier", "output", "routine", "security_access", "block_field", "service_interval", "regen",
                  "procedure"):
        number = {"identifier": "did", "output": "did", "routine": "rid", "service_interval": "did"}.get(table)
        seen: set[tuple] = set()
        names: set[str] = set()
        for where, row in good[table]:
            if row["module"] not in modules:
                errors.append(f"{where}: module {row['module']!r} is not a [[module]] id in this profile")
            elif table == "block_field" and modules[row["module"]].get("protocol") != "kwp-tp20":
                errors.append(f"{where}: module {row['module']!r} is not a kwp-tp20 module (measuring blocks "
                              "are read over TP2.0)")
            if number and row[number] > 0xFFFF:
                errors.append(f"{where}: `{number}` is more than FFFF")
            if table == "service_interval":
                if modules.get(row["module"], {}).get("protocol") == "kwp-tp20":
                    errors.append(f"{where}: service intervals are UDS identifiers; {row['module']!r} is kwp-tp20")
                if row["name"] in names:
                    errors.append(f"{where}: duplicate service interval name {row['name']!r}")
                names.add(row["name"])
                if row.get("scale") == 0:
                    errors.append(f"{where}: `scale` is 0")
                if "reset_write" in row and "reset_routine" in row:
                    errors.append(f"{where}: `reset_write` or `reset_routine`, not both")
                if "reset_write" in row and not re.fullmatch(r"([0-9A-Fa-f]{2})+", row["reset_write"]):
                    errors.append(f"{where}: `reset_write` is the bytes to write, as hex (e.g. \"64\")")
                if row.get("reset_routine", 0) > 0xFFFF:
                    errors.append(f"{where}: `reset_routine` is more than FFFF")
            if table == "regen":
                _check_regen(where, row, modules.get(row["module"]), names, errors)
            if table == "procedure":
                _check_procedure(where, row, modules.get(row["module"]), names, errors)
            if table == "block_field" and not 1 <= row["group"] <= 255:
                errors.append(f"{where}: `group` must be 1 to 255")
            if table == "block_field" and row["field"] < 1:
                errors.append(f"{where}: `field` counts from 1")
            key = _key(table, row)
            if key in seen:
                errors.append(f"{where}: duplicate of an earlier [[{table}]] row")
            seen.add(key)
            if "owner_ok" in row and not DATE.fullmatch(row["owner_ok"]):
                errors.append(f"{where}: `owner_ok` must be a date, YYYY-MM-DD")
    return errors


def _ranges_ok(text: str, pattern: re.Pattern, base: int, top: int, single: bool) -> bool:
    parts = [p.strip() for p in text.split(",")]
    if single and len(parts) != 1:
        return False
    for part in parts:
        m = pattern.fullmatch(part)
        if not m:
            return False
        lo, hi = int(m.group(1), base), int(m.group(2) or m.group(1), base)
        if not 0 <= lo <= hi <= top:
            return False
    return True


def _check_visit_keys(where: str, m: dict, errors: list[str]) -> None:
    """`sweep` and `backup_dids` on a [[module]] row (ADR-0039)."""
    if "sweep" in m:
        if m["protocol"] == "kwp-tp20":
            if not _ranges_ok(m["sweep"], GROUP_RANGE, 10, 255, True):
                errors.append(f"{where}: `sweep` on a kwp-tp20 module is measuring block groups, decimal LO-HI "
                              "within 0-255, e.g. \"1-255\"")
        elif m["protocol"] == "uds":
            if not _ranges_ok(m["sweep"], DID_RANGE, 16, 0xFFFF, True):
                errors.append(f"{where}: `sweep` on a uds module is identifiers, hex LO-HI, e.g. \"F180-F19F\"")
        else:
            errors.append(f"{where}: `sweep` is for uds and kwp-tp20 modules")
    if "backup_dids" in m:
        if m["protocol"] == "obd":
            errors.append(f"{where}: `backup_dids` is for uds and kwp-tp20 modules")
        elif not _ranges_ok(m["backup_dids"], DID_RANGE, 16, 0xFFFF, False):
            errors.append(f"{where}: `backup_dids` is identifier ranges, hex, comma-separated, e.g. \"0600-06FF,0700\"")


def _check_regen(where: str, row: dict, module: dict | None, names: set[str], errors: list[str]) -> None:
    """The rules of a [[regen]] row (ADR-0036), besides the key and type checks every row gets."""
    if row["name"] in names:
        errors.append(f"{where}: duplicate regeneration name {row['name']!r}")
    names.add(row["name"])
    if row["mode"] not in REGEN_MODES:
        errors.append(f"{where}: `mode` must be one of {', '.join(REGEN_MODES)}")
    tp20 = bool(module) and module.get("protocol") == "kwp-tp20"
    if "protocol" in row and row["protocol"] not in (("kwp", "uds") if tp20 else ("uds",)):
        errors.append(f"{where}: `protocol` must be " + ("kwp or uds (inside TP2.0)" if tp20 else
                                                          "uds (the module is reached by its request id)"))
    for key in ("start", "stop"):
        if key in row and not REQUESTS.fullmatch(row[key].strip()):
            errors.append(f"{where}: `{key}` is one or more requests as hex, separated by spaces (e.g. \"1003 3101ABCD\")")
    if "stop" in row and "start" not in row:
        errors.append(f"{where}: a `stop` request without a `start` request")
    if "pids" in row and not PID_LIST.fullmatch(row["pids"].strip()):
        errors.append(f"{where}: `pids` is service 01 PIDs as hex, separated by commas (e.g. \"8B, 7C\")")
    if "blocks" in row:
        if not GROUP_LIST.fullmatch(row["blocks"].strip()) or not all(
                1 <= int(g) <= 255 for g in row["blocks"].split(",")):
            errors.append(f"{where}: `blocks` is measuring block groups 1 to 255, decimal, separated by commas")
        elif module and not tp20:
            errors.append(f"{where}: `blocks` needs a kwp-tp20 module (measuring blocks are read over TP2.0)")
    if row["mode"] != "driving" and any(k.startswith("drive_") for k in row):
        errors.append(f"{where}: `drive_*` targets are for a driving regeneration (mode = \"driving\")")
    if not 0 <= row.get("fuel_min_pct", 0) <= 100:
        errors.append(f"{where}: `fuel_min_pct` must be 0 to 100")
    if row.get("drive_rpm_min", 0) > row.get("drive_rpm_max", float("inf")):
        errors.append(f"{where}: `drive_rpm_min` is above `drive_rpm_max`")


def _check_procedure(where: str, row: dict, module: dict | None, names: set[str], errors: list[str]) -> None:
    """The rules of a [[procedure]] row (ADR-0040), besides the key and type checks every row gets."""
    if row["name"] in names:
        errors.append(f"{where}: duplicate procedure name {row['name']!r}")
    names.add(row["name"])
    tp20 = bool(module) and module.get("protocol") == "kwp-tp20"
    if module and module.get("protocol") == "obd":
        errors.append(f"{where}: module {row['module']!r} is an obd module; a procedure goes to a uds or "
                      "kwp-tp20 module")
    elif "protocol" in row and row["protocol"] not in (("kwp", "uds") if tp20 else ("uds",)):
        errors.append(f"{where}: `protocol` must be " + ("kwp or uds (inside TP2.0)" if tp20 else
                                                          "uds (the module is reached by its request id)"))
    for i, step in enumerate(row.get("steps", []), 1):
        at = f"{where} step {i}"
        if not isinstance(step, dict):
            errors.append(f'{at}: a step is a table ({{ description = "...", request = "..." }})')
            continue
        if not isinstance(step.get("description"), str) or not step["description"].strip():
            errors.append(f"{at}: missing `description`")
        for key, value in step.items():
            if key not in STEP_KEYS:
                errors.append(f"{at}: unknown key `{key}` (a step has {', '.join(STEP_KEYS)})")
            elif type(value) is not STEP_KEYS[key]:
                errors.append(f"{at}: `{key}` must be {STEP_KEYS[key].__name__}")
        if isinstance(step.get("request"), str) and not REQUESTS.fullmatch(step["request"].strip()):
            errors.append(f'{at}: `request` is one or more requests as hex, separated by spaces (e.g. "1003 3101ABCD")')
        if isinstance(step.get("wait_s"), float) and not 0 <= step["wait_s"] <= 600:
            errors.append(f"{at}: `wait_s` must be 0 to 600 seconds")


def _key(table: str, row: dict) -> tuple:
    return tuple(row.get(k) for k in KEYS[table])


def _toml(text: str, name: str) -> dict:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise ProfileError(name, [f"not valid TOML: {e}"]) from None


def _overlay(doc: dict, local: dict) -> dict[str, list[tuple[dict, str]]]:
    """Per table, the packaged rows a local row does not replace, then the local rows; each with its origin."""
    rows = {}
    for t in LISTS:
        mine = local.get(t, [])
        replaced = {_key(t, r) for r in mine}
        rows[t] = ([(r, "repo") for r in doc.get(t, []) if _key(t, r) not in replaced]
                   + [(r, "local") for r in mine])
    return rows


def parse(text: str, slug: str | None = None, local: str | None = None, local_file: str = "") -> Profile:
    """A validated profile from TOML text. Raises ProfileError listing every problem. `local` is the text
    of the vehicle's local findings file, laid over it (ADR-0022); its problems are reported under
    `local_file`."""
    name = slug or "(text)"
    doc = _toml(text, name)
    errors = validate(doc, slug)
    if errors:
        raise ProfileError(name, errors)
    local_doc: dict = {}
    if local is not None:
        local_name = local_file or f"{name} (local)"
        local_doc = _toml(local, local_name)
        errors = validate(local_doc, base=doc)
        if not errors:   # e.g. a local module that changes the protocol under a packaged block field
            merged = {**doc, **{t: [r for r, _ in rows] for t, rows in _overlay(doc, local_doc).items()}}
            errors = [f"laid over the packaged profile: {e}" for e in validate(merged, slug)]
        if errors:
            raise ProfileError(local_name, errors)
    rows = {t: tuple(ROWS[t](**r, origin=origin) for r, origin in pairs)
            for t, pairs in _overlay(doc, local_doc).items()}
    return Profile(**doc["vehicle"], facts=rows["fact"], modules=rows["module"], identifiers=rows["identifier"],
                   outputs=rows["output"], routines=rows["routine"], security_access=rows["security_access"],
                   block_fields=rows["block_field"], service_intervals=rows["service_interval"], regens=rows["regen"],
                   procedures=rows["procedure"], local_file=local_file if local is not None else "")


def _dir():
    return resources.files("obd2tool.data").joinpath("vehicles")


def names() -> list[str]:
    """The slugs of the shipped profiles."""
    return sorted(f.name[:-5] for f in _dir().iterdir() if f.name.endswith(".toml"))


def _packaged_text(name: str) -> str:
    return _dir().joinpath(f"{name}.toml").read_text("utf-8")


def local_dir() -> Path:
    """Where the local findings files are: outside the repo; in practice mode, under `sim`."""
    return data_dir() / "vehicles"


def local_path(name: str) -> Path:
    return local_dir() / f"{name}.toml"


def local_names() -> list[str]:
    """The slugs that have a local findings file. Empty when there is no data directory."""
    try:
        return sorted(f.name[:-5] for f in local_dir().iterdir() if f.name.endswith(".toml"))
    except OSError:
        return []


def _local_text(name: str) -> str | None:
    path = local_path(name)
    try:
        return path.read_text("utf-8")
    except (FileNotFoundError, NotADirectoryError):
        return None
    except (OSError, UnicodeDecodeError) as e:
        raise Obd2ToolError(f"Can't read the local findings file {path}: {e}") from None


def orphan_fix(name: str) -> str:
    """What to do about a local findings file whose slug has no packaged profile."""
    return (f"{local_path(name)} has no packaged profile to lay over. Add src/obd2tool/data/vehicles/{name}.toml "
            f"(a [vehicle] table with slug {name!r}) to the repo, or rename the local file to one of: "
            f"{', '.join(names()) or '(none)'}")


def load(name: str, local: bool = True) -> Profile:
    """The shipped profile with this slug, with the vehicle's local findings laid over it when there are
    any (`local=False`: the shipped profile alone). Raises Obd2ToolError if there is none, ProfileError if
    invalid."""
    if not SLUG.fullmatch(name) or name not in names():
        if SLUG.fullmatch(name) and _local_text(name) is not None:
            raise Obd2ToolError(f"No vehicle profile {name!r}: {orphan_fix(name)}")
        raise Obd2ToolError(f"No vehicle profile {name!r}. Known: {', '.join(names()) or '(none)'}")
    local_text = _local_text(name) if local else None
    return parse(_packaged_text(name), name, local_text, str(local_path(name)) if local_text is not None else "")


def check_all() -> dict[str, list[str]]:
    """Each shipped profile's problems, by slug, then each local findings file's, by path; an empty list
    means it is valid."""
    result: dict[str, list[str]] = {}
    for name in names():
        try:
            load(name, local=False)
            result[name] = []
        except ProfileError as e:
            result[name] = e.errors
    for name in local_names():
        path = str(local_path(name))
        if name not in result:
            result[path] = [orphan_fix(name)]
        elif result[name]:
            result[path] = [f"the packaged profile {name} is not valid; fix that first"]
        else:
            try:
                load(name)
                result[path] = []
            except ProfileError as e:
                result[path] = e.errors
            except Obd2ToolError as e:
                result[path] = [str(e)]
    return result


# --- Writing the local findings file (ADR-0022). The standard library has no TOML writer; this writes the
# --- small subset a profile uses: arrays of tables whose values are strings, integers and booleans.

_ESCAPES = {'"': '\\"', "\\": "\\\\", "\b": "\\b", "\t": "\\t", "\n": "\\n", "\f": "\\f", "\r": "\\r"}


def _toml_string(text: str) -> str:
    return '"' + "".join(_ESCAPES.get(c) or (f"\\u{ord(c):04X}" if ord(c) < 0x20 or ord(c) == 0x7F else c)
                         for c in text) + '"'


def _toml_value(key: str, v) -> str:
    if isinstance(v, list):          # a procedure's steps (ADR-0040): one inline table per line
        return "[\n" + "".join("  { " + ", ".join(f"{k} = {_toml_value(k, x)}" for k, x in item.items()) + " },\n"
                               for item in v) + "]"
    return (("true" if v else "false") if isinstance(v, bool) else
            _toml_string(v) if isinstance(v, str) else
            f"0x{v:0{HEX_WIDTH[key]}X}" if key in HEX_WIDTH and v >= 0 else str(v))


def row_text(table: str, row: dict) -> str:
    """One row as TOML, keys in the schema's order."""
    required, optional = SCHEMA[table]
    lines = [f"[[{table}]]"]
    for key in (*required, *optional, "source", "verified"):
        if key in row:
            lines.append(f"{key} = {_toml_value(key, row[key])}")
    return "\n".join(lines) + "\n"


def local_file_text(name: str, doc: dict) -> str:
    head = (f"# Local findings for {name} (obd2tool, ADR-0022). Private: this file is outside the repo.\n"
            "# It is laid over the packaged profile of the same name: rows are added, and a row with the same\n"
            "# key (module + identifier, module + group + field, ...) replaces the packaged one.\n"
            "# Written by `profile add-module`, `name-field`, `name-did`, `add-service` and `add-regen`. Hand edits\n"
            "# to rows are kept; comments are not. Every row needs `source` and `verified`. Never a VIN.\n")
    return head + "".join("\n" + row_text(t, r) for t in LISTS for r in doc.get(t, []))


def add_local(name: str, table: str, row: dict) -> tuple[Path, dict | None]:
    """Record one row in the vehicle's local findings file, creating the file if needed; a local row with
    the same key is replaced. Returns the file and the local row that was replaced, if any. The new text
    is validated before anything is written; then it is written beside the old file, loaded back and
    validated again, and only then put in its place: on any failure the old file is as it was. Never
    writes to the packaged profiles."""
    load(name)                                   # the packaged profile exists, and what is there is valid
    path = local_path(name)
    old_text = _local_text(name)
    doc = _toml(old_text, str(path)) if old_text is not None else {}
    key = _key(table, row)
    replaced = next((r for r in doc.get(table, []) if _key(table, r) == key), None)
    doc[table] = [r for r in doc.get(table, []) if _key(table, r) != key] + [row]
    tmp = path.with_name(path.name + ".tmp")
    try:
        text = local_file_text(name, doc)
        parse(_packaged_text(name), name, text, str(path))
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(text, "utf-8")
        parse(_packaged_text(name), name, tmp.read_text("utf-8"), str(path))
        os.replace(tmp, path)
    except ProfileError as e:
        raise ProfileError(f"{path} with this row", e.errors + ["nothing was written"]) from None
    except (OSError, UnicodeError) as e:
        raise Obd2ToolError(f"Can't write {path}: {e}; nothing was written") from None
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    return path, replaced
