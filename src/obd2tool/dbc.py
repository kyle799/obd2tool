"""DBC import (ADR-0037): message and signal definitions from a DBC file into the bus definitions format
of busmsg (ADR-0029).

What is read: `BO_` (messages), `SG_` (signals), `VAL_` (value tables), `CM_ SG_` (signal comments, as the
description), `BA_ "GenMsgCycleTime"` (period) and `SIG_VALTYPE_` (float signals). Everything else in a
DBC (nodes, attributes, environment variables) is ignored. Nothing here sends a frame.

Mapping, per signal:
  name        MESSAGE.SIGNAL: DBC signal names repeat across messages (COUNTER, CHECKSUM), busmsg needs
              them unique in a file
  byte order  `@1` little-endian (Intel): `start` is the least significant bit, the same numbering as busmsg.
              `@0` big-endian (Motorola): the DBC start bit is the most significant bit, numbered
              byte * 8 + bit with bit 0 the least significant bit of that byte (opendbc's dbc/README.md:
              "7|8@0+" is the whole first byte). busmsg counts from the top of byte 0, so
              start = byte * 8 + (7 - bit).
  sign        `+` unsigned, `-` signed (two's complement)
  scale, offset, unit, value table: as they are. The [min|max] range is not kept: busmsg has no field
              for it, and in opendbc it is often a placeholder ([0|1] on a 11-bit torque).
Skipped, each with its reason in the file header: multiplexed signals (`m0`, `m1`, ...; the multiplexor
`M` itself is kept), float signals, signals that do not fit their message, messages longer than 8 bytes
(CAN FD). Commands and start conditions are never made from a DBC.
"""

import re
from dataclasses import dataclass, field

from obd2tool import busmsg
from obd2tool.errors import Obd2ToolError


class DbcError(Obd2ToolError):
    pass


