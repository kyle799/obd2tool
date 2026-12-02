# Security and safety

## What may be sent to a car

Only what `src/obd2tool/safety.py` allows (ADR-0002): OBD services 01, 02, 03, 06, 07, 09, 0A, and adapter
commands that configure the session or read the adapter. Refused requests never reach the adapter
(`tests/test_safety.py`).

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

## Exposure

None: a local CLI, no network service. The adapter is reached over USB only.

## Known weaknesses

- The guard trusts that the ELM327 does what its datasheet says for allowed commands (a clone could
  misbehave).
- Recordings redact the VIN only; other identifiers (calibration IDs, CVNs, ECU serials in later
  manufacturer reads) need a person's review.
