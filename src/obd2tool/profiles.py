"""Vehicle profiles (ADR-0019): what is known about one vehicle, as data in `data/vehicles/*.toml`.

Offline: nothing here talks to the adapter. A profile gives names and meanings; it never decides what
may be sent (that is `safety.py`). Every fact row carries `source` and `verified`, and a profile never
holds a VIN."""

import re
import tomllib
from dataclasses import dataclass
from importlib import resources

from obd2tool.errors import Obd2ToolError

PROTOCOLS = ("obd", "uds", "kwp-tp20")
SLUG = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
DATE = re.compile(r"\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])")
# 17 characters of the VIN alphabet (no I, O, Q) standing alone.
VIN_LIKE = re.compile(r"(?<![A-Za-z0-9])[A-HJ-NPR-Z0-9]{17}(?![A-Za-z0-9])")

# table -> (required keys, optional keys), besides `source` and `verified`, which every table needs.
SCHEMA: dict[str, tuple[dict[str, type], dict[str, type]]] = {
    "vehicle": ({"slug": str, "name": str, "make": str, "model": str, "year": int}, {"notes": str}),
    "fact": ({"about": str, "text": str}, {}),
    "module": ({"id": str, "name": str, "protocol": str}, {"address": int, "tx": int, "rx": int, "notes": str}),
    "identifier": ({"module": str, "did": int, "name": str, "meaning": str}, {"values": str}),
    "output": ({"module": str, "did": int, "name": str, "does": str}, {"safe_state": str, "duration": str}),
    "routine": ({"module": str, "rid": int, "name": str, "does": str}, {"safe_state": str, "duration": str}),
    "security_access": ({"module": str, "method": str}, {"owner_ok": str}),
}
LISTS = tuple(t for t in SCHEMA if t != "vehicle")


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


@dataclass(frozen=True)
class SecurityAccess:
    module: str
    method: str
    source: str
    verified: bool
    owner_ok: str = ""

    @property
    def usable(self) -> bool:
        """Only an entry the owner has OKed, with the date, may ever be used (ADR-0011)."""
        return bool(self.owner_ok)


ROWS = {"fact": Fact, "module": Module, "identifier": Identifier, "output": Output, "routine": Routine,
        "security_access": SecurityAccess}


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
        sections = [
            ("Facts", self.facts, lambda r: f"{r.about}: {r.text}"),
            ("Modules", self.modules, lambda r: f"{r.id}: {r.name}, {r.protocol}, {r.where()}"),
            ("Identifiers", self.identifiers, lambda r: f"{r.module} {r.did:04X} {r.name}: {r.meaning}"),
            ("Outputs", self.outputs, lambda r: f"{r.module} {r.did:04X} {r.name}: {r.does}"),
            ("Routines", self.routines, lambda r: f"{r.module} {r.rid:04X} {r.name}: {r.does}"),
            ("Security access", self.security_access, lambda r: f"{r.module}: {r.method}, " + (
                f"owner OK {r.owner_ok}" if r.usable else "NOT USABLE (no owner_ok)")),
        ]
        for title, rows, text in sections:
            lines.append(f"{title}:" + ("" if rows else " (none)"))
            lines += [f"  {text(r)}  ({_provenance(r)})" for r in rows]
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


def validate(doc: dict, slug: str | None = None) -> list[str]:
    """Every problem in a parsed profile, one line each; empty when it is valid. `slug` is the file's
    name without `.toml`, which the profile's own slug must match."""
    errors: list[str] = []
    for where, key, text in _strings(doc, ""):
        if key is not None and key.lower() == "vin":
            errors.append(f"{where}: a profile never holds a VIN (the repo is public)")
        if text is not None and VIN_LIKE.search(text):
            errors.append(f"{where}: looks like a VIN (17 characters); a profile never holds one")
    for key in doc:
        if key not in SCHEMA and key.lower() != "vin":
            errors.append(f"unknown table `{key}`")
    if "vehicle" not in doc:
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
    module_ids: set[str] = set()
    for where, m in good["module"]:
        if m["id"] in module_ids:
            errors.append(f"{where}: duplicate module id {m['id']!r}")
        module_ids.add(m["id"])
        if m["protocol"] not in PROTOCOLS:
            errors.append(f"{where}: `protocol` must be one of {', '.join(PROTOCOLS)}")
        elif m["protocol"] == "kwp-tp20" and ("address" not in m or "tx" in m or "rx" in m):
            errors.append(f"{where}: a kwp-tp20 module has `address` (and no tx/rx)")
        elif m["protocol"] != "kwp-tp20" and ("tx" not in m or "address" in m):
            errors.append(f"{where}: a {m['protocol']} module has `tx` (and optionally `rx`), no `address`")
    for table, number in (("identifier", "did"), ("output", "did"), ("routine", "rid"), ("security_access", None)):
        seen: set[tuple] = set()
        for where, row in good[table]:
            if row["module"] not in module_ids:
                errors.append(f"{where}: module {row['module']!r} is not a [[module]] id in this profile")
            if number and row[number] > 0xFFFF:
                errors.append(f"{where}: `{number}` is more than FFFF")
            key = (row["module"], row.get(number))
            if key in seen:
                errors.append(f"{where}: duplicate of an earlier [[{table}]] row")
            seen.add(key)
            if "owner_ok" in row and not DATE.fullmatch(row["owner_ok"]):
                errors.append(f"{where}: `owner_ok` must be a date, YYYY-MM-DD")
    return errors


def parse(text: str, slug: str | None = None) -> Profile:
    """A validated profile from TOML text. Raises ProfileError listing every problem."""
    name = slug or "(text)"
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise ProfileError(name, [f"not valid TOML: {e}"]) from None
    errors = validate(doc, slug)
    if errors:
        raise ProfileError(name, errors)
    rows = {t: tuple(ROWS[t](**r) for r in doc.get(t, [])) for t in LISTS}
    return Profile(**doc["vehicle"], facts=rows["fact"], modules=rows["module"], identifiers=rows["identifier"],
                   outputs=rows["output"], routines=rows["routine"], security_access=rows["security_access"])


def _dir():
    return resources.files("obd2tool.data").joinpath("vehicles")


def names() -> list[str]:
    """The slugs of the shipped profiles."""
    return sorted(f.name[:-5] for f in _dir().iterdir() if f.name.endswith(".toml"))


def load(name: str) -> Profile:
    """The shipped profile with this slug. Raises Obd2ToolError if there is none, ProfileError if invalid."""
    if not SLUG.fullmatch(name) or name not in names():
        raise Obd2ToolError(f"No vehicle profile {name!r}. Known: {', '.join(names()) or '(none)'}")
    return parse(_dir().joinpath(f"{name}.toml").read_text("utf-8"), name)


def check_all() -> dict[str, list[str]]:
    """Each shipped profile's problems; an empty list means it is valid."""
    result: dict[str, list[str]] = {}
    for name in names():
        try:
            load(name)
            result[name] = []
        except ProfileError as e:
            result[name] = e.errors
    return result
