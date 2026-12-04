# ADR-0027: Generated C tables for firmware, and OBD readings as `O` lines of the truck_computer log
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03: asked to build the next phases)

## Context
ADR-0026 puts live telemetry to the home server in scope (roadmap phase 11). The home server stores what a
truck_computer board uploads: its log file, text lines of the form `type,unix,uptime_ms,...`
(truck_computer docs/logging.md: `S`, `V`, `E`). The board will poll OBD-II PIDs over its own CAN
transceiver and has to (a) know the PID table and (b) put readings in that log. ADR-0004 kept the data
format simple so C tables could be generated; the generator did not exist (status F6).

## Options considered
| Option | For | Against |
|---|---|---|
| Hand-written C tables in the firmware | Nothing to build here | Two copies of the scaling that drift apart |
| Generated header from the data file, with the decoder in it (chosen) | One source; the header is compiled and compared with Python in the tests | The image needs a C compiler for the tests |
| Log decoded values (`name,value,unit`) | Readable without tools | Longer lines on 10 MB of flash; the board has to decode and format floats; a scaling fix cannot be applied to old logs |
| Log the raw answer per PID (chosen) | Short, lossless; the server decodes with the current data file | Needs `telemetry decode` to read |

## Decision
- **`obd2tool gen-c [--out FILE]`** (`cgen.py`) writes one self-contained header: `OBD2TOOL_PIDS[]` (pid,
  name, unit, start, bytes, kind, signed, the ADR-0023 flag bits, decimals, scale, offset as `double`),
  `OBD2TOOL_FIELDS[]` (the ADR-0017 bit fields; enum texts are left out), `obd2tool_decode()` and
  `obd2tool_field()` with the same rules as `PidDef.decode`, and the SHA-256 of the data file.
  C99, no dependencies. The firmware repo takes the generated file; it is not committed here.
- **The `O` line**: `O,unix,uptime_ms,ecu,pid,data`. `ecu` is the answering CAN id in hex, `pid` two hex
  digits (service 01), `data` the answer's bytes after the PID byte in hex, as sent. `unix` is empty until
  the clock is set, as on the other line types.
- **`log --format truck`** writes `O` lines to `logs/<time>-obd.csv` from a laptop; **`telemetry decode FILE`**
  decodes the `O` lines of any truck_computer log with the data file and skips the other line types.
- The dev image gains `gcc`: `tests/test_cgen.py` compiles the header with `-Wall -Wextra -Werror` and
  compares every entry, on fixed and random bytes, with the Python decoder.

## Consequences
- A data file change changes the header; the firmware regenerates it. The digest in the header says which
  data it was built from.
- The `O` line is defined here; the board writing it and the home server's logger and dashboard reading it
  are changes in `~/truck_computer`, made there.
- Only service 01 is covered. Manufacturer readings (UDS identifiers, VW measuring blocks) would need their
  own line type.
- A bit field's enum text is not available in C; the firmware reports numbers.
