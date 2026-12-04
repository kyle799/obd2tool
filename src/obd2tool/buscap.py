"""Bus captures (ADR-0029): normal CAN traffic recorded to a file, and what can be learned from it offline.

The file format is the `candump -L` log line, which SocketCAN tools read and write:

    (1796256000.123456) can0 3C0#0011223344556677

Recording only receives (the bus is opened listen-only here; `record` has no way to send). Captures can
hold a VIN and whatever else the car broadcasts, so they live under `$OBD2TOOL_DATA_DIR/captures`, never
in the repo.

`summarize` and `diff` are the tools for finding what a message means: which ids exist and how often,
which bytes and bits ever change, and what appears in a second capture (button pressed) that was not in
the first (nothing touched).
"""

import re
import time
from dataclasses import dataclass, field

from obd2tool.canbus import CanBus

_LINE = re.compile(r"\((\d+(?:\.\d+)?)\)\s+(\S+)\s+([0-9A-Fa-f]{3}|[0-9A-Fa-f]{8})#([0-9A-Fa-f]*)$")


@dataclass(frozen=True)
class CapFrame:
    t: float
    channel: str
    can_id: int
    data: bytes

    def text(self) -> str:
        width = 8 if self.can_id > 0x7FF else 3
        return f"({self.t:.6f}) {self.channel} {self.can_id:0{width}X}#{self.data.hex().upper()}"


def parse(lines) -> list[CapFrame]:
    """The classic CAN data frames of a candump log. Comments, empty lines, remote frames (`#R`) and
    CAN FD frames (`##`) are skipped; anything else that is not a frame line is a ValueError."""
    out = []
    for n, line in enumerate(lines, 1):
        line = line.strip()
        if not line or line.startswith("#") or "##" in line or "#R" in line:
            continue
        m = _LINE.match(line)
        if not m or len(m.group(4)) % 2 or len(m.group(4)) > 16:
            raise ValueError(f"line {n}: not a candump log line: {line!r}")
        out.append(CapFrame(float(m.group(1)), m.group(2), int(m.group(3), 16), bytes.fromhex(m.group(4))))
    return out


def load(path) -> list[CapFrame]:
    with open(path, encoding="utf-8") as f:
        return parse(f)


def record(bus: CanBus, seconds: float, out, max_frames: int = 0, clock=time.time) -> int:
    """Write what arrives on `bus` to the open text file `out` for `seconds` (or `max_frames`). Receives
    only. Returns the number of frames written."""
    bus.listen_only = True
    end = time.monotonic() + seconds
    n = 0
    while (not max_frames or n < max_frames) and time.monotonic() < end:
        f = bus.recv(min(0.2, max(0.0, end - time.monotonic())))
        if f is None:
            if bus.simulated:
                break
            continue
        out.write(CapFrame(clock(), bus.name, f.can_id, f.data).text() + "\n")
        n += 1
    return n


def record_elm(link, seconds: float, out, clock=time.time) -> tuple[int, int]:
    """`record` through an ELM327's monitor mode (ADR-0048). Returns (frames written, times the adapter's
    buffer overflowed). Frames lost to an overflow are not in the file."""
    n = 0

    def write(frame) -> None:
        nonlocal n
        out.write(CapFrame(clock(), "elm", frame.can_id, frame.data).text() + "\n")
        n += 1

    stops = link.monitor(seconds, write)
    return n, stops


@dataclass
class IdStats:
    can_id: int
    count: int = 0
    first: float = 0.0
    last: float = 0.0
    lengths: set = field(default_factory=set)
    values: list = field(default_factory=list)     # per byte position: the set of values seen
    changed: list = field(default_factory=list)    # per byte position: mask of bits that ever differed
    _first_data: bytes = b""

    def add(self, f: CapFrame) -> None:
        if not self.count:
            self.first, self._first_data = f.t, f.data
        self.count, self.last = self.count + 1, f.t
        self.lengths.add(len(f.data))
        while len(self.values) < len(f.data):
            self.values.append(set())
            self.changed.append(0)
        for i, b in enumerate(f.data):
            self.values[i].add(b)
            if i < len(self._first_data):
                self.changed[i] |= b ^ self._first_data[i]

    @property
    def period_ms(self) -> float | None:
        return None if self.count < 2 else (self.last - self.first) * 1000 / (self.count - 1)

    def changing(self) -> str:
        """Per byte: `..` if it never changed, else the mask of bits that did."""
        return " ".join(f"{m:02X}" if m else ".." for m in self.changed)


def summarize(frames: list[CapFrame]) -> dict[int, IdStats]:
    out: dict[int, IdStats] = {}
    for f in frames:
        out.setdefault(f.can_id, IdStats(f.can_id)).add(f)
    return dict(sorted(out.items()))


@dataclass(frozen=True)
class IdDiff:
    can_id: int
    kind: str                       # "new" (only in the second), "gone" (only in the first), "changed"
    new_values: tuple = ()          # (byte position, sorted values seen only in the second capture)
    new_bits: tuple = ()            # (byte position, mask of bits that vary only in the second)


def diff(before: list[CapFrame], after: list[CapFrame]) -> list[IdDiff]:
    """What the second capture has that the first does not: ids, byte values, and bits that started to
    vary. Capture `before` with nothing touched and `after` while operating one thing."""
    a, b = summarize(before), summarize(after)
    out = [IdDiff(i, "gone") for i in a if i not in b]
    for can_id, sb in b.items():
        if can_id not in a:
            out.append(IdDiff(can_id, "new"))
            continue
        sa = a[can_id]
        values, bits = [], []
        for pos, seen in enumerate(sb.values):
            old = sa.values[pos] if pos < len(sa.values) else set()
            if seen - old:
                values.append((pos, tuple(sorted(seen - old))))
            mask = sb.changed[pos] & ~(sa.changed[pos] if pos < len(sa.changed) else 0)
            if mask:
                bits.append((pos, mask))
        if values or bits:
            out.append(IdDiff(can_id, "changed", tuple(values), tuple(bits)))
    return sorted(out, key=lambda d: d.can_id)
