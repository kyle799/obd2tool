"""Bus message definitions (ADR-0029): what the normal traffic on a vehicle's CAN buses means, as data.

One TOML file per vehicle in `data/bus/NAME.toml` (or any path given). Three kinds of row, each with a
`source` and `verified`, under the docs/vehicles.md rule:

  [[message]]          a frame some module sends: id, name, bus, length, sender (and sender_inferred), and
                       its signals
    [[message.signal]] name, start, width, byte_order, signed, scale, offset, unit, values, receivers
  [[command]]          a frame that operates something (a window, a lamp, the climate control): id, data,
                       repeat_ms, feature, and `sets`: the signal values it is expected to lead to
  [[start_condition]]  a signal value a remote start depends on (gear in park, hood closed, ...)

Bit numbering of a signal:
  byte_order "little" (default): the frame is one little-endian integer; `start` is the signal's least
                       significant bit (byte 0 bit 0 is 0, byte 1 bit 0 is 8).
  byte_order "big":    the frame is one big-endian integer; `start` is the signal's most significant bit
                       counted from the top (byte 0 bit 7 is 0, byte 0 bit 0 is 7, byte 1 bit 7 is 8).
Value = raw * scale + offset, or the text in `values` for that raw number.

Senders and receivers (ADR-0046), both optional: `sender` is the module that transmits the message,
`sender_inferred = true` when it was worked out from the message name rather than stated by the source;
`receivers` lists the modules that read a signal. `deps` answers what a module sends, what it receives from
whom, and what it loses when other modules are gone.

This module only decodes, encodes and checks. Nothing here sends a frame: operating a feature over the
bus is the truck_computer board's job (ADR-0026), from these same rows.
"""

import tomllib
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from obd2tool.errors import Obd2ToolError
from obd2tool.isotp import Frame

FEATURES = ("windows", "lighting", "climate", "locks", "start", "other")


class BadDefinition(Obd2ToolError):
    pass


@dataclass(frozen=True)
class Signal:
    name: str
    start: int
    width: int
    byte_order: str = "little"
    signed: bool = False
    scale: float = 1.0
    offset: float = 0.0
    unit: str = ""
    description: str = ""
    values: tuple = ()             # ((raw, text), ...)
    receivers: tuple = ()          # module names that read it (ADR-0046)

    def raw(self, data: bytes) -> int | None:
        """None when the frame is too short to hold the signal."""
        bits = len(data) * 8
        if self.start + self.width > bits:
            return None
        if self.byte_order == "little":
            v = (int.from_bytes(data, "little") >> self.start) & ((1 << self.width) - 1)
        else:
            v = (int.from_bytes(data, "big") >> (bits - self.start - self.width)) & ((1 << self.width) - 1)
        if self.signed and v >> (self.width - 1):
            v -= 1 << self.width
        return v

    def value(self, raw: int) -> float | int | str:
        text = dict(self.values).get(raw)
        if text is not None:
            return text
        v = raw * self.scale + self.offset
        return int(v) if self.scale == 1 and float(self.offset).is_integer() else v

    def to_raw(self, value) -> int:
        """The raw number for a value: a text of `values`, or a number."""
        for raw, text in self.values:
            if text == value:
                return raw
        if isinstance(value, str):
            raise BadDefinition(f"{self.name}: no value named {value!r}")
        raw = round((value - self.offset) / self.scale)
        lo, hi = (-(1 << (self.width - 1)), (1 << (self.width - 1)) - 1) if self.signed else (0, (1 << self.width) - 1)
        if not lo <= raw <= hi:
            raise BadDefinition(f"{self.name}: {value} does not fit in {self.width} bits")
        return raw

    def insert(self, data: bytearray, raw: int) -> None:
        bits, mask = len(data) * 8, (1 << self.width) - 1
        order = "little" if self.byte_order == "little" else "big"
        shift = self.start if order == "little" else bits - self.start - self.width
        whole = int.from_bytes(data, order)
        whole = (whole & ~(mask << shift)) | ((raw & mask) << shift)
        data[:] = whole.to_bytes(len(data), order)


@dataclass(frozen=True)
class Message:
    id: int
    name: str
    length: int
    signals: tuple
    bus: str = ""
    period_ms: int | None = None
    source: str = ""
    verified: bool = False
    sender: str = ""               # the module that transmits it, "" unknown (ADR-0046)
    sender_inferred: bool = False  # True: from the message name, not stated by the source

    def receivers(self) -> tuple:
        """Every module any of its signals names as a receiver, in order of first mention."""
        out: list = []
        for s in self.signals:
            out += [r for r in s.receivers if r not in out]
        return tuple(out)

    def decode(self, data: bytes) -> dict:
        out = {}
        for s in self.signals:
            raw = s.raw(data)
            if raw is not None:
                out[s.name] = s.value(raw)
        return out

    def encode(self, values: dict) -> bytes:
        data = bytearray(self.length)
        for s in self.signals:
            if s.name in values:
                s.insert(data, s.to_raw(values[s.name]))
        return bytes(data)


