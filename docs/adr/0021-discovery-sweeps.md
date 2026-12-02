# ADR-0021: Discovery sweeps: everything one module answers, in one saved file
Date: 2026-12-02   Status: Accepted (the owner, 2026-12-02: asked to build it)

## Context
What a module holds is found one read at a time today: `blocks --tp20 ADDR GROUP...` for the measuring
block groups someone thought to ask for, `did --tx ID DID...` for single identifiers. Which groups a
VW/Audi module has, and which identifiers a UDS module answers, is not published per module; it is read
from the module. The owner asked (2026-12-02) for commands that dump everything one module will tell us
into one file, to study offline, before the adapter's first visit to the cars.

Every request such a sweep needs is already a read on the allowlists of `safety.py`: KWP2000 `1A 9B`,
`18`, `21 nn` and the `10 89` session (ADR-0008, ADR-0010); UDS `22`, `10 03` and `3E` (ADR-0008,
ADR-0010). What is new is the number of requests sent to one module in a row, and a third kind of saved
file next to the identity snapshots (ADR-0018).

## Options considered
| Option | For | Against |
|---|---|---|
| Leave it to shell loops over `blocks` and `did` | No new code | A channel setup and a protocol search per read; nothing saved in one place; no pacing; nothing to compare |
| `--all` on `blocks` and `did` | No new command | Those print live values for a person; a sweep saves a file, counts refusals and survives link errors. Two behaviours behind one command |
| One `sweep` command, its own module and its own file kind (chosen) | One place for pacing, stopping and saving; `compare` works on two sweeps | One more file kind for `snapshots.py` and the register to tell apart |
| Sweep every module found, in one run | Fewer commands at the car | Thousands of requests across the bus in one go before anything has been tried on a car; one module at a time is the smaller step |

## Decision
- **`sweep --tp20 ADDR [--groups LO-HI]`** (VW/Audi, KWP2000 over TP2.0): identification (`1A 9B`),
  trouble codes (`18 02 FF 00`), then measuring block groups LO to HI (decimal, default 1-255, within
  0-255) with `21 nn`. Each group that answers is stored as its raw fields (formula id, a, b) with the
  text `blocks.load_table()` decodes (ADR-0020). Groups the module refuses are counted per negative
  response code.
- **`sweep --tx ID [--rx ID] [--dids LO-HI] [--extended]`** (UDS): data identifiers LO to HI (hex, default
  `F180-F19F`, the ISO 14229-1 identification range) with `22`. Each one that answers is stored as hex
  and as text; refusals are counted per negative response code, unanswered requests are counted.
  `--extended` sends `10 03` first, as `did --extended` does, and TesterPresent (`3E 00`) whenever the
  module has heard nothing for 2 seconds. Without `--extended` no session change is sent.
- **Reads only. `safety.py` is not changed.** `src/obd2tool/sweep.py` calls `kwp.py` and `uds.py`, which
  go through the guard; it takes no `Grant`. A test records every request the simulator's modules receive
  during sweeps and checks each against the read allowlists.
- **The KWP session is started once per channel.** `kwp.with_session` sends `10 89` after any refusal;
  used per group it would send it again for every group the module does not have. The sweep sends it at
  the first refusal on a channel and not again until the channel is reopened.
- **Pacing:** `--delay MS`, the pause between two requests, default 20 ms (0 to 10000). The value is a
  choice, not a measurement: small enough that 255 groups add about 5 seconds, large enough not to send
  back to back. `Tp20.request` keeps the TP2.0 channel alive (channel test after 0.5 s of quiet); a long
  delay is waited in steps of at most 0.2 s so that it and TesterPresent are not late.
- **Stopping:** Ctrl-C ends the sweep and what was read is saved (exit 0). After a TP2.0 link error the
  channel is closed and opened again before the next read; a group whose read ended with the module
  closing the channel is read once more on the new channel. Three link errors in a row end the sweep:
  the file is saved, the reason is printed and the exit code is 2. UDS: three link errors in a row end
  it the same way; after ten unanswered requests in a row the module is asked with TesterPresent whether
  it is there, and the sweep ends if it is not. A module that accepts no TP2.0 channel at all is an
  error with no file: nothing was read.
