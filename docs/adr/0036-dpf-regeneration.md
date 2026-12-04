# ADR-0036: DPF regeneration: `[[regen]]` rows in the vehicle profile, the `regen` command, and one exception to the moving rule
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03: "Yeah" to the regen command with parked and driving modes)

## Context
Two of the owner's vehicles are diesels with a particulate filter (DPF): the 2022 Ram 2500 6.7 Cummins and
the 2013 VW Jetta TDI. Starting a regeneration by hand is a maintenance procedure (ADR-0026, roadmap phase
14). On 2026-12-03 the owner asked for the sourced regeneration facts to be recorded, unverified, and for a
`regen` command built now and tested on the simulator, with a parked mode and a driving mode. The proposal
put to the owner: the command checks conditions from live readings, runs the start request stored in the
vehicle's profile once it is known, shows soot and temperatures live, stops on Ctrl-C, and has a driving
mode where the profile marks one, with an exception to the moving check for that. The owner's answer:
"Yeah".

What public sources give (docs/vehicles.md, every row unverified on the owner's vehicles):
- Ram: the dealer tool runs a "forced stationary desoot" (Stellantis TSB, manufacturer); owners report doing
  it with AlfaOBD through a gateway bypass cable in about 20-25 minutes (forum). Preconditions are published
  for 2010-2012 6.7 trucks (coolant over 60 °C, 0 mph, accelerator 0 %, PTO and idle-up off, idling 2
  minutes). The request bytes are not published. No driving regeneration was found for a pickup.
- Jetta: the Ross-Tech wiki gives "Regeneration while Standing" (Basic Settings, with conditions) and
  "Regeneration while Driving" (an adaptation channel, then a drive at a given speed and rpm), and the
  measuring blocks for exhaust temperatures and soot mass. The request bytes are not published (the KWP
  basic settings and adaptation requests are status F17).

So today neither car has a start request: the command has to be useful without one, and take one as data
once it is found.

Until now every change was refused while the vehicle reported speed (ADR-0011, ADR-0031: "Nothing changes
while the vehicle moves"). A regeneration while driving is, by its nature, started or running while the
vehicle moves.

## Options considered
| Option | For | Against |
|---|---|---|
| Leave it to `routine` and `send` by hand | Nothing to build | No condition check, no live readings, no stop on Ctrl-C; the owner types requests at the roadside; no driving mode at all (moving rule) |
| A new capability `regen` in the guard | Its own approval prompt | The requests are not known; the list would be empty or as wide as `raw` |
| Rows in the vehicle profile; the start goes under the capability whose list covers it; one explicit moving exception for rows marked `driving` (chosen) | No change to the guard's lists; requests fixed in a sourced row, not typed; the exception is as narrow as one profile row and one function | The approval prompt names `active-test` or `raw`, not "regeneration"; a wrong row is sent as written |

## Decision
- **`[[regen]]` in the vehicle profile** (and the local findings file, ADR-0022): `name`, `module` (a
  `[[module]]` id: a UDS request id, or a TP2.0 address), `mode` (`parked` or `driving`), `procedure` (the
  documented steps, for the screen); optionally `protocol` (`uds`; for a TP2.0 module `kwp`, the default,
  or `uds` inside TP2.0), `start` and `stop` (one or more requests as hex, separated by spaces, sent in
  order; `stop` only with `start`), `duration`, checked conditions `coolant_min_c`, `fuel_min_pct`,
  `engine_running`, unchecked `conditions` text, readings `pids` (service 01 PIDs, hex) and `blocks`
  (measuring block groups, TP2.0 modules only; field names from `[[block_field]]`), driving targets
  `drive_speed_min_kmh`, `drive_rpm_min`, `drive_rpm_max` (driving rows only), `notes`; `source` and
  `verified` as on every row. The loader refuses a row that breaks these rules.
- **`regen --vehicle NAME [ROW]`**:
  - prints the row with its source, the procedure, and that the exhaust gets very hot (do it outdoors);
  - reads speed, rpm, coolant, fuel level, the row's PIDs and measuring blocks, and checks the conditions:
    each `ok`, `FAIL`, or `?` when no ECU reports the value (which counts as not met);
  - **no start request in the row:** says so, says how to find it (a bus capture of a scan tool through
    the bypass cable on the Ram; the documented steps by hand with `send --tp20` on the Jetta), sends
    nothing; `--watch` (or `--count N`) keeps the readings refreshing;
  - **a start request:** each request is shown with `safety.describe`; the approval is the capability whose
    list covers every change among the start and stop requests (UDS `31` routines: `active-test`), `raw`
    when none does (ADR-0031); none when they are all reads. `--dry-run` shows the plan and the checks and
    stops. Otherwise: the vehicle check (below), the conditions (a failed or unreported one refuses unless
    `--force`), the approval, a run log, the start requests (a refused one stops everything), then the
    readings live, each round logged, until Ctrl-C or `--count` rounds; then the stop requests if the row
    has them, or a line saying the tool did not stop it.
  - A parked regeneration needs the engine running, so `regen` allows idle without `--idle`.
- **The moving rule gets one exception.** `writes.check_regen_vehicle` is the vehicle check of `regen` and
  only of `regen`. For a row with `mode = "driving"` it reads speed and rpm and lets the start go while the
  vehicle moves, after the owner's approval as for any change. For every other row it is `check_parked`.
  Every other change (a parked regeneration, `routine`, `write-did`, `io-control`, `send`, `restore`,
  `clear-codes`, `service-reset`) is still refused while the vehicle reports speed. The rule now reads:
  nothing writes or runs active tests while the vehicle is moving, except the start of a regeneration
  that the vehicle's profile marks as a driving one.
- **Practice:** a made-up profile `sim-practice` (refused without `--sim`) with a parked and a driving row
  on the practice car, whose engine has made-up routines `0A01` and `0A02` that start a made-up
  regeneration: PID 8B's soot trigger falls and PIDs 7C and 78 rise while it runs. Over the adapter and
  `--can sim`.
- The guard's lists do not change.

## Consequences
- Regeneration is one command per vehicle once its row has a start request; until then the command shows
  the readings, the conditions and the documented procedure, and says what is missing (status F33).
- The facts are recorded as given, unverified: the Ram's conditions come from a bulletin for 2010-2012
  trucks, the Jetta's from a tool vendor's wiki, the durations partly from forums.
- A driving regeneration is started at speed with the owner at the wheel: the command shows the targets
  and whether they are met, but cannot drive. The exception is one profile key and one function, tested
  both ways (a driving row starts at speed; a parked row, `routine`, `write-did`, `io-control` and `send`
  are refused at speed).
- A wrong row sends what it says to a real engine computer: rows start unverified, the command says so,
  and `--dry-run` shows the plan first.
- The exhaust and filter run very hot during a regeneration: the command and docs/operations.md say to do
  it outdoors, away from anything that burns.
- On the Ram the start is a change: the gateway drops it at the OBD port, so it needs the bypass cable
  (docs/access-methods.md). The readings pass the gateway.
- Reading OBD PIDs between TP2.0 requests with one channel open has run on the simulator only; whether a
  real module keeps the channel through it is unverified.
- ADR-0011 and ADR-0031 ("nothing changes while the vehicle moves") are amended by this one; CLAUDE.md,
  docs/security.md and docs/restricted-operations.md (RO-14) say the same.
