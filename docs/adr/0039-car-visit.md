# ADR-0039: One-command car visit: `visit --vehicle NAME`, one dated folder per visit
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03: chose "One-command car visit")

## Context
Each visit to a car so far has been a list of commands typed at the car: `ecus --save`, `modules`, `dtc`,
`module-dtc` per module, `obd-tests`, `blocks`, `did`, `service`, `sweep` and `backup` per module, then
`compare` against the files of the last visit, by hand. The files land in `snapshots/` and `backups/` of
the data directory, mixed with every other run, and nothing says which belong to one visit. Time at the car
is short; the owner chose on 2026-12-03 that a visit should be one command, driven by the vehicle profile,
so that being at the car is just plugging in.

`baseline` (2026-12-02) does part of this for a first visit, without a profile: generic reads and a module
scan by range.

## Options considered
1. A shell script or Makefile target calling the commands in turn. No per-module plan from the profile, a
   failure stops it or is lost, and the files stay scattered.
2. Extend `baseline`. It is the profile-less first look and registers snapshots in the provenance
   register; growing it into the profile-driven visit would change what an accepted command does.
3. A new command, `visit`, that reads the plan from the profile, runs the existing reads, and keeps one
   folder per visit with a summary. Chosen.

## Decision
- `visit --vehicle NAME` runs these steps in this order, each a read the allowlists already have:
  `ecus`, `modules`, `dtc` (generic codes, MIL, freeze frame 0, readiness), `freeze-frame` (the command of
  that name once it exists; skipped with the reason until then), `module-dtc` per module, `obd-tests`,
  `identifiers` (the profile's `[[identifier]]` rows), `blocks` (the groups the profile's `[[block_field]]`
  and `[[regen]]` rows name), `service` (`[[service_interval]]`), `sweep` per marked module, `backup` per
  module. Modules are the profile's `uds` and `kwp-tp20` `[[module]]` rows; `modules` also scans the OBD
  ids 7E0-7E7. A module that does not answer `modules` is skipped in the per-module steps.
- Reads only. Nothing in `visit.py` takes a `Grant` or asks for an approval; the tests run a full visit with
  the guard functions wrapped and fail if any request carries a grant, any approval is asked, or any
  request is not a read.
- Two optional keys on a `[[module]]` row (a profile format change, ADR-0019): `sweep`, the range `visit`
  sweeps (measuring block groups, decimal `LO-HI` within 0-255, on a `kwp-tp20` module; identifiers, hex
  `LO-HI`, on a `uds` module), and `backup_dids`, identifier ranges, hex, comma-separated, that the backup
  reads besides F180-F19F. `--sweep` sweeps every module, with the row's range or the `sweep` defaults.
  `profile check` validates both.
- One folder per visit: `$OBD2TOOL_DATA_DIR/visits/YYYY-MM-DDTHHMMSS-NAME/` (`-2`, `-3`... if taken;
  under `sim/` in practice mode). Commands that already save (`ecus --save`, `obd-tests --save`, `sweep`,
  `backup`, `freeze-frame`) run unchanged and their file is moved into the folder in its own format, the
  time prefix dropped: `ecus.json`, `obd-tests.json`, `sweep-TARGET.json`, `backup-TARGET.json`. The other
  steps write `modules.json` (kind `module-scan`, as `modules --save`), `dtc.json` (kind `obd-codes`),
  `module-dtc.json` (`module-codes`), `identifiers.json` (`profile-identifiers`), `blocks.json`
  (`profile-blocks`) and `service.json` (`service-counters`).
- `summary.json` (kind `visit`, version 1), rewritten after every step: vehicle, folder, start and end,
  practice or not, the link, each step with its module, `ok`/`failed`/`skipped`, the reason and its files,
  the modules answering (and those answering that the profile does not list), the codes found, the
  previous visit and what changed since it. No VIN.
- What changed: against the latest earlier visit of the same profile (by its summary's start time):
  `snapshots.compare` on `ecus.json` and `modules.json` and on sweeps of the same module, `backup.compare`
  on backups of the same module, and new, gone or changed codes, service 06 verdicts and service counter
  values. Measuring block values in sweeps are live data: they are counted, not listed.
- A step that fails is recorded with its error and the visit goes on; the exit code is 2 if any step
  failed. Ctrl-C ends the visit: the step is recorded as interrupted, the rest as skipped, the summary is
  written, the exit code is 0. `--only` and `--skip` take step names; `--list` prints the plan from the
  profile without opening the adapter.

## Consequences
- At the car: `make run ARGS="visit --vehicle NAME"`. The individual commands stay for troubleshooting and
  for what the profile does not describe yet.
- A visit is only as good as its profile: a vehicle whose modules are not recorded (the Q7 and the Q5 in
  the repo today; local findings fill this in, ADR-0022) gets the generic steps and the OBD-id scan only.
- The visit folder can hold the VIN (the ECU snapshot, backups): it stays under the data directory, outside
  the repo, like `snapshots/` and `backups/` (docs/security.md).
- `visit` does not add its snapshots to the provenance register; `provenance add` takes `ecus.json` and
  `modules.json` from the folder as before.
- New file kinds (`obd-codes`, `module-codes`, `profile-identifiers`, `profile-blocks`,
  `service-counters`, `visit`) are read by `visit` only; `compare` does not take them.