@dataclass(frozen=True)
class Command:
    name: str
    id: int
    data: bytes
    feature: str
    repeat_ms: int | None = None
    sets: tuple = ()               # ((signal name, value), ...)
    description: str = ""
    source: str = ""
    verified: bool = False


@dataclass(frozen=True)
class StartCondition:
    signal: str
    equals: object = None
    min: float | None = None
    max: float | None = None
    why: str = ""
    source: str = ""
    verified: bool = False

    def wanted(self) -> str:
        parts = [] if self.equals is None else [f"= {self.equals}"]
        parts += [f">= {self.min}"] if self.min is not None else []
        parts += [f"<= {self.max}"] if self.max is not None else []
        return " and ".join(parts)

    def ok(self, value) -> bool:
        """A missing value, or one of the wrong kind, is never OK."""
        if value is None:
            return False
        if self.equals is not None and value != self.equals:
            return False
        if self.min is not None or self.max is not None:
            if isinstance(value, (str, bool)) or not isinstance(value, (int, float)):
                return False
            if self.min is not None and value < self.min or self.max is not None and value > self.max:
                return False
        return True


@dataclass(frozen=True)
class BusDefs:
    vehicle: str
    source: str
    messages: tuple
    commands: tuple
    start_conditions: tuple
    by_id: dict = field(default_factory=dict, compare=False)

    def signal(self, name: str) -> tuple[Message, Signal] | None:
        for m in self.messages:
            for s in m.signals:
                if s.name == name:
                    return m, s
        return None

    def decode(self, can_id: int, data: bytes) -> dict:
        m = self.by_id.get(can_id)
        return m.decode(data) if m else {}

    def latest(self, frames) -> dict:
        """The last decoded value of every signal seen in `frames` (anything with can_id and data)."""
        out: dict = {}
        for f in frames:
            out.update(self.decode(f.can_id, f.data))
        return out

    def start_check(self, values: dict) -> list[tuple[StartCondition, object, bool]]:
        """Each start condition with the value it was checked against and whether it holds. With no
        conditions defined the answer is empty, which `start_ready` treats as not ready."""
        return [(c, values.get(c.signal), c.ok(values.get(c.signal))) for c in self.start_conditions]

    def start_ready(self, values: dict) -> bool:
        checks = self.start_check(values)
        return bool(checks) and all(ok for _, _, ok in checks)


def _need(row: dict, where: str, **kinds) -> None:
    for key, kind in kinds.items():
        if key not in row or not isinstance(row[key], kind) or isinstance(row[key], bool) and kind is not bool:
            raise BadDefinition(f"{where}: `{key}` is missing or not {getattr(kind, '__name__', kind)}")


def _provenance(row: dict, where: str) -> dict:
    _need(row, where, source=str, verified=bool)
    if not row["source"].strip():
        raise BadDefinition(f"{where}: `source` is empty")
    return {"source": row["source"], "verified": row["verified"]}


def _only(row: dict, where: str, allowed: set) -> None:
    extra = set(row) - allowed
    if extra:
        raise BadDefinition(f"{where}: unknown key {sorted(extra)[0]!r}")