- **The file:** `$OBD2TOOL_DATA_DIR/snapshots/YYYY-MM-DDTHHMMSS-sweep-TARGET.json`, never written over an
  existing one, added to the session's saved files like the other snapshots.

  | Key | Meaning |
  |---|---|
  | `kind`, `version` | `module-sweep`, 1 |
  | `taken`, `adapter` | When; the adapter and protocol, as in the other snapshots |
  | `target`, `protocol` | `tp20 01` with `kwp2000-tp20`, or `7E0/7E8` with `uds` |
  | `range`, `tried` | What was asked for and how far the sweep got (`1-255`, `F180-F19F`); equal when it finished |
  | `delay_ms`, `stopped` | The pacing; `null`, `interrupted`, or the reason it ended early |
  | `refused`, `link_errors` | Count per negative response code; each link error with where it happened |
  | TP2.0: `identification`, `dtcs`, `groups`, `reopened`, `vin_fields`, `vin_in_groups` | `groups`: per group its fields `{id, a, b, form, decoded, text}` (and `disputed` where the sources disagree) |
  | UDS: `identifiers`, `extended`, `no_answer` | `identifiers`: `{did, name, hex, text, vin}`; `name` from `data/iso14229_identification.toml` |
- **No VIN on screen.** The file may hold one, like the other snapshots, and the command says so when
  it saves. On screen and in `compare` a value is replaced by "(present, not shown)" or "changed (values
  not shown)" when its identifier is flagged `vin` in `data/iso14229_identification.toml`, when it
  contains a VIN the car reported (OBD `09 02`, read once before the sweep for this purpose), or when it
  is shaped like one (17 characters of the VIN alphabet). Text fields of measuring blocks are not shown
  when the swept blocks together spell one. The flags are stored in the file so that `compare`, which is
  offline, hides the same values.
- **`compare OLD NEW`** takes two sweeps of the same module: identifiers, groups and codes that appeared,
  disappeared or changed, over the range both sweeps tried; it says so when the ranges differ. Sweeps of
  different modules, or a sweep and an identity snapshot, are refused.
- **The provenance register does not take sweeps.** `provenance add` refuses one with a message that
  names the files it does take; nothing is saved. `baseline` is unchanged and does not sweep.
- **Practice:** `sim.practice_car()` has a few more groups and identifiers (all "SIM" values) so both
  sweeps show answered, refused and raw entries.

## Consequences
- **Many requests in a row to one module.** A full TP2.0 sweep is 257 reads plus at most one session
  start per channel; a UDS sweep of the default range is 32 reads, a `--dids 0000-FFFF` sweep 65536.
  Each is a request the tool could already send; what a module does when it gets hundreds of them in a
  row is not known. It is run one module at a time, when asked, parked, and first with the engine off.
- **Nothing is verified on a car.** The sweeps, the reopening after a closed channel, the pacing and the
  TesterPresent interval were tested against the simulator only (`tests/test_sweep.py`). TP2.0 timing
  through an ELM327 is still open (status F11); a sweep is a longer TP2.0 conversation than anything
  tried so far, and a recording of the first one (`--record`) is the evidence to keep.
- **A module may log nothing, but that is unverified.** Reads are not expected to leave a trace, and a
  refused read is an ordinary answer. Whether a module under a long sweep stores a communication fault,
  counts refused requests, slows down, or answers `busyRepeatRequest` has not been observed; `--extended`
  can change a module's behaviour while the session lasts (ADR-0010). Read the module's codes before and
  after the first sweeps (`module-dtc`) and note what is seen in docs/vehicles.md.
- **A refusal is not "does not exist".** A group or identifier can be refused because of the session,
  the engine state or security access; the counts per response code are kept for that reason. Unanswered
  UDS requests wait for the adapter's timeout each, so a silent range is slow.
- **Measuring block text is only as good as ADR-0020's table.** The raw fields are always in the file,
  so a corrected formula can be applied to an old sweep. Measuring block values are live: two sweeps
  differ in most of them, and `compare` on TP2.0 sweeps is mainly useful for groups that appear or
  disappear and for identification and codes.
- **The VIN check by shape hides a 17-character serial that is not a VIN.** It stays in the file. A VIN
  split or encoded some other way is not recognised; the files stay outside the repo like the other
  snapshots (CLAUDE.md).
- `snapshots.load` now accepts a third kind. `snapshots.KINDS` still lists only the identity snapshots,
  which is what the register and `baseline` use.
- Not done here: sweeping UDS trouble codes or other services, a sweep of several modules, and labels
  that say what a group or identifier means. Each is a later decision.
