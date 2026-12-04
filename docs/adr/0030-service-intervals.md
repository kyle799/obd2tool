# ADR-0030: Service intervals: counters named in the vehicle profile, read with `service`, reset the way the row says
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03); amended by ADR-0031 (raw sends); Never list removed by ADR-0033

## Context
Servicing the vehicles is a goal of the project (ADR-0026), and resetting a service counter is RO-13 in
docs/restricted-operations.md: allowed with the owner's approval, only for service counters, never chassis
mileage, engine mileage or hours. The roadmap asked for an ADR before resets are built. The owner said
(2026-12-03) about the Ram: "I definitely want to see them. Would love to be able to reset them as it's part
of a goal of this project and servicing the vehicles."

No service counter's identifier or reset request is known for any of the cars (status F17, F31). On UDS
vehicles a counter is expected to be a data identifier in the engine computer or the instrument cluster,
and a reset to be either a write of that identifier or a routine; which, per vehicle, has to be read from
the car or a cited source.

## Options considered
| Option | For | Against |
|---|---|---|
| Leave it to `did`, `write-did` and `routine` by hand | Nothing to build | The owner has to remember identifiers and type the reset value each time; a typo writes something else |
| A new write capability `service-reset` in the guard | Its own approval | The guard's lists are fixed patterns: it would have to allow any identifier write and any routine, as wide as `coding` and `active-test` together |
| Rows in the vehicle profile; the reset uses the existing capability for what the row says (chosen) | No change to the guard's lists; the value written is fixed in a sourced row, not typed; old value saved, read back, logged, as every change | The approval prompt says `coding` or `active-test`, not "service reset" |

## Decision
- **`[[service_interval]]` in the vehicle profile** (and the local findings file, ADR-0022): `module`,
  `did`, `name`, and optionally `unit`, `scale`, `offset` (value = the identifier's bytes as a big-endian
  integer * scale + offset), `notes`, and at most one of `reset_write` (the bytes a reset writes to the
  identifier, hex) or `reset_routine` (the routine a reset starts). `source` and `verified` as on every row.
  UDS modules only.
- **`profile add-service NAME --tx ID DID NAME [--unit] [--scale] [--offset] [--reset-write HEX |
  --reset-routine RID]`** records one in the local findings file.
- **`service --vehicle NAME`** reads every counter of the profile and prints value, raw bytes, whether the
  row is verified and how it resets. Reads only.
- **`service-reset --vehicle NAME COUNTER`** does what the row says and nothing else:
  - `reset_write`: the write path of ADR-0014 under the `coding` approval: old value read, shown and
    logged, the row's value written, read back, an undo command printed.
  - `reset_routine`: an extended session and RoutineControl start (ADR-0015) under the `active-test`
    approval; the counter is read before and after.
  - No reset in the row: refused, nothing sent. A value of another length than the module holds, a module
    that wants security access, a moving vehicle: refused as for any change.
- The guard's lists do not change. RO-13's limits stand: a `[[service_interval]]` row is for a service
  counter only; chassis mileage, engine mileage and engine hours are X4 and never get a row.
- Finding a counter is done with what exists: `sweep --tx ID --dids LO-HI` before and after a reset made
  from the dash, then `compare` on the two files (docs/operations.md, "Service intervals").

## Consequences
- Seeing and resetting a counter become one command each once its row exists; until then the commands say
  what is missing.
- A reset can only write the value in the row. A wrong row writes a wrong value to a real module: rows
  start unverified, the command says so, and the first reset on a car is checked against the dash.
- VW/Audi modules that speak KWP2000 (service reset by adaptation channel, status F17) are not covered;
  that needs the KWP adaptation requests and its own ADR.
- On the Ram a reset is a change: the gateway drops it at the OBD port, so it needs the bypass cable or an
  authorized unlock (docs/access-methods.md). Reads work through the port.
- Counters that are not a single big-endian number (bit fields, several counters in one identifier) need
  the format to grow.
