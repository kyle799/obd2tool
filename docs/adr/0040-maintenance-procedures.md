# ADR-0040: Stationary maintenance procedures: `[[procedure]]` rows in the vehicle profile and the `procedure` command
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03: chose "Brake procedures (ph. 14)")

## Context
Roadmap phase 14 lists stationary maintenance procedures: parking brake service, ABS bleeding, DPF
regeneration. Regeneration has its own command (ADR-0036). On 2026-12-03 the owner chose the brake
procedures next. A scan tool runs these as a short sequence: open a service position or start a routine,
wait, let a person do the work, close it again.

What public sources give (docs/vehicles.md, every row unverified on the owner's vehicles):
- 2011 Audi Q5 (8R): an electro-mechanical parking brake with its own module at address 53. VCDS and
  OBDeleven open the rear calipers for a pad change with Basic Settings group 007, close them with 006, and
  run a function test with 010; preconditions are a released parking brake, ignition on, a battery charger
  (at least 12.0 V). Sources: vag-coding.net (third party), the Ross-Tech wiki (tool vendor), CarPort's wiki
  (tool vendor, which also says KWP2000). No source gives the request bytes; the VW/Audi KWP basic settings
  requests are status F17.
- 2009 Audi Q7 (4L): a foot-operated (pedal) parking brake (the 2007 Q7 repair manual), and Ross-Tech's
  module list for the 4L has no 53. No electronic step exists for a rear pad change. No source for an ABS
  bleed on the 4L was found.
- 2022 Ram 2500: the ABS bleed is base bleed, the scan tool's ABS bleed ("Miscellaneous Functions"), base
  bleed again; owners say the hydraulic unit can't be bled without a scan tool (forum; a dealer case note in
  an NHTSA file on a 2018 3500). An "ABS Initialization Routine" is published for 2019-2022 3500 and
  4500/5500 trucks (Stellantis TSB 08-222-24). No source names the 2500 or gives request bytes, and the
  gateway drops non-read requests at the OBD port.

So no car has a request today: as with `regen`, the command must be useful without one and take the
requests as data once they are found.

## Options considered
| Option | For | Against |
|---|---|---|
| `routine` and `send` by hand | Nothing to build | No record of the procedure's order, waits or pauses; the owner types requests under a pad change |
| Generalise `[[regen]]` to cover every procedure | One row type | A regeneration has live readings, conditions from PIDs, a stop on Ctrl-C and a driving mode; a brake procedure has ordered steps with pauses. One table with both sets of keys, half of them meaningless per row, and a risk of breaking `regen` |
| A new `[[procedure]]` row of ordered steps, and a `procedure` command beside `regen`, reusing its capability choice (chosen) | Steps, waits and pauses as data; `regen` unchanged; no change to the guard's lists | Two procedure tables in the profile |

## Decision
- **`[[procedure]]` in the vehicle profile** (and the local findings file, ADR-0022): `name` (unique),
  `module` (a `[[module]]` id; not an `obd` module), `kind` (what it is for: `parking-brake`, `abs-bleed`,
  ...), `procedure` (the documented procedure, printed); optionally `protocol` (as on `[[regen]]`),
  `conditions`, `duration`, `notes`, and `steps`, an array of inline tables: `description` (required),
  `request` (one or more requests as hex, separated by spaces, sent in order), `wait_s` (0 to 600 seconds
  after the step, with TesterPresent or the TP2.0 channel test meanwhile), `pause` (the owner presses Enter
  before the step). `source` and `verified` as on every row. The loader refuses a row that breaks these.
- **`procedure --vehicle NAME [ROW]`**:
  - prints the row with its source, the procedure, the conditions and each step with its requests
    (`safety.describe`) and whether it waits for Enter;
  - **no request in any step:** says so and how to find them (the VW/Audi steps by hand with
    `send --tp20 ADDR`, or a `bus record` capture of a scan tool; on the Ram through the bypass cable);
    nothing is sent;
  - **requests:** the approval is the capability whose list covers every change among them
    (`regen.capability`: UDS `31` and `2F` give `active-test`, otherwise `raw`; none when all are reads).
    `--dry-run` shows the steps, the approval and the vehicle check and stops. Otherwise: the parked check
    (engine off unless `--idle`; `--parked` on a bench), the approval, a run log, then each step in order:
    the Enter prompt where the row says `pause`, the parked check again before a step that sends, the
    requests (a refused or unanswered one stops the procedure; the steps after it are not run), the wait.
    Ctrl-C stops at the current step; the log says where.
- **No moving exception.** A procedure is refused while the vehicle reports speed, before the first step
  and before every step that sends.
- **Practice:** the made-up profile `sim-practice` has a parking brake procedure on the practice car,
  whose engine has made-up routines `0B01` (open) and `0B02` (close; refused when not open) and identifier
  `0B00` (01 open, 00 closed). Over the adapter and `--can sim`.
- The guard's lists do not change. Rows for the Q5 (pad change) and the Ram (ABS bleed, ABS
  initialization), unverified and without requests; the Q7's pedal parking brake as a fact.

## Consequences
- A brake procedure is one command per vehicle once its row has requests; until then the command shows the
  documented steps and says what is missing (status F35).
- The approval prompt names `active-test` or `raw`, not the procedure; the steps and their requests are
  printed before it.
- A wrong row sends what it says to a real brake module: rows start unverified, the command says so, and
  `--dry-run` shows the plan first. A procedure stopped part way (refused step, Ctrl-C) can leave the module
  in its service position; the run log and the screen say which step was last.
- On the Ram the requests are changes: the gateway drops them at the OBD port, so they need the bypass
  cable (docs/access-methods.md).
- The Q5's facts come from tool vendors and a third-party guide; the 007/006/010 groups are published for
  the B8 platform (A4, A5, Q5) and one OBDeleven forum user reported different channels on a 2014 Q5. The
  Ram's come from bulletins for the 3500 and 4500/5500 and from forums.
