# ADR-0029: Bus captures, bus message definitions and start conditions
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03: asked to build the next phases); Never list removed by ADR-0033

## Context
ADR-0026 puts here the knowledge for what happens beyond diagnostics: the normal traffic on a vehicle's CAN
buses, the messages that operate comfort features, and what a remote start depends on (roadmap phases 13
and 15). ADR-0026 said the format would be decided once the first capture exists. The owner asked
(2026-12-03) to build the next phases now, so the format is decided on synthetic data and may be amended
after the first real capture.

No fact about any car's bus traffic is known (status F28). Everything built here is the tooling and the
format, with one packaged file that is made up and says so.

## Decision
- **Captures are candump log files** (`(seconds) interface ID#DATA`, the SocketCAN tools' `-L` format).
  `bus record` writes one from a CAN interface opened listen-only; `buscap.record` has no way to send.
  Captures go to `$OBD2TOOL_DATA_DIR/captures`, never the repo: a bus can carry the VIN.
- **Study tools, offline:** `bus summary` (per id: count, period, length, which bits ever changed) and
  `bus diff BEFORE AFTER` (ids, byte values and changing bits that only the second capture has).
- **Definitions are data**, one TOML file per vehicle in `src/obd2tool/data/bus/NAME.toml`, or any path
  given to `--defs` (findings stay local first, as in ADR-0022). Every row has `source` and `verified`:
  - `[[message]]` id, name, bus, length, period_ms, and `[[message.signal]]` name, start, width,
    byte_order (`little` default, `big`), signed, scale, offset, unit, values (raw number = text).
    Little-endian: `start` is the least significant bit in the frame as a little-endian integer.
    Big-endian: `start` is the most significant bit, counted from the top of byte 0.
  - `[[command]]` name, feature (windows, lighting, climate, locks, start, other), id, data, repeat_ms,
    and `sets`: the signal values the command is expected to lead to.
  - `[[start_condition]]` signal with `equals`, `min` or `max`, and why.
- **`bus decode`** prints signal values of a capture; **`bus start-check`** checks the start conditions
  against the last values in a capture and exits 0 only if every one holds. A signal that is missing, a
  value of the wrong kind, or a file with no conditions is "not ready". It reports how many conditions are
  unverified.
- **Nothing here sends a bus message.** Commands are data, checked by the loader and exercised against
  `busmsg.SimBody`, a made-up body controller that applies a command's `sets`. Operating a feature or
  starting an engine is done by the truck_computer board from these rows (ADR-0026).
- The packaged file `sim-practice.toml` is synthetic: it models no vehicle.

## Consequences
- The capture and definitions workflow can be practised and tested today (`--sim --can sim bus record`).
- The start check is a reading of conditions, not a start sequence. The sequence (ignition, immobilizer,
  crank, run time, shutdown) is the board's, in `~/truck_computer` (its ADR-0016 for the Q7).
- A start check on unverified rows proves nothing about a car; the output says so.
- Commands in a public repo are frames that move things on a real car once verified. They are comfort and
  status messages; anything touching the Never list (immobilizer or key circumvention, emissions) stays
  out, as everywhere else.
- No DBC import or export, no CAN FD, no multiplexed signals, no C tables for bus signals yet.
- If the first real captures show the format is wrong (multiplexing, counters, checksums), a new ADR
  amends it.
