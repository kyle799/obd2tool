# ADR-0017: Bit fields in the parameter data format
Date: 2026-12-02   Status: Accepted (the owner, 2026-12-02: asked to build it); amended by ADR-0023 (flags on entries)

## Context
ADR-0004 made parameter definitions data (`data/*.toml`) with one rule, `raw * scale + offset`, so that a
generator can emit C tables for the firmware. Parameters that are not linear were left raw until the
format grew (status finding F3). The first ones needed are the readiness monitors: service 01 PID 01
packs the MIL, a code count, the ignition type and up to eleven monitors (supported, complete) into four
bytes, and which monitors the bits mean depends on another bit. PID 41 has the same layout for the
current drive cycle and PID 03 is two small enumerations. After a `clear-codes` the monitors are what
tells the owner whether the car is ready for an emissions test again.

## Options considered
| Option | For | Against |
|---|---|---|
| Decode PID 01, 41 and 03 in Python (`obd.py`) | Least work | The meaning lives in code again; the firmware would need a second copy (against ADR-0004) |
| One `[[pid]]` entry per bit, with a `mask` | No new tables | Twenty-odd entries per PID that all show up in `pids`, `live` and logs; no way to say "only for compression ignition" or "only if supported" |
| A small expression language per field | Covers anything | A parser in Python and another in C; far more than the standard PIDs need |
| Fields with a bit position, a width, an optional enum table and two optional one-bit conditions (chosen) | Each field is a flat row of small integers; covers flags, counts, enums, "supported" bits and the spark/compression split | Conditions are limited to one bit each; something that depends on a multi-bit value needs a new ADR |

## Decision
- A third `kind`, `"bits"`, next to `linear` and `raw`. A `bits` entry has `layouts = ["NAME", ...]`
  instead of a scale. Existing entries are unchanged and stay valid.
- `[layout.NAME]` holds `fields`, a list. A layout can be used by several PIDs (PID 01 uses `mil` and
  `readiness`, PID 41 only `readiness`), so the monitor table exists once.
- The entry's `bytes` (1 to 4, from `start`) are read as one big-endian unsigned integer, the same as
  for `linear`. Bit 0 is its least significant bit: for four bytes A B C D, A7 is bit 31 and D0 is bit 0.
- A field has:

  | Key | Meaning |
  |---|---|
  | `name` | Unique within the PID |
  | `description` | For people |
  | `bit`, `width` | `value = (raw >> bit) & ((1 << width) - 1)`; `width` defaults to 1 |
  | `enum` | Name of an `[enum.NAME]` table (`number = "text"`). Without it the field is a plain number |
  | `present_bit` | The field exists only when this bit is 1 (a "supported" bit) |
  | `when_bit`, `when_value` | The field applies only when that bit equals `when_value` (0 or 1, default 1) |

- A number an enum table does not list is shown as the number. Bits no field names (reserved) are not
  shown; the raw bytes stay in the logs.
- A decoded `bits` parameter is a mapping of field name to enum text or number, for the fields that
  apply. `live` and freeze frames print it as `name value, name value`; `log` writes the mapping.
- The loader refuses a field outside the entry's bytes, an unknown layout or enum, a repeated field name,
  and `bits` without layouts or layouts without `bits`.
- Built with it: PID 01 (`monitor_status`), PID 41 (`monitor_status_drive_cycle`) and PID 03
  (`fuel_system_status`). The bit layout is SAE J1979's as tabulated in Wikipedia's "OBD-II PIDs"; the
  data file cites the sections.
- `obd.readiness()` reads PID 01 and takes every field whose enum is `monitor` as a monitor. `dtc` prints a
  readiness section per ECU, and `clear-codes` prints it after an OBD (service 04) clear. No new request:
  01 01 was already read by `dtc`.

## Consequences
- The C generator (still future work) needs three tables instead of one: parameters, fields
  (`bit`, `width`, `enum`, `present_bit`, `when_bit`, `when_value`, all small integers) and enum strings.
  A parameter points at its fields by index and count; layouts can be flattened when generating.
- `monitor_status` and `fuel_system_status` no longer decode to a hex string. A log written from now on
  holds a mapping in `value` for them; `raw` is unchanged.
- Not covered: values wider than 32 bits, fields that depend on a multi-bit value, bit fields mixed with
  scaling (a field is never scaled). PID 1C (`obd_standard`) is a one-byte enumeration that could now be
  tabulated; it stays raw until someone needs it. Service 06 is a different answer format and is still
  not decoded.
- Nothing here was checked on a car. PID 01 of the owner's vehicles has not been read with this decoding
  yet; the test values are synthetic.
- The sim answers 01 01 when a module is given `readiness` bytes, and sets every supported monitor to
  not complete on service 04. That is what the sim does, not a recorded behaviour of any vehicle.
