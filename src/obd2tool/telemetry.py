"""OBD readings as lines of the truck_computer log (ADR-0027), and their decoding.

The home server's logger stores what a board uploads: text lines `type,unix,uptime_ms,...`
(truck_computer docs/logging.md: `S` samples, `V` crank trace, `E` events). This adds one line type:

    O,unix,uptime_ms,ecu,pid,data

- `unix`: UTC seconds, empty until the clock is set; `uptime_ms`: milliseconds since boot (or since the
  log started, on a laptop).
- `ecu`: the answering CAN id in hex (`7E8`, `18DAF110`); `pid`: two hex digits (service 01).
- `data`: the answer's bytes after the PID byte, hex, exactly as the ECU sent them.

The line carries the raw answer, so a board needs no decoding to log, and the server decodes with the
same data file as everything else (`decode_line`). The same PID from the same ECU decodes to several
values when the data file has several entries for it (ADR-0023).
"""

from dataclasses import dataclass

from obd2tool.pids import Catalog

LINE_TYPE = "O"


@dataclass(frozen=True)
class ObdLine:
    unix: int | None
    uptime_ms: int
    ecu: int
    pid: int
    data: bytes

    def text(self) -> str:
        unix = "" if self.unix is None else str(self.unix)
        width = 8 if self.ecu > 0x7FF else 3
        return f"{LINE_TYPE},{unix},{self.uptime_ms},{self.ecu:0{width}X},{self.pid:02X},{self.data.hex().upper()}"


def parse_line(line: str) -> ObdLine | None:
    """None for any other line type (`S`, `V`, `E`, a `#` header, an empty line). ValueError for an `O`
    line that is not well formed."""
    parts = line.strip().split(",")
    if parts[0] != LINE_TYPE:
        return None
    if len(parts) != 6:
        raise ValueError(f"Bad O line (6 fields expected): {line.strip()!r}")
    _, unix, uptime, ecu, pid, data = parts
    try:
        out = ObdLine(int(unix) if unix else None, int(uptime), int(ecu, 16), int(pid, 16), bytes.fromhex(data))
    except ValueError:
        raise ValueError(f"Bad O line: {line.strip()!r}") from None
    if out.uptime_ms < 0 or not 0 <= out.pid <= 0xFF or len(pid) != 2 or out.ecu > 0x1FFFFFFF:
        raise ValueError(f"Bad O line: {line.strip()!r}")
    return out


def decode_line(line: ObdLine, catalog: Catalog) -> list[tuple[str, float | str | dict | None, str]]:
    """(name, value, unit) per data file entry of the line's PID; empty if the PID has no definition."""
    return [(d.name, d.decode(line.data), d.unit) for d in catalog.by_pid.get(line.pid, [])]


def decode_file(lines, catalog: Catalog):
    """Every O line of a log, decoded: yields (ObdLine, name, value, unit). Other lines are skipped."""
    for text in lines:
        line = parse_line(text)
        if line is not None:
            for name, value, unit in decode_line(line, catalog):
                yield line, name, value, unit
