# ADR-0018: The local provenance register
Date: 2026-12-02   Status: Accepted (the owner, 2026-12-02: asked to build it)

## Context
ADR-0007 section 4 relies on a local provenance register: for each module, what it is, when it was first
seen, its software and calibration identifiers, whether the VIN it reports is the vehicle's, where it came
from (original, replacement, donor, unknown) and the evidence. Until now the only pieces were the snapshots
(`ecus --save`, `modules --save`) and `compare`, which shows the difference between two of them and keeps
nothing. Roadmap phase 1 asks for the register itself. The snapshots hold VINs; the repo is public and the
register should be safe to print.

## Decision
- `src/obd2tool/provenance.py`, offline: it reads snapshot files and never opens an adapter. Nothing in it
  goes through `safety.py` because nothing is sent.
- The register is one file, `$OBD2TOOL_DATA_DIR/provenance.json`, outside the repo, next to
  `approvals.json`.
- A vehicle is keyed by `approvals.vehicle_key` (a SHA-256 prefix) of the VIN most entries of the snapshot
  report, the same key approvals and run logs use, plus an optional label the owner gives (`--label q7`).
  A snapshot with no VIN, or with a tie, is attached by label; a vehicle first known only by label takes
  its hash key with the first snapshot that has a VIN.
- No VIN is stored or printed. Per module the register keeps `match`, `mismatch` or `not reported` and the
  hash of the VIN it reported. An identifier value that contains a VIN of the snapshot is replaced by a
  marker.
- Per module (keyed by the id the snapshot gives: `7E8` from `ecus`, `7E0/7E8` or `tp20 01` from
  `modules`) the file keeps one observation per snapshot (the `taken` date, the identifiers, the VIN
  hash). First seen, last seen, the current identifiers and the dated history of changes are worked out
  from the observations in date order on every ingest. So the same snapshot twice changes nothing and an
  older snapshot added later lands in its place. Dates are compared as times, not text.
- Identifiers are whatever the snapshot holds for the module, except its id, `vin`, `kind` and `error`.
  A value missing in one snapshot (a read that failed) is not a change; a change is two different values.
- Origin is `original`, `replacement`, `donor` or `unknown`. It starts `unknown` and only the owner sets it
  (`provenance set-origin`); ingesting never changes it, a VIN mismatch included: that is a flag to look
  into, not a finding. Setting it adds a dated note; `provenance note` adds free-text evidence notes.
- CLI, offline like `compare`: `provenance add SNAPSHOT... [--label NAME]`, `provenance show [--label
  NAME]`, `provenance set-origin --label NAME MODULE_ID ORIGIN [--note TEXT]`, `provenance note --label
  NAME MODULE_ID TEXT`. Unreadable input exits 2 and saves nothing. `make provenance ARGS="..."` runs it
  with the data directory mounted.

## Consequences
- Mileage and hours (authoritative chassis mileage, engine hours, since-rebuild figures, service counters;
  ADR-0007 section 4) are not part of this: the register holds no readings. They need their own decision.
- Nothing reads the register yet. No write or initialization checks a module's origin against it; that
  comes with the operations that need it.
- The same physical ECU appears under two ids when both `ecus` and `modules` snapshots are added (`7E8`
  and `7E0/7E8`): they are not merged, because the pairing is not certain on every vehicle. Origin and
  notes are set per id.
- A VIN hash is not secret against someone who can guess the VIN (the space is small). The file stays
  outside the repo like the snapshots; it also holds serial numbers and the owner's notes.
- The file grows by one small record per module per snapshot. A module that stops answering is seen only
  by its last-seen date: scans cover different ranges, so absence from one snapshot is not recorded as
  removal.
- `snapshots.py` and `compare` are unchanged. Tests: `tests/test_provenance.py`, synthetic data only.
