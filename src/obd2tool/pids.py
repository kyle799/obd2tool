"""Parameter definitions loaded from the TOML data files (ADR-0004) and their decoding."""

import math
import tomllib
from dataclasses import dataclass
from importlib import resources

# What a value decodes to when the ECU's own flags in byte A say so (ADR-0023).
NOT_SUPPORTED = "not supported"
NO_DATA = "no data"


@dataclass(frozen=True)
class Field:
    """One bit field of a `kind = "bits"` parameter (ADR-0017). Bit 0 is the least significant bit of the
    parameter's big-endian integer."""

    name: str
    bit: int
    width: int = 1
    description: str = ""
    enum: str = ""                              # name of the [enum.*] table, "" for a plain number
    present_bit: int | None = None              # the field exists only when this bit is 1
    when_bit: int | None = None                 # the field applies only when this bit equals when_value
    when_value: int = 1
    labels: tuple[tuple[int, str], ...] = ()    # the enum table, filled in by the loader

    def applies(self, raw: int) -> bool:
        if self.when_bit is not None and (raw >> self.when_bit) & 1 != self.when_value:
            return False
        return self.present_bit is None or bool((raw >> self.present_bit) & 1)

    def extract(self, raw: int) -> int:
        return (raw >> self.bit) & ((1 << self.width) - 1)

    def label(self, value: int) -> int | str:
        """The enum text; the number itself for a plain field or a value the table does not list."""
        return dict(self.labels).get(value, value)


@dataclass(frozen=True)
class PidDef:
    pid: int
    name: str
    description: str
    bytes: int
    start: int = 0
    scale: float = 1.0
    offset: float = 0.0
    unit: str = ""
    kind: str = "linear"
    decimals: int | None = None
    signed: bool = False                # `linear` only: the bytes are a two's complement integer
    present_bit: int | None = None      # the value exists only when this bit of byte A is 1 (ADR-0023)
    no_data_bit: int | None = None      # the sensor has no result when this bit of byte A is 1
    fields: tuple[Field, ...] = ()

    def decode(self, data: bytes) -> float | str | dict | None:
        """`data` is the answer after the PID byte. None if the answer is too short. A `bits` parameter
        gives {field name: enum text or number} for the fields that apply. NOT_SUPPORTED or NO_DATA when
        the flags in the answer's first byte say so: the value's own bytes are then not looked at."""
        if self.present_bit is not None or self.no_data_bit is not None:
            if not data:
                return None
            if self.present_bit is not None and not (data[0] >> self.present_bit) & 1:
                return NOT_SUPPORTED
            if self.no_data_bit is not None and (data[0] >> self.no_data_bit) & 1:
                return NO_DATA
        chunk = data[self.start : self.start + self.bytes]
        if len(chunk) < self.bytes:
            return None
        if self.kind == "raw":
            return chunk.hex(" ").upper()
        if self.kind == "bits":
            return {f.name: f.label(v) for f, v in self.decode_fields(data) or []}
        return int.from_bytes(chunk, "big", signed=self.signed) * self.scale + self.offset

    def decode_fields(self, data: bytes) -> list[tuple[Field, int]] | None:
        """The bit fields that apply to this answer, each with its number. None if it is too short."""
        chunk = data[self.start : self.start + self.bytes]
        if len(chunk) < self.bytes:
            return None
        raw = int.from_bytes(chunk, "big")
        return [(f, f.extract(raw)) for f in self.fields if f.applies(raw)]

    def digits(self) -> int:
        """Decimals shown: `decimals` from the data file, else enough for one step of `scale`."""
        if self.decimals is not None:
            return self.decimals
        if self.scale >= 1:
            return 0
        return min(3, math.ceil(-math.log10(self.scale)))

    def format(self, value: float | str | dict | None) -> str:
        if value is None:
            return "(short answer)"
        if isinstance(value, str):
            return value
        if isinstance(value, dict):
            return ", ".join(f"{k} {v}" for k, v in value.items())
        text = f"{value:.{self.digits()}f}"
        return f"{text} {self.unit}".strip()


@dataclass(frozen=True)
class Catalog:
    by_pid: dict[int, list[PidDef]]
    by_name: dict[str, PidDef]

    def lookup(self, key: str) -> PidDef:
        """By name ('engine_rpm') or hex PID ('0C', '0x0c'); the first entry of that PID."""
        if key in self.by_name:
            return self.by_name[key]
        try:
            pid = int(key, 16)
        except ValueError:
            raise KeyError(f"Unknown PID {key!r}") from None
        if pid in self.by_pid:
            return self.by_pid[pid][0]
        raise KeyError(f"PID 0x{pid:02X} has no definition yet")

    def select(self, key: str) -> list[PidDef]:
        """Like `lookup`, but a hex PID gives every entry of that PID (a multi-field PID has several)."""
        first = self.lookup(key)
        return [first] if key in self.by_name else list(self.by_pid[first.pid])


def _fields(entry: dict, layouts: dict, enums: dict) -> tuple[Field, ...]:
    """The fields of a `bits` entry: its layouts, in order, each checked against the entry's size."""
    name, bits = entry["name"], entry["bytes"] * 8
    out: list[Field] = []
    for layout in entry.pop("layouts", []):
        if layout not in layouts:
            raise ValueError(f"Unknown layout {layout} in {name}")
        for raw in layouts[layout]["fields"]:
            f = Field(**raw)
            if f.enum and f.enum not in enums:
                raise ValueError(f"Unknown enum {f.enum} in {name}.{f.name}")
            used = [f.bit, f.bit + f.width - 1] + [b for b in (f.present_bit, f.when_bit) if b is not None]
            if f.width < 1 or min(used) < 0 or max(used) >= bits or f.when_value not in (0, 1):
                raise ValueError(f"Bad field {name}.{f.name}")
            labels = tuple((int(k), v) for k, v in enums.get(f.enum, {}).items())
            out.append(Field(**{**raw, "labels": labels}))
    if (entry.get("kind") == "bits") != bool(out):
        raise ValueError(f"Bad definition for {name}: kind \"bits\" and layouts go together")
    if len({f.name for f in out}) != len(out):
        raise ValueError(f"Duplicate field name in {name}")
    return tuple(out)


def load_catalog(text: str | None = None) -> Catalog:
    if text is None:
        text = resources.files("obd2tool.data").joinpath("sae_j1979_service01.toml").read_text("utf-8")
    doc = tomllib.loads(text)
    by_pid: dict[int, list[PidDef]] = {}
    by_name: dict[str, PidDef] = {}
    for entry in doc["pid"]:
        entry = dict(entry)
        fields = _fields(entry, doc.get("layout", {}), doc.get("enum", {}))
        d = PidDef(**entry, fields=fields)
        if d.name in by_name:
            raise ValueError(f"Duplicate PID name {d.name}")
        if d.kind not in ("linear", "raw", "bits") or d.bytes not in (1, 2, 3, 4):
            raise ValueError(f"Bad definition for {d.name}")
        flags = [b for b in (d.present_bit, d.no_data_bit) if b is not None]
        if any(not 0 <= b <= 7 for b in flags) or len(set(flags)) != len(flags) or (d.signed and d.kind != "linear"):
            raise ValueError(f"Bad definition for {d.name}: flag bits are 0 to 7 of byte A; signed is for linear")
        by_name[d.name] = d
        by_pid.setdefault(d.pid, []).append(d)
    return Catalog(by_pid, by_name)
