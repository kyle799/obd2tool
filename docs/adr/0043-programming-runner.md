# ADR-0043: The UDS programming runner (`flash`), the firmware backup store (`fw read`) and plan format 2
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03: "Yes, accept and build")

## Context
ADR-0007 section 3 asks for programming (W2) to run from an immutable plan with a SHA-256 digest and a
confirmation bound to the plan, the module and the session; ADR-0009 gave the plan format (Proposed until
now) and left the runner, the write guard for it, the run log and the backup store to their own ADR.
ADR-0031 lets the owner flash by hand with `send` under `raw`; the runner is the other way, for a whole
image at once. Roadmap phase 5 (write infrastructure) and phase 8 (firmware backups, RO-7) need it; RO-8
(writing firmware) runs through it.

Asked on 2026-12-03 "should I accept ADR-0009 and start building the programming runner and firmware backup
store on the simulator?", the owner answered "Yes, accept and build". The first real target will be the
2013 Jetta TDI engine computer; research on it runs separately, and nothing here depends on it: the runner
is generic UDS (ISO 14229-1), and every module-specific fact (addresses, identity, key algorithm, block
sizes, routines) comes from the plan.

What ADR-0009's format 1 could not carry: a programming run sends hundreds or thousands of TransferData
requests whose content is the image, and a security key that depends on the module's seed. Listing them as
format 1 `steps` is not possible (the key) or practical (the blocks).

## Options considered
| Option | For | Against |
|---|---|---|
| Format 1 with one step per request | No format change | The key is not known in advance; thousands of steps; the image would sit in the plan |
| Run programming under `raw` | No new capability | `raw` covers anything typed; a grant for "flash this plan" would also let `send` do anything; the run log would not say what kind of change it was |
| A new `programming` capability and plan format 2 (chosen) | The plan names the sequence and the images by SHA-256, so its digest covers every byte sent; the guard lists exactly the services programming needs | A format change (ADR-0009 says a new ADR: this one) |

## Decision
- **ADR-0009 is Accepted** with this amendment. Format 1 stays as it is, for future W2 plans that are a
  list of requests.
