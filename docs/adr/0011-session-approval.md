# ADR-0011: Everyday changes are approved once per session; hashed plans are for programming only
Date: 2026-12-02   Status: Accepted (the owner, 2026-12-02); amends ADR-0002 and ADR-0007 section 3; amended by ADR-0013, ADR-0031 (raw sends), ADR-0036 (a driving regeneration may start while moving) and ADR-0043 (security access in a programming plan, through a key algorithm in keys.py)

## Context
ADR-0002 asked for the owner's explicit OK for every single change, and ADR-0007 section 3 for an immutable
plan, a digest and a fresh confirmation per run, for W1 and W2 alike. The owner (2026-12-02) finds that
too heavy for everyday work on the owner's own cars: clearing codes, coding, adaptations, active tests and
service resets. Asked how approval should work, the owner chose "confirm once per session", and chose to
decide security access per module.

## Options considered
1. **Keep a plan and typed confirmation for every change.** Rejected by the owner as too heavy for W1.
2. **Show each change and ask y/n every time.**
3. **Approve a capability on a vehicle once per session; show and log each change.** Chosen.

## Decision
- **W1 (clear codes, coding, adaptations, active tests, service resets):** the owner approves one
  *capability* on one *vehicle*; the approval holds for two hours (`--hours`, at most 12) or until
  `approvals --revoke`. Within it, each change is printed before it is sent and logged, but not asked again.
- **The approval comes from a person at a terminal.** With no terminal on stdin nothing is granted, so a
  script or an agent cannot approve on the owner's behalf. Grants are kept in
  `$OBD2TOOL_DATA_DIR/approvals.json`; the vehicle is a hash of its VIN.
- **Every W1 run still:** checks the vehicle is not moving (PID 0D) and the engine is off unless `--idle`
  (PID 0C); reads and saves what it is about to change; sends only requests on its capability's list;
  reads back; writes a run log under `$OBD2TOOL_DATA_DIR/runs/`. If no ECU reports speed (a bench ECU),
  the owner says so with `--parked`.
- **The guard stays one place.** `safety.py` holds `WRITE_CAPABILITIES`: per capability, the exact requests
  allowed per protocol. A request that is not a read passes only with a `Grant` for a capability that
  lists it. Adding a capability or a request to it is an ADR and a test, as for the read lists.
- **W2 (firmware and calibration programming)** keeps ADR-0007 section 3 in full: a hashed plan (ADR-0009)
  and a confirmation per run.
- **Security access (UDS/KWP `27`, login codes)** is decided per module: the vehicle profile names the
  module, the method and its source, and the owner OKs that entry. No general rule; nothing sends `27`
  until a module has such an entry and a capability that lists it.

## Consequences
- ADR-0002's "explicit OK each time" and ADR-0007's per-run confirmation no longer apply to W1.
- One approval covers many changes: a wrong value typed during an approved session is sent. The saved old
  value and the run log are the way back.
- Reads need no approval, as before.
- `approvals.py`, `writes.py`; tests in `tests/test_writes.py` (asked once, per vehicle, expiry, refusal,
  no terminal, grant covers only its requests, nothing reaches the adapter without one).
