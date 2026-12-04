# ADR-0034: Module configuration backup and restore
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03: asked to build it)

## Context
Configuration backup and restore is one of the owner's eight platform capabilities (ADR-0026) and roadmap
phase 7. Until now a module's identifiers could be read one at a time (`did`) or dumped for study
(`sweep`, ADR-0021), and written one at a time (`write-did`, ADR-0014), but nothing saved a module's
configuration as something to put back, and nothing compared a module with such a file.

What a configuration is differs per make and module and is not known for any of the owner's cars
(docs/vehicles.md). On UDS modules it is data identifiers: some in the ISO 14229-1 identification range,
most in ranges only the manufacturer documents. On VW/Audi TP2.0 modules that speak KWP2000 the short
coding is carried in the `1A 9B` identification answer; the write request for it is from one untested
source (docs/status.md, KWP2000 research, F17).

## Options considered
| Option | For | Against |
|---|---|---|
| Use `sweep` files as backups | No new file kind | A sweep counts refusals instead of keeping them per identifier, keeps measuring blocks (live values, not configuration) and is a study file, not something to write back |
| A backup that reads the same way as a sweep, its own file, restore through `write-did` (chosen) | One write path for coding, one approval, the same guard; files outside the repo like the snapshots | A second file kind next to the sweeps |
| Restore through `send` under `raw` | Writes anything, identification included | Every identifier written without the checks `write-did` makes (same length, read back); `raw` is the owner's hand tool (ADR-0031), not a command's route |
| Restore KWP coding too | The VW/Audi cars are the first ones | The write request is unverified (F17); a wrong guess writes coding to a module |

## Decision
- **`backup --tx ID [--rx ID] [--dids LO-HI]... [--vehicle NAME] [--extended] [--delay MS]`** (UDS): every
  identifier of F180-F19F, of each `--dids` range, and every identifier the vehicle profile lists for the
  module (`[[identifier]]` rows, ADR-0019, ADR-0022). Read with `22`, paced and stopped like a sweep
  (ADR-0021: 20 ms apart; Ctrl-C, three link errors in a row, or a module that went quiet end it and what
  was read is saved). Each answer is kept as raw hex with its text and why it was read; each refusal with
  its negative response code, except requestOutOfRange (the module does not have it), kept as ranges.
- **`backup --tp20 ADDR`** (VW/Audi): KWP2000 `1A 9B` (identification, holds the short coding), `1A 9A`
  and `31 B8 00 00` (ADR-0016), each kept raw or with its refusal, after `10 89` if the module refuses
  without a session. A module that refuses `1A 9B` with serviceNotSupported is read as UDS inside the
  channel (ADR-0025), as for `--tx`. Measuring blocks and trouble codes are live state, not configuration,
  and are not in a backup.
- **Reads only.** Every request is on the read allowlists already; `safety.py` is not changed.
- **The file:** `$OBD2TOOL_DATA_DIR/backups/YYYY-MM-DDTHHMMSS-backup-TARGET.json`, never written over;
  practice mode writes under `sim/`. Kind `module-backup`, version 1; `taken`, `adapter`, `target`,
  `protocol` (`uds`, `kwp2000-tp20`, `uds-in-tp20`), `tx`/`rx` or `address`, `vehicle_profile`,
  `identifiers` (`did`, `name`, `hex`, `text`, `vin`, `from`), `refused`, `not_present`, `no_answer`,
  `tried`, `link_errors`, `stopped`; for KWP `kwp` (per request) and `identification`.
- **The VIN.** A backup can hold it (F190). It stays outside the repo like the snapshots; the screen, the
  comparison and the restore never show a value the data file flags as a VIN, that contains the VIN the
  car reported, or that is shaped like one. The command says so when it saves.
- **`backup compare A B`** (also `compare A B`), offline: the module's identifiers or KWP answers that
  changed, appeared or disappeared, over the identifiers both backups tried. Backups of different modules
  are refused.
- **`restore FILE [--dry-run] [--force] [--extended] [--idle] [--parked] [--hours H]`**, UDS backups only:
  1. reads every identifier the backup holds a value for, now (reads only);
  2. shows the plan: identifiers to write (now and backup values), identifiers skipped and why, how many
     already match;
  3. compares the module's part, hardware and software numbers (F187, F188, F189, F191) with the backup's;
     if they differ, or the backup holds none, it is refused unless `--force`. The serial number is not
     compared: a replacement module of the same part is what a restore is for. This is an accident guard
     (ADR-0031), not a block;
  4. `--dry-run` stops here: nothing sent, no approval asked;
  5. otherwise the common change path: parked check, the `coding` approval, a run log; each differing
     identifier is written with `writes.write_did` (ADR-0014: same length, read back), its old value
     logged first; an undo command is printed per identifier written.
  - Identifiers `coding` does not take (F180-F19F: identification and the VIN, ADR-0014) and values of
    another length are listed as skipped, with the `send ... 2E...` command the owner can run under `raw`
    (ADR-0031).
  - A refused write is reported and the rest go on; securityAccessDenied (or authenticationRequired) stops
    the restore, as `write-did` sends no further request then (ADR-0014). Either way the exit code is 2
    and the identifiers not restored are named.
- **Not built:** restoring a KWP2000 module (the coding write request is unverified, F17) and a module
  that speaks UDS inside TP2.0 (that path carries reads; changes go through `send`, ADR-0025, ADR-0031).
  `restore` says so and names the `send` form.
- **Simulator:** the practice car's engine has one more made-up identifier (0620) that refuses a write
  with conditionsNotCorrect; `sim.UdsModule.refuse_write` gives any module such refusals.

## Consequences
- **Nothing is verified on a car.** Tested on the simulator over both links (`tests/test_backup.py`).
  Which identifiers hold a car's configuration is not known for any car; a backup of F180-F19F alone is an
  identity record, not a configuration. The ranges to give with `--dids` come from a sweep, the profile or
  a cited source (F32).
- **A restore writes what the backup holds, nothing more.** Whether a module accepts its own old values
  back (sessions, security access, values that depend on each other, write order) is per module and
  unknown. Restoring the identifiers one by one in identifier order may not suit a module that checks
  them as a set.
- **A backup is as complete as what was asked.** An identifier outside the ranges given is not in it; a
  refused identifier is kept with its code so a later backup with `--extended` or after security access
  can be compared.
- KWP coding restore and adaptation channels need the write requests from the car or a second source,
  then a new ADR.