@dataclass
class DbcSignal:
    name: str
    start: int                  # as written in the DBC
    width: int
    little: bool
    signed: bool
    scale: float
    offset: float
    minimum: float
    maximum: float
    unit: str
    mux: str = ""               # "" plain, "M" the multiplexor (some files write "m"), "m3" carried when it is 3
    values: list = field(default_factory=list)      # [(raw, text), ...]
    comment: str = ""
    float_type: bool = False

    def busmsg_start(self) -> int:
        """The start bit in busmsg's numbering (see the module docstring)."""
        return self.start if self.little else 8 * (self.start // 8) + 7 - self.start % 8


@dataclass
class DbcMessage:
    id: int
    name: str
    length: int
    extended: bool
    signals: list = field(default_factory=list)
    period_ms: int | None = None


@dataclass
class Dbc:
    messages: list


_BO = re.compile(r"^BO_\s+(\d+)\s+(\w+)\s*:\s*(\d+)\s+(\S+)")
_SG = re.compile(r'^SG_\s+(\w+)\s+(M|m\d+M?|m)?\s*:\s*(\d+)\|(\d+)@([01])([+-])\s*\(\s*([^,\s]+)\s*,\s*([^)\s]+)\s*\)'
                 r'\s*\[\s*([^|\s]*)\s*\|\s*([^\]\s]*)\s*\]\s*"([^"]*)"')
_VAL = re.compile(r"^VAL_\s+(\d+)\s+(\w+)\s+(.*)$")
_PAIR = re.compile(r'(-?\d+)\s+"([^"]*)"')
_CM_SG = re.compile(r'CM_\s+SG_\s+(\d+)\s+(\w+)\s+"((?:[^"\\]|\\.)*)"\s*;', re.S)
_CYCLE = re.compile(r'^BA_\s+"GenMsgCycleTime"\s+BO_\s+(\d+)\s+(\d+)\s*;', re.M)
_VALTYPE = re.compile(r"^SIG_VALTYPE_\s+(\d+)\s+(\w+)\s*:?\s*([12])\s*;", re.M)


def _num(text: str, where: str) -> float:
    try:
        return float(text)
    except ValueError:
        raise DbcError(f"{where}: {text!r} is not a number") from None


def parse(text: str, where: str = "DBC") -> Dbc:
    """The messages and signals of a DBC file. DBC ids keep bit 31 for 'extended'; it is taken off."""
    by_id: dict[int, DbcMessage] = {}
    current = None
    for n, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if s.startswith("BO_ "):
            m = _BO.match(s)
            if not m:
                raise DbcError(f"{where} line {n}: not a BO_ line")
            raw_id = int(m[1])
            current = DbcMessage(raw_id & 0x1FFFFFFF, m[2], int(m[3]), bool(raw_id & 0x80000000))
            if raw_id in by_id:
                raise DbcError(f"{where} line {n}: message id {raw_id} defined twice")
            by_id[raw_id] = current
        elif s.startswith("SG_ "):
            m = _SG.match(s)
            if not m or current is None:
                raise DbcError(f"{where} line {n}: not an SG_ line, or one outside a message")
            w = f"{where} line {n}"
            current.signals.append(DbcSignal(
                m[1], int(m[3]), int(m[4]), m[5] == "1", m[6] == "-", _num(m[7], w), _num(m[8], w),
                _num(m[9] or "0", w), _num(m[10] or "0", w), m[11], "M" if m[2] == "m" else m[2] or ""))
        elif not s:
            current = None
        elif s.startswith("VAL_ "):
            m = _VAL.match(s)
            msg = by_id.get(int(m[1])) if m else None
            sig = next((g for g in msg.signals if g.name == m[2]), None) if msg else None
            if sig is not None:
                seen = {r for r, _ in sig.values}
                for raw, label in _PAIR.findall(m[3]):
                    if int(raw) not in seen:
                        seen.add(int(raw))
                        sig.values.append((int(raw), label))
    for raw_id, name, comment in _CM_SG.findall(text):
        msg = by_id.get(int(raw_id))
        for sig in msg.signals if msg else ():
            if sig.name == name:
                sig.comment = " ".join(comment.replace('\\"', '"').split())
    for raw_id, cycle in _CYCLE.findall(text):
        if int(raw_id) in by_id and int(cycle) > 0:
            by_id[int(raw_id)].period_ms = int(cycle)
    for raw_id, name, _kind in _VALTYPE.findall(text):
        for sig in by_id[int(raw_id)].signals if int(raw_id) in by_id else ():
            if sig.name == name:
                sig.float_type = True
    return Dbc(list(by_id.values()))


def read(path) -> Dbc:
    data = open(path, "rb").read()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("cp1252")
    return parse(text, str(path))


# --- writing busmsg TOML ---
def _str(s: str) -> str:
    out = []
    for ch in s:
        if ch in '"\\':
            out.append("\\" + ch)
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append(f"\\u{ord(ch):04X}")
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


def _float(x: float) -> str:
    return repr(float(x))


def to_toml(dbc: Dbc, vehicle: str, source: str, bus: str = "", notes: tuple = ()) -> tuple[str, list[str]]:
    """The busmsg file for `dbc` and the list of what was skipped. Every row gets `source` and
    `verified = false`: an imported row is a published claim, not something read from the car."""
    skipped: list[str] = []
    body: list[str] = []
    n_messages = n_signals = 0
    for msg in sorted(dbc.messages, key=lambda m: m.id):
        if not 1 <= msg.length <= 8:
            skipped.append(f"{msg.name}: {msg.length} bytes (CAN FD or empty)")
            continue
        n_messages += 1
        body += ["", "[[message]]", f"id = 0x{msg.id:X}", f"name = {_str(msg.name)}"]
        if bus:
            body.append(f"bus = {_str(bus)}")
        body.append(f"length = {msg.length}")
        if msg.period_ms:
            body.append(f"period_ms = {msg.period_ms}")
        body += [f"source = {_str(source)}", "verified = false"]
        for sig in msg.signals:
            what = f"{msg.name}.{sig.name}"
            if sig.mux.startswith("m"):
                skipped.append(f"{what}: multiplexed ({sig.mux})")
                continue
            if sig.float_type:
                skipped.append(f"{what}: float signal")
                continue
            start = sig.busmsg_start()
            if sig.width < 1 or start + sig.width > msg.length * 8:
                skipped.append(f"{what}: does not fit the {msg.length}-byte message")
                continue
            if sig.scale == 0:
                skipped.append(f"{what}: scale 0")
                continue
            n_signals += 1
            body += ["", "  [[message.signal]]", f"  name = {_str(what)}"]
            desc = sig.comment
            if sig.mux == "M":
                desc = (desc + " " if desc else "") + "(multiplexor: selects the skipped multiplexed signals)"
            if desc:
                body.append(f"  description = {_str(desc)}")
            body += [f"  start = {start}", f"  width = {sig.width}"]
            if not sig.little:
                body.append('  byte_order = "big"')
            if sig.signed:
                body.append("  signed = true")
            if sig.scale != 1:
                body.append(f"  scale = {_float(sig.scale)}")
            if sig.offset != 0:
                body.append(f"  offset = {_float(sig.offset)}")
            if sig.unit:
                body.append(f"  unit = {_str(sig.unit)}")
            if sig.values:
                pairs = ", ".join(f'{_str(str(r)) if r < 0 else r} = {_str(t)}' for r, t in sorted(sig.values))
                body.append(f"  values = {{ {pairs} }}")
    head = [f"# {line}" if line else "#" for line in notes]
    head += [f"# Imported with `obd2tool bus import-dbc` (ADR-0037): {n_messages} messages, {n_signals} signals.",
             "# Every row is unverified: a published definition, not read from this vehicle. Re-import rather",
             "# than edit; findings from the car go in a local file first (ADR-0022)."]
    if skipped:
        head.append(f"# Skipped ({len(skipped)}):")
        head += [f"#   {s}" for s in skipped]
    text = "\n".join(head + ["", f"vehicle = {_str(vehicle)}", f"source = {_str(source)}"] + body) + "\n"
    busmsg.parse(text, vehicle)     # what is written must load
    return text, skipped
