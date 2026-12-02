# ADR-0022: Findings go to a local file first, laid over the profile; names for measuring block fields
Date: 2026-12-02   Status: Accepted (the owner, 2026-12-02); amends ADR-0019

## Context
ADR-0019 put what is known about a vehicle in `src/obd2tool/data/vehicles/<slug>.toml`, in the public repo.
That left two gaps on the day before the first visit to a car:

- **Where a finding goes at the car.** A module address, an identifier's meaning or a field's name learned
  at the car had to be typed into a packaged file by hand, in the repo, and so committed and pushed (the
  rule is to push each tested commit) before anyone had read it for personal data or checked it a second
  time.
- **What a measuring block field is.** `blocks` (ADR-0020) prints a value and a unit per field. The formula
  id says how to compute the value, not what it measures: "group 1, field 1 of the engine module is the
  engine speed" is per vehicle and module, and had no table to live in. ADR-0020 left this as a later
  decision.

The owner decided both points on 2026-12-02.

## Options considered
| Option | For | Against |
|---|---|---|
| Local first, then the repo (chosen) | A finding is recorded at the car in one command and used at once; nothing reaches the public repo until a person has read it; the local file has the packaged schema, so moving a row is a copy | Two places to look; the local file is on one machine until its rows are moved |
| Straight into the repo | One place | Every guess made at the car is a public commit; a slip (a serial number in a note) is published before review; the tool would write into its own package |
| Local only | Nothing private can leak | What is learned is lost with the machine, never reviewed, and never reaches the firmware side or another checkout |

## Decision
- **A local findings file per vehicle:** `$OBD2TOOL_DATA_DIR/vehicles/<slug>.toml`, outside the repo. It
  is laid over the packaged profile with the same slug whenever that profile is loaded (`profile show`,
  `--vehicle NAME`). No data directory, or no file for the vehicle, is the packaged profile alone.
- **Same schema, same validation.** The local file holds the row tables of ADR-0019 (and
  `[[block_field]]`, below) and no `[vehicle]` table: the vehicle itself is described by the packaged
  profile. Every row needs `source` and `verified`; a `vin` key and VIN-shaped values are rejected there
  too, because the rows are meant to be moved into the public repo later. A local row may name a module of
  the packaged profile.
- **Rows are added; the same key replaces.** A local row replaces the packaged row with the same key:

  | Table | Key |
  |---|---|
  | `[[fact]]` | `about` |
  | `[[module]]` | `id` |
  | `[[identifier]]`, `[[output]]` | `module`, `did` |
  | `[[routine]]` | `module`, `rid` |
  | `[[security_access]]` | `module` |
  | `[[block_field]]` | `module`, `group`, `field` |

- **A local file whose slug has no packaged profile is an error**, and the message says what to do: add
  `src/obd2tool/data/vehicles/<slug>.toml` with a `[vehicle]` table to the repo, or rename the file. The
  other vehicles still load.
- **Where a row comes from is shown.** `profile show NAME` marks every row `repo` or `local` and names the
  local file. `profile list` says which vehicles have local findings. `profile check` validates the local
  files as well (exit 1 if one is not valid).
- **New table `[[block_field]]`** (amends the schema of ADR-0019), in packaged and local files:

  | Key | Meaning |
  |---|---|
  | `module` | A `[[module]]` id of the profile; the module must be `kwp-tp20` |
  | `group` | Measuring block group, 1 to 255 |
  | `field` | Position in the group, from 1, as `blocks` numbers the fields |
  | `name` | What the field is |
  | `unit_note`, `notes` | Optional |
  | `source`, `verified` | As on every row |

- **`blocks --tp20 ADDR GROUP... --vehicle NAME`** prints `= name` next to each field the profile names,
  with `(UNVERIFIED)` when `verified = false`. The module is the profile's `kwp-tp20` module with that
  address; if there is none the command says so once and reads on. A field the profile does not name, and
  every line without `--vehicle`, is printed as before. What is sent does not change.
- **Recording a finding, offline, into the local file only:**
  `profile add-module NAME ID MODULE_NAME (--tp20 ADDR | --tx ID [--rx ID] [--protocol uds|obd])`,
  `profile name-field NAME --tp20 ADDR GROUP FIELD TEXT [--unit-note TEXT]` and
  `profile name-did NAME --tx ID DID TEXT [--meaning TEXT]`, each with `[--verified] [--source TEXT]`.
  With `--verified` the source defaults to "the car, <today's date>"; without it `--source` is required.
  Recording a row whose key is already in the local file replaces that row and prints the old one (a guess
  confirmed later). No command writes to the packaged files.
- **Writing.** There is no TOML writer in the standard library and no dependency is added: `profiles.py`
  writes the subset a profile uses (arrays of tables; strings with escapes, integers, booleans). The new
  text is validated before anything is written, written beside the old file, loaded back and validated
  again, and only then put in place of the old file. A failure at any point leaves the old file as it was.
- **Practice mode** (`--sim`) keeps its findings under the `sim` subfolder like the rest of its data.
- **Moving findings into the repo is done by hand**: copy the rows into the packaged file, read them, run
  `profile check`, commit, and remove them from the local file. There is no `profile promote` command.
- `profiles.py` stays offline and still only describes; `safety.py` is not changed.

## Consequences
- The local file is private but not secret-proof: it sits in the data directory beside the logs and
  snapshots, as an ordinary file. The VIN check is by shape, as in ADR-0019; plates, serial numbers and
  other personal data in a note are caught only by the person who reads the rows before they are moved.
- Until a row is moved, it exists on one machine. The repo copy of a profile can lag behind what the
  owner's tool shows; `profile show` says which rows are which.
- A local row silently wins over the packaged row with the same key. If the packaged row is later
  corrected in the repo, the local one still wins until it is removed.
- The file is rewritten by the commands: hand-edited rows are kept, comments (other than the header the
  tool writes) and the order of rows are not.
- A local module can change the protocol of a packaged module that packaged rows depend on; the merged
  profile is validated too, and that is reported as an error in the local file.
- The commands cover modules, block fields and identifiers. Facts, outputs, routines and security access
  are still added by editing the local file; `profile check` validates it. A row is removed by editing
  the file.
- `name-did` matches the module by its request id and `name-field` by its TP2.0 address; the module must
  be in the profile first (`add-module`). As in ADR-0019, the profile is not checked against the connected
  car: the wrong `--vehicle` name prints the wrong names.
- A name is a claim about the car like any other: `verified = false` is printed as UNVERIFIED on every
  line it labels. The formula note of ADR-0020 still stands beside it; a verified name does not verify the
  formula.
- `[[block_field]]` is for the measuring blocks read by `blocks` (KWP2000 over TP2.0). Group 0 and other
  protocols are not covered.
- `make profile ARGS="..."` runs the profile commands with the data directory mounted; no adapter.
- `tests/test_local_profiles.py`, `tests/test_profiles.py`.
