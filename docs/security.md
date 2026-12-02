# Security and safety

## What may be sent to a car

Only what `src/obd2tool/safety.py` allows (ADR-0002, ADR-0008): OBD services 01, 02, 03, 06, 07, 09, 0A;
UDS 22, 19 (report sub-functions), 3E; KWP2000 1A, 18, 21, 3E over TP2.0, whose frames also pass
`tp20.check_frame`; and adapter commands that set session options in RAM or read the adapter. `ATM0` keeps
the protocol search from saving to the adapter. Refused requests never reach the adapter
(`tests/test_safety.py`).

Planned writes (ADR-0007, proposed) go only through a write guard that runs owner-approved plans. A plan's
format, digest and confirmation check are built (`plan.py`, ADR-0009, proposed); no capability is registered
and no runner exists, so no plan can be run. Each
restricted or prohibited operation, with its reason: [restricted-operations.md](restricted-operations.md).
How modules are reached, including the Ram gateway bypass cable: [access-methods.md](access-methods.md).
A connection method never widens what may be sent.

## Must-haves

- No writes without a new ADR and the owner's OK each time, engine off, change printed first.
- No emissions-control defeat; no immobilizer, key or security-access circumvention.
- Nothing active while the vehicle moves.

## Privacy

| Data | Where it goes |
|---|---|
| VIN | Printed by `info`; redacted in recordings (`--record`); never in fixtures (`tests/test_fixtures.py`) |
| Live logs | `~/.local/share/obd2tool/logs`, outside the repo; no location is recorded |
| Recordings | Wherever `--record` points; read by a person before going into `tests/fixtures/` |
| Module snapshots (`modules --save`) | Same place; may hold the module VIN (F190). `modules` and `did` print "(present, not shown)" for it; recordings redact it |
| ECU snapshots (`ecus --save`) | `~/.local/share/obd2tool/snapshots`; contain the VIN, calibration IDs and CVNs; not redacted (status F8) |

## Exposure

None: a local CLI, no network service. The adapter is reached over USB only.

## Known weaknesses

- The guard trusts that the ELM327 does what its datasheet says for allowed commands (a clone could
  misbehave).
- Recordings redact the VIN only; other identifiers (calibration IDs, CVNs, ECU serials in later
  manufacturer reads) need a person's review.
