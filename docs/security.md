# Security and safety

## What may be sent to a car

Only what `src/obd2tool/safety.py` allows. Reads (ADR-0002, ADR-0008, ADR-0010): OBD services 01, 02, 03,
06, 07, 09, 0A; UDS 22, 19 (report sub-functions), 3E, 10 01/03; KWP2000 1A, 18, 21, 3E, 10 89 and the query 31 B8 00 00 (ADR-0016) over TP2.0, whose frames also pass
`tp20.check_frame`; and adapter commands that set session options in RAM or read the adapter. `ATM0` keeps
the protocol search from saving to the adapter. Refused requests never reach the adapter
(`tests/test_safety.py`).

Changes (ADR-0011): a request that is not a read passes only with a grant, the owner's approval of one
capability on one vehicle for a session, and only if the request is on that capability's list. The approval
is typed at a terminal, or told to an agent, which records it with the owner's words (ADR-0013). Capabilities:
`clear-codes` (OBD 04, UDS 14 FF FF FF, KWP 14 FF 00; ADR-0012) `coding` (UDS 2E to identifiers outside
F180-F19F; ADR-0014) and `active-test` (UDS 2F, and 31 outside E200-E2FF and FF00-FFFF; ADR-0015).
`raw` (ADR-0031): any non-empty OBD, UDS or KWP2000 request the owner types with `send`, programming
included, and ELM327 adapter commands with `send --at` (ADR-0032); each request is printed with its name and "read"/"CHANGE"/"PROGRAMMING" first, the vehicle must be
stopped, and every request and answer is logged. `regen` (ADR-0036) sends the start and stop requests of
a vehicle profile's `[[regen]]` row under the capability whose list covers them (`raw` when none does). The guards are there to prevent accidents, not to limit
the owner. A hashed plan (`plan.py`, ADR-0009, proposed) is for a programming runner, which is not built. Each
restricted operation, with its reason: [restricted-operations.md](restricted-operations.md).
How modules are reached, including the Ram gateway bypass cable: [access-methods.md](access-methods.md).
A connection method never widens what may be sent.

## Must-haves

- No change without a registered capability (an ADR) and the owner's session approval; the change is
  printed first, the old state saved, the run logged. Engine off unless the operation allows idle.
- Nothing active while the vehicle moves, with one exception (ADR-0036): `regen` may start a regeneration
  whose profile row has `mode = "driving"` (`writes.check_regen_vehicle`), after the owner's approval.
  A parked regeneration and every other change are refused while the vehicle reports speed.

## Privacy

| Data | Where it goes |
|---|---|
| VIN | Printed by `info`; redacted in recordings (`--record`); never in fixtures (`tests/test_fixtures.py`) |
| Live logs | `~/.local/share/obd2tool/logs`, outside the repo; no location is recorded |
| Recordings | Wherever `--record` points; read by a person before going into `tests/fixtures/` |
| Module snapshots (`modules --save`) | Same place; may hold the module VIN (F190). `modules` and `did` print "(present, not shown)" for it; recordings redact it |
| Approvals (`approvals.json`) and run logs (`runs/`) | `~/.local/share/obd2tool`; the vehicle appears as a hash of its VIN; run logs hold codes and values read |
| Provenance register (`provenance.json`) | `~/.local/share/obd2tool`; no VIN: the vehicle and each module's reported VIN appear as hashes. Holds part, software and serial numbers and the owner's notes |
| Vehicle profiles (`data/vehicles/*.toml`) | In the public repo; the loader rejects a `vin` key and VIN-shaped values |
| Local findings (`vehicles/<slug>.toml`) | `~/.local/share/obd2tool`, outside the repo; same checks as the profiles (no `vin` key, no VIN-shaped values); read by a person before rows are moved into the repo |
| Bus captures (`bus record`) | `~/.local/share/obd2tool/captures`, outside the repo; a bus can carry the VIN and anything else the car broadcasts; not redacted. Never committed |
| Truck-format logs (`log --format truck`) | `~/.local/share/obd2tool/logs/*-obd.csv`; raw PID answers, no VIN, no location |
| Bus definitions (`data/bus/*.toml`) | In the public repo: message ids, signals and command frames with their sources. The made-up practice file, and messages and signals imported from opendbc (MIT, ADR-0037) for the Ram, the Jetta and the Q5: published definitions, no data from the owner's vehicles |
| Firmware and calibration files (`fw`) | `~/.local/share/obd2tool/firmware/`, outside the repo; may hold the VIN, serials and the maker's code. `.gitignore` lists `*.bin *.hex *.ihex *.s19 *.s28 *.s37 *.srec *.mot *.frf *.odx *.pdx *.sgo`; tests build synthetic files only (ADR-0042). `fw` reads files and writes only `fw convert`'s output; it never opens an adapter |
| Car visits (`visits/<time>-<profile>/`, ADR-0039) | `~/.local/share/obd2tool/visits`, outside the repo (under `sim/` in practice mode). May hold the VIN (the ECU snapshot, backups, sweeps), codes, part and serial numbers; not redacted. `summary.json` and the screen never show the VIN. Never committed |
| ECU snapshots (`ecus --save`) | `~/.local/share/obd2tool/snapshots`; contain the VIN, calibration IDs and CVNs; not redacted (status F8) |

## Exposure

None: a local CLI, no network service. The adapter is reached over USB only. `make can` runs the container
with the host's network, because a SocketCAN interface belongs to it; the tool opens nothing but that
interface.

## Known weaknesses

- Under `raw` a mistyped request is sent as typed (ADR-0031); the printout before sending and the run log
  are the only protection, and a failed flash may leave a module that will not start.

- On a raw CAN interface (`--can`) nothing but this tool's guard stands between a command and the bus; an
  ELM327 at least limits what can be said to what the adapter implements. The guard is the same code and
  the same tests on both links (ADR-0028).
- Verified `[[command]]` rows in `data/bus/` will be frames that operate things on a real car, in a public
  repo (ADR-0029). None exists yet.

- `fw info` parses ODX files with Python's XML parser (expat); a hostile ODX file is read like any other file
  the owner gives it. `.gitignore` keeps firmware out of commits by extension only: a firmware file under
  another name is not caught.

- The VIN check on profiles and findings is by shape; a serial number or plate typed into a note is caught
  only at review.

- A VIN hash (`approvals.json`, `provenance.json`) can be reversed by someone who can guess the VIN.

- A session approval covers every change of that capability for up to two hours (ADR-0011); a mistyped
  value in that time is sent. The grant file is an ordinary file: anything running as the user could write
  one.
- A relayed approval (ADR-0013) rests on the agent following its rule; the tool can't tell who wrote the
  quoted words. The quote in the run log is the record.
- If the link drops while `io-control` holds an output, return-control can't be sent; the module's session
  timeout is then what releases it (unverified per module).
- A `[[regen]]` row's start request is sent as written; a driving row's is sent at speed. Rows start
  unverified and the command says so; `--dry-run` shows the plan. Today no row has a start request.
- `write-did` doesn't know what an identifier means: it can't tell a harmless option from a harmful one. That check is the owner's and the vehicle profile's.

- The guard trusts that the ELM327 does what its datasheet says for allowed commands (a clone could
  misbehave).
- Recordings redact the VIN only; other identifiers (calibration IDs, CVNs, ECU serials in later
  manufacturer reads) need a person's review.