- **Plan format 2** (`plan.py`, `validate_flash`, `describe_flash`, `flash_requests`): `kind` "plan",
  `format` 2, `name`, `capability` "programming", `class` W2;
  `target` {vehicle, access, protocol "uds", tx, rx, identity {DID: text}} (identity keys are UDS data
  identifiers read with 22, e.g. F187 part number, F189 software version; values compared as text);
  `preconditions` {engine, stationary, min_voltage} as format 1;
  `sequence` {security {level (odd, the seed request), algorithm (a name in keys.py)}, erase_routine
  (FF00), check {routine (FF01), data, expect}, reset ("01"), optional pre_check {routine, data, expect},
  tester_present_s, reset_wait_s, erase_timeout_ms, check_timeout_ms, transfer_timeout_ms,
  max_block_length};
  `blocks` [{name, file (relative to the plan's folder), sha256, bytes, address, data_format,
  address_and_length_format, optional erase (the erase routine's option record, hex; default: the
  block's address and length record)}];
  optional `backup` {method "upload" | "read-memory", session "programming" | "extended", security,
  address_and_length_format, data_format, chunk, ranges [{address, size}]} (what `fw read --plan` reads);
  optional `verify` "none" | "upload" | "read-memory" (read back after the check routine, compared with
  the image's SHA-256); optional `identity_after`; `recovery` (text); optional `notes`.
  Validation is strict as for format 1 (unknown fields, types, hex, overlapping blocks, a file outside the
  plan's folder), and every request known before the module answers must pass `safety.py` under the
  `programming` capability. A capability registered for one format is refused in the other.
- **The `programming` capability** (`safety.WRITE_CAPABILITIES`, ADR-0011's mechanism): UDS 10 02; 27 (any
  level, seed and key); 31 01 and 31 03 for any routine outside E200-E2FF (FF00 erase, FF01 check
  programming dependencies, and a plan's pre-check routine); 34, 35, 36, 37; 23 ReadMemoryByAddress; 11 01.
  It is `runner_only`: `regen` and `procedure` rows never pick it (they still pick `raw` for security
  access). `plan.CAPABILITIES` registers `programming` for format 2.
- **Security access** in a plan goes through a key algorithm named in `keys.py` (a registry: name, source,
  function). Only `sim` exists, made up for the simulator. A real one is added per module with its source;
  the plan that names it is that module's security access entry, confirmed with the plan. This amends
  ADR-0011's "the vehicle profile names the method" for programming runs. The key is written to the run
  log by length only.
- **`flash --plan FILE`** (`flash.py`), in this order: plan valid; images present with their size and
  SHA-256; every fixed request fits the link (an ELM327 sends one CAN frame, 7 bytes); parked check, engine
  off unless the plan says idle; supply voltage where the link measures it (ELM327 `ATRV`), refused below
  `min_voltage`; the module's identity read and compared (refused unless `--force`; messages name the
  fields, not the values); a stored backup of this module looked up (refused unless `--force`); the
  owner's `programming` approval for the session (ADR-0011, ADR-0013); the confirmation, the plan's name
  typed at the terminal or, new here, the plan's full SHA-256 given with `--confirm` (as shown by `plan
  FILE` and `flash --dry-run`), bound to the digest, the identity the module reports and the session
  (ADR-0009); the run log opened and `check_confirmation` immediately before the first request. Then: 10 03;
  the pre-check routine; 10 02; 27 seed and key; per block 31 01 FF00 erase, 34 (RequestDownload; the
  module's maxNumberOfBlockLength, capped by the link and the plan), 36 with the block sequence counter
  from 01 (wrapping FF to 00), 37; the check routine, its answer compared with `expect`; the read-back if
  `verify`; 11 01 (no answer is accepted: a module may reset first); the identity after, compared with
  `identity_after`. TesterPresent 3E 80 whenever the module would otherwise hear nothing for
  `tester_present_s` (2 s), including the wait after the reset; "response pending" is waited out by the link.
- **Nothing is sent twice by itself** (ADR-0007 section 3 step 4). Any negative answer, missing answer,
  unexpected answer, mismatch or Ctrl-C stops the run where it is. The report (`runs/<time>-programming-
  report.json`, next to the run log) says what was done, the step it stopped at, the outcome (refused,
  unknown, mismatch, interrupted), and inside a transfer the block, the next counter, the next address and
  the bytes acknowledged. A run is started again with the same command: from the sessions, erasing and
  writing every block, after a new confirmation. Resuming in the middle of a transfer is not offered:
  bootloaders generally expect a new RequestDownload after an erase.
- **`fw read`** (RO-7): `--plan FILE` (its `backup` section, target, identity fields and security) or `--tx`,
  `--address`, `--size` with `--method`, `--session`, `--algorithm`, `--level`, `--alfid`, `--data-format`,
  `--chunk`, `--identity`. Under the `programming` approval, parked: 10 03, 10 02 if asked, security access
  if asked, every range read twice (35/36/37 or 23), back to 10 01. Stored only when both reads have the
  same SHA-256: `$OBD2TOOL_DATA_DIR/firmware/backups/<time>-<tx>-<address>-<size>.bin` and
  `<time>-<tx>.json` (kind `firmware-backup`: target, identity, method, session, security level and
  algorithm name, formats, ranges with file and SHA-256, the plan's name and digest, the time). Names never
  overwrite one another.
- **Backup check**: `flash` looks for the newest sidecar with the same request id, the plan's identity
  fields as the module reports them now, ranges that cover every block, and its files intact. None: refused
  unless `--force` (an accident guard; the owner can override, ADR-0031).
- **`plan FILE --new`** writes a format 2 plan from options (images hashed, a `backup` section over the
  blocks); `plan FILE` shows any plan and its digest; `flash --dry-run` shows it and checks the images,
  offline.
- **Links**: both. Over the ELM327 a request is one CAN frame (7 bytes with CAN auto formatting), so a
  plan needs 2-byte addresses and sizes, an erase without an address record, and moves 5 data bytes per
  TransferData; most real images and 4-byte addresses need the raw CAN link (ADR-0028), where ISO-TP
  carries up to 4095 bytes. `ObdLink.max_request` says which.
- **Simulator** (`sim.Bootloader`, in the practice car at 6E0/6E8, outside the scanned 7XX ids; all made
  up): default, extended and programming sessions; security level 1 with the `sim` algorithm, invalidKey
  (35), then exceededNumberOfAttempts (36) on the second wrong key, then requiredTimeDelayNotExpired (37);
  erase with "response pending" first; download only into erased memory; TransferData counter checks
  (wrong counter 73, the last block again answered again); transfer exit refused until all bytes came;
  check programming dependencies fails unless every erased byte was written; reset takes the new part and
  software numbers from the image after a check that passed; upload and ReadMemoryByAddress once unlocked.
  `sim.FlashFaults`: a silent TransferData (interruption), a wrong-counter refusal, a failing check,
  "response pending" count.

## Consequences
- The tool can now program and back up a UDS module from a plan, on the simulator; nothing has run on a
  module. What a real module needs and nothing here provides: its key algorithm (from a cited source, into
  keys.py), its flash files (images and addresses; VW/Audi ship FRF containers, encrypted, not opened,
  ADR-0042), its routines, block sizes, data format (compression or encryption), timing, and whether it
  supports upload or ReadMemoryByAddress for a backup at all (status F37).
- `tests/test_flash.py` covers the guard, the format, the dry run, each refusal (approval, plan hash or
  name, identity, backup, moving, voltage, request size), full runs over both links verified by reading
  back, interruption and a re-run, wrong key, check failure, wrong counter, the backup store, response
  pending and tester present.
- `plan.CAPABILITIES` is no longer empty; `tests/test_plan.py` and `tests/test_writes.py` say so.
- ADR-0007 (the runner of section 3 exists for W2), ADR-0009 (accepted, format 2) and ADR-0011 (security
  access in a programming plan) are amended by this one.
- The confirmation by digest (`--confirm`) lets a run start without a terminal; an agent passes it only
  after the owner said so in the conversation, as for any change (ADR-0013, CLAUDE.md).