def parse(text: str, where: str = "bus definitions") -> BusDefs:
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise BadDefinition(f"{where}: {e}") from None
    _only(doc, where, {"vehicle", "source", "message", "command", "start_condition"})
    _need(doc, where, vehicle=str, source=str)
    messages, names, signal_names = [], set(), {}
    for row in doc.get("message", []):
        _need(row, f"{where}: message", id=int, name=str, length=int)
        w = f"{where}: message {row['name']}"
        _only(row, w, {"id", "name", "length", "bus", "period_ms", "sender", "sender_inferred", "source",
                       "verified", "signal"})
        if not isinstance(row.get("sender", ""), str) or not isinstance(row.get("sender_inferred", False), bool) \
                or row.get("sender_inferred") and not row.get("sender"):
            raise BadDefinition(f"{w}: `sender` is not text, or `sender_inferred` without a sender")
        if not 0 <= row["id"] <= 0x1FFFFFFF or not 1 <= row["length"] <= 8 or row["name"] in names:
            raise BadDefinition(f"{w}: bad id or length, or the name is used twice")
        names.add(row["name"])
        signals = []
        for sig in row.get("signal", []):
            _need(sig, f"{w}: signal", name=str, start=int, width=int)
            ws = f"{w}.{sig['name']}"
            _only(sig, ws, {"name", "start", "width", "byte_order", "signed", "scale", "offset", "unit",
                            "description", "values", "receivers"})
            sig = dict(sig)
            receivers = sig.pop("receivers", [])
            if not isinstance(receivers, list) or not all(isinstance(r, str) and r for r in receivers):
                raise BadDefinition(f"{ws}: `receivers` is a list of module names")
            sig["receivers"] = tuple(receivers)
            values = sig.pop("values", {})
            try:
                sig["values"] = tuple(sorted((int(k), str(v)) for k, v in values.items()))
            except ValueError:
                raise BadDefinition(f"{ws}: `values` keys are raw numbers") from None
            s = Signal(**sig)
            if (s.byte_order not in ("little", "big") or s.width < 1 or s.start < 0 or s.scale == 0
                    or s.start + s.width > row["length"] * 8):
                raise BadDefinition(f"{ws}: does not fit the message, or bad byte_order or scale")
            if s.name in signal_names:
                raise BadDefinition(f"{ws}: signal name already used in {signal_names[s.name]}")
            signal_names[s.name] = row["name"]
            signals.append(s)
        messages.append(Message(row["id"], row["name"], row["length"], tuple(signals), row.get("bus", ""),
                                row.get("period_ms"), **_provenance(row, w), sender=row.get("sender", ""),
                                sender_inferred=row.get("sender_inferred", False)))
    if len({m.id for m in messages}) != len(messages):
        raise BadDefinition(f"{where}: two messages share an id")
    defs = BusDefs(doc["vehicle"], doc["source"], tuple(messages), (), (), {m.id: m for m in messages})

    def known(signal: str, value, w: str):
        found = defs.signal(signal)
        if found is None:
            raise BadDefinition(f"{w}: unknown signal {signal!r}")
        if isinstance(value, str):
            found[1].to_raw(value)
        return value

    commands = []
    for row in doc.get("command", []):
        _need(row, f"{where}: command", name=str, id=int, data=str, feature=str)
        w = f"{where}: command {row['name']}"
        _only(row, w, {"name", "id", "data", "feature", "repeat_ms", "sets", "description", "source", "verified"})
        try:
            data = bytes.fromhex(row["data"])
        except ValueError:
            raise BadDefinition(f"{w}: `data` is not hex") from None
        if not 1 <= len(data) <= 8 or row["feature"] not in FEATURES or not 0 <= row["id"] <= 0x1FFFFFFF:
            raise BadDefinition(f"{w}: bad id, data length, or feature (one of {', '.join(FEATURES)})")
        sets = tuple((k, known(k, v, w)) for k, v in row.get("sets", {}).items())
        commands.append(Command(row["name"], row["id"], data, row["feature"], row.get("repeat_ms"), sets,
                                row.get("description", ""), **_provenance(row, w)))
    if len({c.name for c in commands}) != len(commands):
        raise BadDefinition(f"{where}: two commands share a name")
    conditions = []
    for row in doc.get("start_condition", []):
        _need(row, f"{where}: start_condition", signal=str)
        w = f"{where}: start_condition {row['signal']}"
        _only(row, w, {"signal", "equals", "min", "max", "why", "source", "verified"})
        if not {"equals", "min", "max"} & set(row):
            raise BadDefinition(f"{w}: needs `equals`, `min` or `max`")
        known(row["signal"], row.get("equals"), w)
        conditions.append(StartCondition(row["signal"], row.get("equals"), row.get("min"), row.get("max"),
                                         row.get("why", ""), **_provenance(row, w)))
    return BusDefs(defs.vehicle, defs.source, defs.messages, tuple(commands), tuple(conditions), defs.by_id)


def names() -> list[str]:
    return sorted(p.name[:-5] for p in resources.files("obd2tool.data").joinpath("bus").iterdir()
                  if p.name.endswith(".toml"))


def load(name_or_path: str) -> BusDefs:
    """A packaged file by name (`sim-practice`), or a path to a file kept elsewhere (local findings)."""
    path = Path(name_or_path)
    if path.suffix == ".toml" or path.exists():
        try:
            return parse(path.read_text("utf-8"), str(path))
        except OSError as e:
            raise BadDefinition(f"{path}: {e}") from None
    if name_or_path not in names():
        raise BadDefinition(f"No bus definitions named {name_or_path!r} (have: {', '.join(names()) or 'none'})")
    text = resources.files("obd2tool.data").joinpath("bus", f"{name_or_path}.toml").read_text("utf-8")
    return parse(text, name_or_path)


class SimBody:
    """A made-up body controller for the simulator's bus (canbus.SimBus `nodes`), driven entirely by a
    definitions file: it holds a value per signal, broadcasts its messages, and when a frame equal to a
    `[[command]]` arrives it applies that command's `sets` and sends the affected messages again."""

    def __init__(self, defs: BusDefs, state: dict | None = None):
        self.defs = defs
        self.state = {s.name: s.value(0) for m in defs.messages for s in m.signals}
        self.state.update(state or {})
        self.seen: list[str] = []      # commands recognised, in order

    def frames(self) -> list[Frame]:
        return [Frame(m.id, m.encode(self.state)) for m in self.defs.messages]

    def on_frame(self, can_id: int, data: bytes) -> list[Frame]:
        out = []
        for c in self.defs.commands:
            if c.id == can_id and c.data == bytes(data):
                self.seen.append(c.name)
                self.state.update(dict(c.sets))
                touched = {self.defs.signal(k)[0].id for k, _ in c.sets}
                out += [f for f in self.frames() if f.can_id in touched]
        return out
