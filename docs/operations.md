# Operations

## Practice without an adapter (`--sim`)

`make sim ARGS="..."` runs any command against a made-up car built into the tool (`sim.practice_car()`).
No adapter, nothing connected, no vehicle touched; every run says so on its first line. It models no real
vehicle: what it answers teaches the commands, not any car.

| Practice car | What it has |
|---|---|
| Engine ECU, `7E0/7E8` | OBD: 0 km/h, engine off, a VIN (`SIMVIN00000000000`), P0133 stored, P0133 and P0301 pending, a made-up freeze frame 0 stored by P0133 (load, coolant, short-term fuel trim, rpm, speed; `clear-codes` erases it), 7 readiness monitors (6 complete), made-up service 06 results for monitors 01, 21 and A2 (one FAIL, one value with a raw scaling). UDS: identification (8 identifiers in `F180-F19F`, one more that refuses a read), identifiers `0600` (3 bytes) and `0602` (2 bytes) writable, `0601` refuses (wants security access), `0620` (2 bytes) refuses a write (conditionsNotCorrect), output `0100`, routine `0203` |
| Gateway, `710/718` | UDS only, outside the OBD ids (found with `--uds11 700-7FF`): identification, one code, identifier `0600` (2 bytes) |
| TP2.0 `01` | Identification, two codes, measuring blocks 001, 002, 003 and 125, supported functions |
| TP2.0 `17` | The same with one code; refuses reads until the `10 89` session, which the tool starts by itself |
| Profile `sim-practice` (made up) | The engine (backup range `0600-062F`), the gateway and both TP2.0 modules (`01` marked for a sweep of groups 1-130); identifiers `0600`, `0602`; names for groups 001 and 002 of `01`; `oil_life` in `0602`; two regeneration rows. What `visit --vehicle sim-practice` reads |
| Made-up regeneration (ADR-0036; profile `sim-practice`, `--sim` only) | Engine routines `0A01` (parked) and `0A02` (driving) start it, `31 02` stops it; while it runs PID 8B's soot trigger falls and PIDs 7C and 78 rise. Coolant 85 °C, fuel 50 % (PIDs 05, 2F) |
| Made-up parking brake (ADR-0040; profile `sim-practice`, `--sim` only) | Engine routine `0B01` opens the made-up calipers, `0B02` closes them (refused when not open); identifier `0B00` reads 01 open, 00 closed |

| Step | Command |
|---|---|
| 1. A first visit in one run | `make sim` (the same as `ARGS="baseline --label practice --uds11 700-7FF --tp20 01-7F"`) |
| 2. Codes, freeze frame, readiness | `make sim ARGS="dtc"`; over the simulated bus: `make sim ARGS="--can sim dtc"` |
| 0. A car visit, the way it is done at a car (ADR-0039): plan, visit, visit again to see "what changed" | `make sim ARGS="visit --vehicle sim-practice --list"`, then `make sim ARGS="visit --vehicle sim-practice"` (twice); over the simulated bus: `make sim ARGS="--can sim visit --vehicle sim-practice"`. The folder is `~/.local/share/obd2tool/sim/visits/` |
| 1. A first visit in one run, without a profile | `make sim` (the same as `ARGS="baseline --label practice --uds11 700-7FF --tp20 01-7F"`) |
| 3. Clear the codes: answer `y` at the prompt; see the readiness monitors reset | `make sim ARGS="clear-codes"` |
| 3a. Monitor test results against their limits (service 06) | `make sim ARGS="obd-tests"`; over the simulated bus: `make sim ARGS="--can sim obd-tests"` |
| 4. One module's codes and what it supports | `make sim ARGS="module-dtc --tp20 17"`, `make sim ARGS="module-functions --tp20 01"` |
| 5. Read identifiers, then change one; undo it with the command it prints | `make sim ARGS="did --tx 7E0 F187 0600"`, `make sim ARGS="write-did --tx 7E0 0600 0A0BFF"` |
| 6. A write the module refuses | `make sim ARGS="write-did --tx 7E0 0601 02"` |
| 7. Drive an output, run a routine | `make sim ARGS="io-control --tx 7E0 0100 FF --seconds 3"`, `make sim ARGS="routine --tx 7E0 start 0203"` |
| 7a. Everything one module answers, saved to one file; twice, then what changed (nothing) | `make sim ARGS="sweep --tp20 01"`, `make sim ARGS="sweep --tx 7E0 --dids F180-F19F"`, `make compare ARGS="/data/sim/snapshots/OLD-sweep-tp20-01.json /data/sim/snapshots/NEW-sweep-tp20-01.json"` |
| 7b. Back up a module, compare two backups, restore (ADR-0034). The car is new on every run, so a restore of an unchanged backup finds nothing to write: edit a value in a copy of the file (for example `0600`'s `hex` to `01 02 03`) to see a plan | `make sim ARGS="backup --tx 7E0 --dids 0600-062F"`, `make sim ARGS="backup --tp20 01"`, `make sim ARGS="backup compare /data/sim/backups/OLD.json /data/sim/backups/NEW.json"`, `make sim ARGS="restore /data/sim/backups/FILE.json --dry-run"`, then without `--dry-run` |
| 8. Approval as an agent records it from a phone (ADR-0013) | `make sim ARGS='approve active-test --owner-said "practice: run the output test"'` |
| 9. The approvals in force; end them | `make sim ARGS="approvals"`, `make sim ARGS="approvals --revoke"` |
| 10. What was done | `ls ~/.local/share/obd2tool/sim/runs/`, `make sim ARGS="provenance show"` |
| 10a. A regeneration: plan, then start; Ctrl-C sends the stop | `make sim ARGS="regen --vehicle sim-practice practice-parked --dry-run"`, then without `--dry-run`; over the simulated bus: `make sim ARGS="--can sim regen --vehicle sim-practice practice-parked"` |
| 10b. A parking brake procedure: steps, then run them; Enter before closing | `make sim ARGS="procedure --vehicle sim-practice --dry-run"`, then without `--dry-run`; over the simulated bus: `make sim ARGS="--can sim procedure --vehicle sim-practice"` |
| 11. Name a measuring block field and see it (under any profile name: the practice car's own profile, `sim-practice`, has no TP2.0 module) | `make sim ARGS='profile add-module audi-q7-2009 engine "Practice engine" --tp20 01 --source practice'`, `make sim ARGS='profile name-field audi-q7-2009 --tp20 01 1 1 "Practice speed" --source practice'`, `make sim ARGS="blocks --tp20 01 1 --vehicle audi-q7-2009"` |
| 11. Name a measuring block field and see it (here under another profile's name, so the practice car's own profile stays as shipped) | `make sim ARGS='profile add-module audi-q7-2009 engine "Practice engine" --tp20 01 --source practice'`, `make sim ARGS='profile name-field audi-q7-2009 --tp20 01 1 1 "Practice speed" --source practice'`, `make sim ARGS="blocks --tp20 01 1 --vehicle audi-q7-2009"` |

- Practice data is kept apart: approvals, run logs, snapshots, logs, the provenance register and the local
  findings files (`sim/vehicles/`) go to `~/.local/share/obd2tool/sim/`. An approval given in practice does not hold on a car, and the other way
  round. Delete that folder to start over.
- The car is new on every run: codes cleared or a value written in one command are back in the next, so
  the undo command of step 5 finds the old value already there. Approvals last between runs (two hours),
  as on a car.
- `--sim` cannot be combined with `--replay` or `--port`. Without `--sim` nothing falls back to the
  simulator: no adapter is an error.

## At the car: reads

Parked, parking brake on; the owner present. Engine off first, then idling. Never while driving.

| Step | Command |
|---|---|
| 1. Plug the adapter into the workstation or laptop; find it | `dmesg | tail`, `make ports` |
| 2. Note the USB chip and device node from `dmesg` in docs/status.md | (first time only) |
| 3. Adapter into the car's OBD-II port, ignition on, engine off | |
| 4. The visit: everything the profile describes, in one run (ADR-0039) | `make run ARGS="visit --vehicle NAME"` (NAME from `make profile ARGS=list`). First `ARGS="visit --vehicle NAME --list"` to see the plan without connecting. It reads ECUs, modules, codes and readiness, each module's codes, monitor test results, the profile's identifiers, measuring blocks and service counters, sweeps of the marked modules and a backup of each module, into `~/.local/share/obd2tool/visits/<time>-NAME/`, and ends with a summary: each step ok, failed or skipped with the reason, the codes, the modules answering, and what changed since the previous visit. A failed step does not stop the rest. Ctrl-C stops and keeps what was saved. `--only dtc,module-dtc` or `--skip sweep,backup` for a short visit; `--sweep` to sweep every module |
| 4a. A step again, or what the profile does not describe yet | The rows below, one command each. Record new modules and identifiers (`profile add-module`, `name-did`, "Recording what was found") so the next visit reads them |
| 4b. No profile yet: a first look in one run (steps 4c-6, 5c, 5h) | `make run ARGS="baseline --label q7"`; VW/Audi: add `--tp20 01-7F` |
| 4c. Adapter, protocol, VIN | `make run ARGS="info"` |
| 5. Supported PIDs per ECU | `make run ARGS="pids"` |
| 5a. ECUs, calibration IDs, CVNs; save the baseline | `make run ARGS="ecus --save"` |
| 5c. Modules on the standard OBD ids (UDS) | `make run ARGS="modules --save"` |
| 5d. VW/Audi: modules over TP2.0 | `make run ARGS="modules --tp20 01-7F --save"`. Only on VW/Audi: it sends on CAN id 0x200. Add `--record /data/FILE.json` (before `modules`) to keep the times and the TP2.0 report of retries and recoveries (ADR-0038) |
| 5e. Other UDS modules | `make run ARGS="modules --uds11 700-7FF"` or `--uds29 00-FF`; these send TesterPresent to ids outside the OBD range, so use them on a car whose make uses those ids |
| 5j. VW/Audi: live data of one module | `make run ARGS="blocks --tp20 01 1 2 3"`; add `--count 0` to keep reading. Compare a few values with something known (battery voltage, coolant temperature cold, idle speed) and note the result in docs/vehicles.md |
| 5k. Everything one module answers, to study later (ADR-0021) | VW/Audi: `make run ARGS="sweep --tp20 01"` (identification, codes, groups 1-255; a few hundred reads to one module). UDS: `make run ARGS="sweep --tx 7E0"` (identifiers F180-F19F); a wider range with `--dids 0000-FFFF` is 65536 reads and takes long: start with a part of it. Engine off, ignition on, the first time. Ctrl-C stops and still saves. The file is in `~/.local/share/obd2tool/snapshots/` and may hold the VIN; the screen does not show it |
| 5l. Two sweeps of one module: what changed | `make compare ARGS="/data/snapshots/OLD-sweep-tp20-01.json /data/snapshots/NEW-sweep-tp20-01.json"`. Measuring block values are live data, so most differ; groups and identifiers that appeared or disappeared are the finding |
| 5g. VW/Audi: what one module supports | `make run ARGS="module-functions --tp20 01"`; note the raw answer in docs/vehicles.md |
| 5l. Volvo modules (ADR-0050) | `make run ARGS="modules --volvo --save"`: tries Volvo module numbers 1600-16FF, 1800-18FF and 1A00-1AFF on 29-bit ids and reads each one's identification (about 2 minutes); one module: `--volvo 1630`. Then `module-dtc --tx 1DD01630` (engine) and `did --tx 1DD01630 F187`. The adapter switches to 29-bit ids for these and back for OBD-II; it says so if it refused `ATM0` |
| 5k. How one module talks (ADR-0049) | `make run ARGS="probe --tx 7E0 --tp20 01 --save"`: UDS, KWP2000 on plain ISO-TP, and TP2.0 at 01, identification reads only. If it says KWP2000 on ISO-TP, use `--kwp-tx 7E0` in place of `--tp20` with `module-dtc`, `blocks` and `module-functions` |
| 5f. One module's codes or identifiers | `make run ARGS="module-dtc --tx 7E0"`, `module-dtc --tp20 01`, `did --tx 7E0 F187 F189`, `did --tp20 22 F187` |
| 5b. Later visits: what changed since the baseline | `visit` prints it; by hand: `make compare ARGS="/data/visits/OLD/ecus.json /data/visits/NEW/ecus.json"` or two `snapshots/` files (no adapter needed) |
| 5h. Add the new snapshots to the register | `make provenance ARGS="add /data/snapshots/NEW-ecus.json /data/snapshots/NEW-modules.json --label q7"`, then `ARGS="show"` (no adapter needed) |
| 5i. Say where a module came from | `make provenance ARGS="set-origin --label q7 7E8 original --note 'build sheet'"`. Ids with a space need quotes: `'tp20 01'` |
| 6. Codes, freeze frame and readiness | `make run ARGS="dtc"`. "Since codes were last cleared" shows the counters a clear restarts (PIDs 21, 30, 31, 4D, 4E, the ones the ECU answers); `clear-codes` saves them to its run log first |
| 6a. Monitor test results (service 06, ADR-0035): what each emissions monitor measured last, against its limits | `make run ARGS="obd-tests --save"`. A FAIL is a test outside its limits on the last run of that monitor, not a code: compare with `dtc`. Results only exist for monitors that have run since the codes were cleared. Values shown `(raw)` have a scaling with one source only; `?` means the unit and scaling id is not in the data file. Manufacturer TIDs (no standard name) mean what the maker's own table says (GM publishes one) |
| 7. Start the engine, idle; live values | `make run ARGS="live"` |
| 7a. Diesel: EGR, boost, exhaust temperatures, particulate filter, NOx, DEF (the standard PIDs the car lists; ADR-0023) | `make run ARGS="live --pids diesel"`; to keep them, `log --pids diesel`. `not supported` is the ECU saying it has no such sensor. Not checked on a car yet: compare a few values with something known before trusting them |
| 8. Log a few minutes | `make run ARGS="log --count 120"` |
| 9. Record a session for test fixtures | `make run ARGS="--record /data/q7-info.json info"` (lands in `~/.local/share/obd2tool/`) |

## Over a CAN interface (`--can`, ADR-0028)

Not yet run on hardware (status F29). Every command works as with the adapter; the guard and approvals are
the same.

| Want to | Do |
|---|---|
| Bring the interface up | `sudo ip link set can0 up type can bitrate 500000` (the car's bit rate; unverified per car). Add `listen-only on` for a controller that must never acknowledge or send |
| Read the car | `make can CAN=can0 ARGS="info"`, then any command (`dtc`, `modules`, `did --tx 7E0 F187`, ...) |
| A car that uses 29-bit OBD ids | add `--can-29bit` after the interface: `make can CAN="can0 --can-29bit" ARGS=info` |
| Practise | `make sim ARGS="--can sim info"` (the practice car on a simulated bus) |

## Bus traffic (ADR-0029)

For finding out what the normal traffic on a bus means. Recording only receives. Captures stay in
`~/.local/share/obd2tool/captures` (a bus can carry the VIN): never copy one into the repo.

| Want to | Do |
|---|---|
| Record traffic | `make can CAN=can0 ARGS="bus record --seconds 30"`; with only the adapter: `make run ARGS="bus record --elm --seconds 30"` (ADR-0048; drops frames on a busy bus) |
| See which ids exist and which bits change | `make bus ARGS="summary /data/captures/FILE.log"` |
| Find the message for one thing | Record once with nothing touched, once while operating it (a window switch, a lamp), then `make bus ARGS="diff /data/captures/BEFORE.log /data/captures/AFTER.log"` |
| Write down what was found | A definitions file outside the repo (format: ADR-0029, example `src/obd2tool/data/bus/sim-practice.toml`), every row with `source` and `verified`; into the repo by hand once read through |
| Decode a capture | `make bus ARGS="decode /data/captures/FILE.log --defs /data/bus/NAME.toml"` |
| Check a remote start's conditions | `make bus ARGS="start-check /data/captures/FILE.log --defs /data/bus/NAME.toml"`; exit 0 only if every condition holds |
| Jetta: does the OBD port carry the engine bus? | Engine running: `make run ARGS="bus record --elm --seconds 30"`, then `make bus ARGS="decode /data/captures/FILE.log --defs vw-jetta-tdi-2013-opendbc"`. `Motor_` messages: the port carries it, no tap needed. Only diagnostic ids or nothing: the gateway filters it; tap the engine bus at the gateway (status F28) |
| Practise all of it | `make sim ARGS="--can sim bus record"` (or `ARGS="bus record --elm"`), then the commands above with `--defs sim-practice` |
| Decode with opendbc's definitions (ADR-0037, unverified) | `make bus ARGS="decode /data/captures/FILE.log --defs ram-2500-2022-opendbc"` (or `vw-jetta-tdi-2013-opendbc`, `audi-q5-2011-opendbc`); `make bus ARGS="defs ram-2500-2022-opendbc"` lists every message and signal |
| Import a DBC file | Put it under the data directory, then `make bus ARGS="import-dbc /data/FILE.dbc --source 'WHERE IT IS FROM' --out /data/bus/NAME.toml"`; every row comes out unverified, skipped signals are listed in the file header |

### What an engine swap loses (ADR-0046)

For the Jetta's 2.0 TDI and its ECU going into the Bronco II: which messages the engine ECU (`Motor` in
opendbc's vw_pq) reads from modules that will not be there. Every row is opendbc's, unverified; most senders
in vw_pq are inferred from the message name (`[sender inferred]`, ADR-0046), and vw_pq gives no cycle times.

| Want to | Do |
|---|---|
| See the modules a file names | `make bus ARGS="deps vw-jetta-tdi-2013-opendbc"` (sends, of which inferred, reads) |
| See what the engine ECU sends and reads | `make bus ARGS="deps vw-jetta-tdi-2013-opendbc --module Motor"`: "Receives" are the messages with a signal naming `Motor` as reader; "Might receive" are messages naming no reader at all |
| See what the swap loses | `make bus ARGS="deps vw-jetta-tdi-2013-opendbc --module Motor --missing ABS,KOMBI,Gateway,Airbag,Lenkwinkel,Lenkhilfe,EPB,Klima"` (the modules that stay behind; module names as the first command lists them). Messages from no named sender (`GRA`, `MSG_*`, `BSG_*`, ...) are listed by `--module` alone, under "no sender named" |
| The same for the Q5's engine (MLB, real ECU names) | `make bus ARGS="deps audi-q5-2011-opendbc --module Motor_EDC17_D4"` |
| Practise on the made-up swap | `make sim ARGS="--can sim bus record --sim-model swap --out /data/sim/full.log"`, then `ARGS="--can sim bus record --sim-model swap --sim-missing sim_gearbox --out /data/sim/cut.log"`; `make bus ARGS="diff /data/sim/full.log /data/sim/cut.log"` shows the missing id and the made-up engine's fault byte; `make bus ARGS="deps sim-swap --module sim_engine --missing sim_gearbox"` |
| Check a finding against the car | Record the engine ECU on the bench or in the Jetta (`bus record`), then `bus decode --defs vw-jetta-tdi-2013-opendbc`; a sender or receiver seen on the car goes in a local definitions file with `verified = true` (ADR-0022) |

### Re-importing from opendbc (ADR-0037)

The committed files come from opendbc at commit `8bbfd0aadb05de414e01632c0378d71f822ae69f`. To move to a newer
commit: clone github.com/commaai/opendbc into `~/.local/share/obd2tool/opendbc`, check out the commit, check
`LICENSE` is still MIT, and read `opendbc/car/chrysler/values.py` and `opendbc/car/volkswagen/values.py` for
the vehicles and years each file is listed for.

| File | From | Notes |
|---|---|---|
| `ram-2500-2022-opendbc.toml` | `opendbc/dbc/chrysler_ram_hd_generated.dbc` | Not in the opendbc repo as a file: opendbc's generator builds it (`python3 opendbc/dbc/generator/generator.py` in the checkout) from `generator/chrysler/chrysler_ram_hd.dbc` and `_stellantis_common.dbc` |
| `vw-jetta-tdi-2013-opendbc.toml` | `opendbc/dbc/vw_pq.dbc` | Add `--sender-rules src/obd2tool/data/bus-senders/vw-pq.toml` (ADR-0046): vw_pq names 6 senders, the rules infer the rest from the names |
| `audi-q5-2011-opendbc.toml` | `opendbc/dbc/vw_mlb.dbc` | |

For each: `make bus ARGS="import-dbc /data/opendbc/opendbc/dbc/FILE.dbc --vehicle VEHICLE --bus 'opendbc pt' --source 'opendbc@COMMIT opendbc/dbc/FILE.dbc, MIT' --out src/obd2tool/data/bus/VEHICLE-opendbc.toml --note '...'"`,
with the same `--note` lines as the file's header (what opendbc lists it for), updated. Then the counts in
`tests/test_dbc.py`, `make test`, and a read of the diff before committing.

## Telemetry and firmware tables (ADR-0027)

| Want to | Do |
|---|---|
| Generate the C header for the board's firmware | `make gen-c` (writes `build/obd2tool_pids.h`; `OUT=` for another path inside the repo folder); the header names the data file's SHA-256 |
| Log readings in the truck_computer log's format | `make run ARGS="log --format truck --pids diesel"` → `logs/<time>-obd.csv` |
| Read the OBD lines of a log the board uploaded | `obd2tool telemetry decode FILE` (in `make shell`, or with the file under the data directory) |

## Firmware and calibration files (ADR-0042)

Offline; no adapter. Put the files in `~/.local/share/obd2tool/firmware/` (`/data/firmware/` in the
container); they stay out of the repo (`.gitignore` lists the extensions).

| Want to | Do |
|---|---|
| See what a file is: size, hashes, format, entropy, part and software numbers | `make fw ARGS="info /data/firmware/FILE.bin"` (`--strings` for every string; `--base 80000000` for a raw file's load address) |
| Check a file against what the car reports | `make run ARGS="ecus --save"`, then `make fw ARGS="info /data/firmware/FILE.bin --snapshot /data/snapshots/TIME-ecus.json"`: where each calibration ID sits, and which CVN a CRC-32 matches. Add `--range START-END` for a calibration area. A match is unverified; no match says nothing |
| See what changed between two files | `make fw ARGS="compare /data/firmware/OLD.bin /data/firmware/NEW.bin"` (`--regions 50` for more) |
| Turn a HEX or S-record into a binary, or back | `make fw ARGS="convert /data/firmware/FILE.hex /data/firmware/FILE.bin"`; `--range 8000-FFFF` for part; `--to srec` or a `.s19`/`.s37` name for S-records |
| Look inside an ODX file | `make fw ARGS="info /data/firmware/FILE.odx"`, then for a plain block `convert FILE.odx OUT.bin --odx-block ID` |

## Programming a module and backing up its memory (`flash`, `fw read`, ADR-0043)

Built and tested on the simulator only. The runner is generic UDS; what a real module needs (its key
algorithm, flash files, block sizes, routines) is listed in status F37. Over an ELM327 a request is one CAN
frame (7 bytes), so real images go over the raw CAN link: `make can CAN=can0 ARGS="flash ..."`. Plans and
images go in `~/.local/share/obd2tool/plans/` (`/data/plans/` in the container), outside the repo.

| Want to | Do |
|---|---|
| Write a plan | `make run ARGS="plan /data/plans/NAME.json --new --name NAME --tx 7E0 --identity F187=PART --identity F189=SOFTWARE --image /data/plans/app.bin@ADDR --algorithm ALG"` (more options: docs/configuration.md). Prints the plan and its SHA-256 |
| Check a plan and its images, nothing connected | `make run ARGS="flash --plan /data/plans/NAME.json --dry-run"` (or `obd2tool plan FILE`) |
| Back up the module first (needed by `flash`) | `make can ARGS="fw read --plan /data/plans/NAME.json"`: the plan's `backup` ranges, read twice; or `fw read --tx 7E0 --address ADDR --size SIZE --algorithm ALG`. Stored in `firmware/backups/` only if both reads match |
| Flash | `make can ARGS="flash --plan /data/plans/NAME.json"`: the plan, the identity check, the backup found, the `programming` approval, then type the plan's name. Progress per 10 %; identity after |
| Flash through an agent | Tell the agent; it records `approve programming --owner-said "..."` and runs `flash --plan FILE --confirm SHA256` with the digest the plan shows (ADR-0013) |
| A module with another identity, or no backup | Add `--force` (the confirmation is bound to what the module reports) |
| The run stopped | The screen and `runs/*-programming-report.json` say the step, the block, counter, address and bytes acknowledged. Run the same `flash` command again: it starts from the sessions and erases and writes every block, after a new confirmation |
| Read back what was written | `fw read --tx ID --address ADDR --size SIZE --algorithm ALG`, then `make fw ARGS="compare /data/firmware/backups/FILE.bin /data/plans/app.bin"` |
| Practise | The practice car has a made-up bootloader at 6E0 (F187 `SIM-BOOT-PART-01`, F189 `SIM-BOOT-SW-0001`, 4 KiB at 0x8000, key algorithm `sim`). `make sim ARGS="fw read --tx 6E0 --address 8000 --size 1000 --algorithm sim"` stores its image under `sim/firmware/backups/`; copy that `.bin` to `sim/plans/app.bin`, write a plan with `--tx 6E0 --identity F187=SIM-BOOT-PART-01 --identity F189=SIM-BOOT-SW-0001 --image /data/sim/plans/app.bin@8000 --algorithm sim`, then `make sim ARGS="--can sim flash --plan /data/sim/plans/NAME.json"`. A new practice car is made for every run, so `fw read` and `flash` do not share state there (the tests do) |

## Ram: enabling factory remote start (unverified; Ram profile facts "remote start: ...")

Owners report the remote start logic is in the truck and only switched off. All with the gateway bypass cable.

| Step | Command / action |
|---|---|
| 1. Find the body computer | `make run ARGS="modules --save"`; read `F132` (part number) at each answering id with `did` |
| 2. Back it up | `make run ARGS="backup --tx ID --extended --dids 0000-FFFF"` (long: narrow the range once you know where it answers) |
| 3. Is there a hood switch? | Open the hood with the key on: a hood-ajar message or a change in a `bus record --elm` capture says yes. No: fit a latch switch or the resistor (Ram fact "remote start: hood switch") |
| 4. Record a normal key start | `bus record --elm --seconds 30 --out /data/captures/ram-keyoff.log`, then key on, then a start through the Wait To Start light (one file each), then `make bus ARGS="diff BEFORE AFTER"` |
| 5. The change | Either with JScan or AlfaOBD ("VehConfig 1 - Remote Start Present = Yes"), then step 2 again and `make compare ARGS="OLD NEW"`: the identifier and bits that changed are the finding (record it with `profile add-did`, ADR-0022). Or, once those are known, `write-did` under the `coding` approval (ADR-0014) |
| 6. The fob | A fob with the remote start button programmed to the RF hub: JScan or a dealer (not this tool) |
| 7. If it beeps once and doesn't start | Drive over 30 mph once; or restore and align the proxi configuration (Ram fact "remote start: body computer proxi configuration") |

## Sending your own requests (`send`, ADR-0031)

| Want to | Do |
|---|---|
| Read something no command reads | `make run ARGS="send --tx 7E0 22F190"` (reads go at once, no approval) |
| Change something by hand | `make run ARGS="send --tx 7E0 1003 2E060001"`: the requests in order, here an extended session then a write. Asks for `raw` once per session; the old value of a written identifier is printed with an undo |
| VW/Audi KWP2000, or UDS inside TP2.0 | `send --tp20 01 HEX...`, `send --tp20 01 --uds HEX...` |
| An OBD-II broadcast | `send --obd 04` (the first byte is the service) |
| Change the adapter's own settings | `send --at "ATPP 0C SV 08"` (ADR-0032). Unplug the adapter or `send --at ATZ` before the next command |
| Approve `raw` through an agent | Tell the agent; it runs `approve raw --owner-said "..."` (ADR-0013) |
| Flash a module | From a plan: `flash` (above, ADR-0043). By hand: `send` takes 34/36/37 like anything else (the owner, 2026-12-03); a failure part way can leave the module unable to start |

## VW/Audi KWP2000 by hand: login, basic settings, adaptation, coding, output tests (ADR-0044)

The requests are in `data/vag_kwp2000_requests.toml`, all unverified: one source, kw1281test, written for
Bosch EDC16 over K-line (login also OpenHaldex-C6, over TP2.0). Each goes with
`make run ARGS="send --tp20 ADDR HEX..."` under the `raw` approval; `send` shows which row a request fits
before it goes. Hex below with spaces for reading; type it without. GG: basic settings group, CH: adaptation
channel, HI LO: adaptation value, WSC: the 6-byte workshop code, SW: the 4 ASCII software version bytes and
CC CC CC: the coding.

| Function | Requests to type, in order | Answers the source gives |
|---|---|---|
| Login | `27 03`, then `27 04` + the key: seed + login code as a 32-bit big-endian sum (seed `12 34 56 78`, code 12233 = `2F C9`: key `12 34 86 41`) | `67 03` + 4-byte seed; `67 04` |
| Basic settings | Start `31 B8 00 GG`; read values `31 BA 00 GG` (repeat); stop `32 B8 00 GG` | `71 BA 00 GG STATUS` + 3-byte cells (formula id, a, b) |
| Adaptation: read a channel | `31 B8 00 00`, `31 B8 01 03`, `31 B9 01 03 CH`, `31 BA 01 03`; leave with `32 B8 01 03` | `71 BA 01 03 STATUS 03 HI LO ...` |
| Adaptation: test, then save | After the read: `31 B9 01 03 HI LO` (test, not saved), `31 BB 01 03 HI LO` + WSC (save), `32 B8 01 03` | Not given |
| Short coding | Read `1A 9B` first (part number 12 bytes, SW 4, `03`, coding 3, WSC 6); then `3B 9A` + WSC + SW + `03` + CC CC CC, the SW copied from that answer | Not given by the source |
| Output tests | `31 B8 01 02` (enter), `31 B9 01 02` (next output, repeat), `31 BA 01 02` (which output), `32 B8 01 02` (end) | Not given |
| Older modules on KW1281 (K-line) | A different protocol (blocks 2B, 28, 21/22/2A, 10, 04); obd2tool does not speak it | |

What worked, and on which module, goes into the row (`verified = true`, the car and date in `source`) and
docs/vehicles.md.

## Service intervals (ADR-0030)

| Want to | Do |
|---|---|
| See a vehicle's service counters | `make run ARGS="service --vehicle NAME"` (reads only; works through the Ram's gateway) |
| Find where a counter is kept (no published identifier) | 1. `make run ARGS="sweep --tx 7E0 --extended --dids 0000-FFFF"` (every identifier of the module; long: tens of thousands of reads. Narrow the range once you know where things are). 2. Reset the counter the way the owner's manual says (dash menu). 3. The same sweep again. 4. `make compare ARGS="/data/snapshots/FIRST.json /data/snapshots/SECOND.json"`: the identifier that jumped is the counter. Repeat on the instrument cluster if the engine has none |
| Record it | `make profile ARGS='add-service NAME --tx 7E0 DID oil_life --unit % --verified'`; add `--scale`/`--offset` if the raw number is not the value |
| Record how it resets, once known | the same command with `--reset-write HEX` (the bytes the identifier holds after a reset) or `--reset-routine RID`; say where that comes from with `--source` |
| Reset a counter | `make run ARGS="service-reset --vehicle NAME oil_life"` (`--value HEX` to write your own value): shows the value now and what will be written, asks for the approval (`coding` for a write, `active-test` for a routine), reads back. Check the dash afterwards the first time |
| Ram: identify the modules | `make run ARGS="did --tx 7E0 F132 F195"` (engine), `did --tx 7E1 F132 F195` (transmission; address from other FCA vehicles), then `did --tx 742 --rx 4C2 F132` (cluster), `--tx 744 --rx 4C4` (airbag), `--tx 747 --rx 4C7` (ABS), `--tx 753 --rx 4D3` (radar), `--tx 761 --rx 4E1` (steering), each `F132`. Add `--extended` to one that refuses. Addresses and identifiers from opendbc, unverified |
| Ram: oil life and soot in the engine computer | The oil life is in the ECM on Cummins trucks (a bulletin for the 4500/5500); no identifier is known. `make run ARGS="sweep --tx 7E0 --extended --dids 0000-FFFF"` (a forum says the engine answers enhanced identifiers only in a session), or a part such as `--dids 8000-81FF` first (the ScanGauge DPF identifiers sit there). Then the sweep, reset, sweep, compare steps above for the oil-life counter |
| Practise | `make sim ARGS='profile add-module audi-q7-2009 sim-engine "Engine" --tx 7E0 --source practice'`, `make sim ARGS='profile add-service audi-q7-2009 --tx 7E0 0602 oil_life --unit % --reset-write 0064 --source practice'`, then `make sim ARGS="service --vehicle audi-q7-2009"` and `service-reset` |

## DPF regeneration (ADR-0036)

No start request is known for any
car yet (status F33): today `regen` shows the readings, the conditions and the documented procedure.

| Want to | Do |
|---|---|
| See a vehicle's procedures | `make profile ARGS="show NAME"` (section "Regeneration") |
| Record a procedure found | `make profile ARGS='add-regen NAME ROW --module engine --mode parked --procedure "TEXT" --start "HEX..." --stop "HEX..." --source "TEXT"'`; every `[[regen]]` key is an option (docs/configuration.md). A new ROW name only: a name the profile has is refused, so to change a row, edit it in the local file (or the packaged profile) by hand and run `make profile ARGS=check` |
| Practise recording one | `make sim ARGS='profile add-regen audi-q7-2009 practice --module engine --mode parked --procedure "made up" --source practice'` after `profile add-module audi-q7-2009 engine "Engine" --tx 7E0 --source practice`; `make sim ARGS="regen --vehicle audi-q7-2009 practice --dry-run"` |
| Watch soot and temperatures, check the conditions | `make run ARGS="regen --vehicle ram-2500-2022 --watch"`; Jetta: `regen --vehicle vw-jetta-tdi-2013 regeneration-while-standing --watch` (blocks 099, 108, 241 over TP2.0). Reads only |
| Ram: find the start request | With the bypass cable fitted and a CAN interface on the bus, `make can CAN=can0 ARGS="bus record --seconds 120"` while AlfaOBD starts "Particulate filter regeneration"; find its requests to 7E0 in the capture; put them in the row's `start`/`stop` with the source |
| Jetta: find the start request | The Ross-Tech steps by hand with `make run ARGS="send --tp20 01 HEX..."` under the `raw` approval (the KWP requests are status F17); what worked goes in the row's `start` |
| Start one, once the row has a start request | `make run ARGS="regen --vehicle NAME ROW --dry-run"` first; then without `--dry-run`: conditions checked (`--force` overrides), the approval, readings live; Ctrl-C sends the stop request |
| Driving regeneration | Only a row with `mode = "driving"` starts while the vehicle moves (ADR-0036); the targets (speed, rpm) show `IN BAND` or `not now`. |
| What was done | `~/.local/share/obd2tool/runs/*.jsonl`: the requests, the answers, every round of readings |

## Maintenance procedures: parking brake, ABS bleed (ADR-0040)

No request is known for any car yet (status F35): today `procedure` shows the documented procedure, its
conditions and its steps. The Q7 (4L) has a pedal parking brake: no electronic step for a rear pad change.

| Want to | Do |
|---|---|
| See a vehicle's procedures | `make profile ARGS="show NAME"` (section "Procedures"); `make run ARGS="procedure --vehicle audi-q5-2011"`, `ARGS="procedure --vehicle ram-2500-2022 abs-bleed"` |
| Q5: find the requests | `make run ARGS="modules --tp20 53-53"` (does the module answer, KWP or UDS), then the basic settings groups 007, 006 and 010 by hand with `make run ARGS="send --tp20 53 HEX..."` under the `raw` approval (the KWP requests are status F17), or a `bus record` capture while VCDS or OBDeleven runs them; what worked goes in the row's steps with the source |
| Ram: find the requests | With the bypass cable fitted and a CAN interface on the bus, `make can CAN=can0 ARGS="bus record --seconds 300"` while AlfaOBD (or another tool) runs the ABS bleed; find its requests to 747 in the capture; put them in the row's steps with the source |
| Practise | `make sim ARGS="procedure --vehicle sim-practice --dry-run"`, then without `--dry-run`: answer `y` at the approval, press Enter at step 4 |
| Run one, once the row has requests | `make run ARGS="procedure --vehicle NAME ROW --dry-run"` first; then without `--dry-run`: parked check (engine off unless `--idle`), the approval, the steps in order with Enter where the row pauses; a refused request stops it, Ctrl-C stops at the current step |
| What was done | `~/.local/share/obd2tool/runs/*.jsonl`: every step's requests and answers, and where it stopped |
## Bench: the 2013 Jetta TDI engine computer (ADR-0045)
The Jetta is totaled but still together and mostly working: run these steps on the car first, then on the bench. Its 2.0 TDI and engine computer (spares on hand) go into the Bronco II
swap. The profile is `vw-jetta-tdi-2013`. Changes on the bench need the same approval as on a car (RO-10).

| Step | Do |
|---|---|
| 1. Read each engine computer's label | Bosch number (0 281 0xx xxx), VW part number (03L906019xx or 03L906018xx), hardware and software numbers. One row per ECU in docs/vehicles.md, "2013 Jetta 2.0 TDI on the bench" |
| 2. Harness | Supply, ignition feed and the CAN pair to an OBD socket, from the owner's wiring diagram (no public pinout found). The adapter goes in the socket as at a car |
| 3. See the plan | `make run ARGS="visit --vehicle vw-jetta-tdi-2013 --list"` |
| 4. The visit | `make run ARGS="visit --vehicle vw-jetta-tdi-2013"`, ignition on. Folder and summary as at a car (ADR-0039) |
| 5. Which protocol | `make run ARGS="modules --save"` (UDS on 7E0-7E7) and `ARGS="modules --tp20 01-01 --save"`; whichever answers settles the profile's protocol row (status F36) |
| 6. Identification | UDS: `make run ARGS="did --tx 7E0 F187 F189 F19E"` (part number, software version, data set); inside TP2.0: `did --tp20 01 F187`. Record with `profile name-did` ("Recording what was found") |
| 7. Configuration backup | `make run ARGS="backup --tx 7E0"` or `ARGS="backup --tp20 01"`; files stay in `~/.local/share/obd2tool/backups/` |
| 8. Each spare | Steps 1, 4-7 with each spare ECU on the harness; `make compare` between their snapshots |


The 1987 Bronco II has no OBD-II port; the adapter is not used. The engine computer flashes its codes
when the self-test input is grounded. Everything below is from public sources (`make eec4 ARGS=howto`
prints it with the sources); nothing has been checked on the truck yet. KOEO and memory codes need only
the key on, so they can be read while the truck doesn't start.
| See the steps, connector and timing | `make eec4 ARGS=howto` |
| See every code this engine can send | `make eec4 ARGS=codes` (`ARGS="codes --test KOEO"` for one test) |
| Read KOEO and memory codes | Jumper from STI (the single-wire pigtail) to SIG RTN in the six-cavity self-test connector (passenger side, engine compartment); analog voltmeter, + to battery positive, - to STO; key ON, engine off. Ignore the fast flicker at the start. Count the sweeps: a pause between digits, a longer pause between codes; about 6 s, one sweep, 6 s, then the memory codes |
| Decode what was counted | `make eec4 ARGS="decode KOEO 21 63 10 14"`: before 10 on-demand, after it memory; `11` is pass |
| Read KOER codes (once the engine runs, after KOEO passes) | Same hookup, start the engine: 3 sweeps (engine id); press the brake once and turn the wheel a quarter turn; at the single goose sweep open the throttle quickly half way and release; then the codes. `make eec4 ARGS="decode KOER 3 1 12"` |
| Decode a recording | Time the pulses (`decode KOEO --durations 0.5,0.5,0.5,2,0.5,...`, on and off in turn), or log the STO pin to a CSV of `timestamp,level` under `~/.local/share/obd2tool/`: `make eec4 ARGS="decode KOEO --pulses /data/sto.csv"`. The first line shows the digits read and the thresholds used |
| Clear the memory codes | Start KOEO and pull the jumper once the codes begin (disconnecting the battery also clears them, and can store 15 or 19) |
| Record what was seen | The codes, the test and the timing (digit and code gaps) in docs/vehicles.md, "Bronco II EEC-IV self-test": the first reading verifies the hookup and the timing |

## Recording what was found (ADR-0022)

Findings go to a private file per vehicle, `~/.local/share/obd2tool/vehicles/NAME.toml` (printed as
`/data/vehicles/NAME.toml` under `make`), which is laid over the profile in the repo. No adapter is needed.
NAME is a profile name from `make profile ARGS=list`; the module ids, names and numbers below are examples.

| Step | Command |
|---|---|
| 1. Add a module that answered (once per module) | `make profile ARGS='add-module NAME engine "Engine" --tp20 01 --verified'`; UDS: `--tx 7E0` instead of `--tp20 01` |
| 2. Name a measuring block field (here group 1, field 1) | `make profile ARGS='name-field NAME --tp20 01 1 1 "WHAT IT IS" --verified'` |
| 3. A guess, not yet checked: give the source, leave out `--verified` | `make profile ARGS='name-field NAME --tp20 01 1 2 "WHAT IT MAY BE" --source "where the guess comes from"'` |
| 4. Name an identifier | `make profile ARGS='name-did NAME --tx 7E0 0600 "SHORT NAME" --meaning "what it sets" --verified'` |
| 5. See the names while reading | `make run ARGS="blocks --tp20 01 1 --vehicle NAME"`; `did --tx 7E0 0600 --vehicle NAME` |
| 6. See everything, each row marked `repo` or `local` | `make profile ARGS="show NAME"` |
| 7. Check the files (also after editing one by hand) | `make profile ARGS=check` |
| 8. Confirm a guess later | Repeat the command with `--verified`: it replaces the row and prints the old one |

`--verified` means read from the car or confirmed by the owner; its source defaults to "the car, <today's
date>". Facts, outputs, routines and security access rows, and removing a row, are done by editing the
file; then run step 7. The commands rewrite the file: rows are kept, comments are not. Moving findings into
the repo: [vehicles.md](vehicles.md).

## At the car: changes (ADR-0011)

Parked, engine off (or `--idle` where the operation allows it). The first change of a kind on a vehicle asks
for approval at the terminal; it then holds for two hours on that vehicle. From a phone: tell the agent what
to do; it records your words with `approve` and runs the change (ADR-0013).

| Step | Command |
|---|---|
| See the codes and freeze frame first | `make run ARGS="dtc"` |
| Clear the emissions ECUs' codes | `make run ARGS="clear-codes"` |
| Clear one module's codes | `make run ARGS="clear-codes --tx 7E0"` or `clear-codes --tp20 01` |
| Approve ahead of time | `make run ARGS="approve coding"` |
| Change one UDS identifier (coding) | `make run ARGS="write-did --tx 7E0 0600 0A0BFF"`: shows now and new, reads back, prints the undo command |
| Drive an output for a few seconds | `make run ARGS="io-control --tx 7E0 0100 FF --seconds 3"`: control is returned afterwards |
| Run a module routine | `make run ARGS="routine --tx 7E0 start 0203"`, then `results` or `stop` |
| Back up one module's configuration (reads only, ADR-0034) | `make run ARGS="backup --tx 7E0 --dids 0600-06FF"` (UDS; give the ranges a sweep or the profile found; `--vehicle NAME` adds the profile's identifiers); VW/Audi: `make run ARGS="backup --tp20 01"`. Saved under `backups/`; may hold the VIN, keep it out of the repo |
| What changed in a module since a backup | Take a new backup, then `make compare ARGS="/data/backups/OLD.json /data/backups/NEW.json"` |
| Put a UDS module's configuration back | `make run ARGS="restore /data/backups/FILE.json --dry-run"` first: what differs, what is skipped and why. Then without `--dry-run`: the `coding` approval, one write per identifier, read back, undo commands printed. A module with other part or software numbers is refused unless `--force` |
| Write an identifier `restore` skipped (identification, VIN, another length) | The `send --tx ... 2E...` command it prints, under the `raw` approval (ADR-0031) |
| See or end the approvals in force | `make run ARGS="approvals"`, `approvals --revoke` |
| What was done | `~/.local/share/obd2tool/runs/*.jsonl` |

A recording is read by a person before it is copied into `tests/fixtures/`, with the car named in its
`description`.

## The app and the laptop kiosk (ADR-0051)

The obd2tool app is a full-screen scan screen. It runs the tool's own read commands (`info`, `dtc`, `ecus`,
`obd-tests`, `live`, `visit`) through `obd2tool serve`, a local API on 127.0.0.1:8765. Changes and approvals
still happen at a terminal.

| Step | Command |
|---|---|
| Try it on the practice car | `make serve SIM=1`, then in another terminal `make app-linux` and `apps/obd2tool_app/build/linux/x64/release/bundle/obd2tool_app` |
| With the adapter | Plug it in, then `make serve` (it takes the adapter in `/dev/serial/by-id/`, or `DEVICE=`) |
| App tests | `make app-test` |
| Install the kiosk boot on the laptop (Fedora) | `sudo dnf install cage`, `make app-linux` (or copy the bundle into `apps/obd2tool_app/build/linux/x64/release/bundle/`), then `sudo apps/linux/kiosk/install.sh` |
| Boot into it | Reboot and pick "obd2tool kiosk (KERNEL)" in the boot menu. The normal entry stays the default |
| Try it without rebooting | `sudo systemctl isolate obd2tool-kiosk.target`; back with `sudo systemctl isolate graphical.target` |
| Leave the kiosk | Ctrl+Alt+F2 for a text login, then `sudo systemctl isolate graphical.target`, or reboot |
| Battle Station button | `OBD2TOOL_BS_URL=https://...` in `/etc/obd2tool/kiosk.env`, then `sudo systemctl restart obd2tool-kiosk` |
| After rebuilding the app | `sudo apps/linux/kiosk/install.sh` again (it copies the bundle to `/opt/obd2tool-app`) |
| Remove it all | `sudo apps/linux/kiosk/install.sh --remove` |

## The phone as the adapter (relay over the tailnet, ADR-0052)

| Step | Command |
|---|---|
| On the workstation, once (runs until stopped, restarts with Docker) | `make relay-up`; stop with `make relay-down` |
| Check it | `curl -s http://127.0.0.1:8765/api/health` (`"adapter": null` until a phone connects); `cat ~/.local/share/obd2tool/relay.json` |
| Build the Android app | `make app-android`, then install `apps/obd2tool_app/build/app/outputs/flutter-apk/app-release.apk` on the phone (allow installing from that source) |
| On the phone | Tailscale on; pair the ELM327 in Android's Bluetooth settings (PIN often 1234 or 0000); in the app, Adapter: check the workstation address, pick the adapter, **Connect** |
| Scan from the phone | The Scan tab: the same commands as the laptop, run on the workstation through the phone's adapter |
| Anything else through the phone's adapter, at the workstation (approvals as usual) | `make relay-run ARGS="dtc"` (any command; `--port` is set for you) |

## Troubleshooting

| Symptom | Likely cause | Do |
|---|---|---|
| Phone: "Connecting to the workstation..." then a timeout | Tailscale off on the phone, the relay not running, or the tailnet grant not applied (`~/tailscale` ADR-0004) | Tailscale on; `make relay-up`; `docker logs obd2tool-relay-relay-1` |
| Phone: "another phone is connected" | One phone at a time | Disconnect the other, or `make relay-down && make relay-up` |
| Phone: "read failed, socket might closed" on Connect | The adapter is off, out of range, or held by another app | Ignition on, close other OBD apps, try again |
| App or API: "No phone is connected to the relay" | The bridge is not connected | Adapter tab: **Connect** |
| App: "obd2tool serve is not running at http://127.0.0.1:8765" | The server is not started, or is still building its image | `make serve`; in the kiosk: `journalctl -u obd2tool-serve -e` |
| App: "No adapter" | The adapter was plugged in after the server started | Plug it in, then **Find adapter** (the server restarts and looks again) |
| App: "a run is still going: stop it first" | One run at a time: there is one adapter | **Stop**, or wait for it to finish |
| Kiosk entry missing from the boot menu | Installed before the current kernel, or the plugin is missing | `sudo /usr/local/libexec/obd2tool-kiosk-entry add $(uname -r)` |
| Kiosk boots to a black screen or a text console | cage or the app failed | Ctrl+Alt+F2, log in, `journalctl -u obd2tool-kiosk -e` |
| `flash`/`fw read`: "This link sends a request of 7 bytes at most" | An ELM327 sends one CAN frame; the plan's addresses, erase record or 34 are longer | The raw CAN link (`make can`); or, for a small module, a plan with `--alfid 22` and an erase without a record |
| `flash`: "the module's F189 differ from the plan's" | Another module, or already flashed | Check with `did --tx ID F187 F189`; `--force` if it is meant |
| `flash`: "no stored backup of this module" | No `fw read` of it, or one taken before its identity changed, or not covering the blocks | `fw read --plan FILE`; `--force` if it is meant |
| `flash`: "Not confirmed" | The name typed or the `--confirm` SHA-256 is not exactly the plan's | `plan FILE` prints both |
| `flash`: "security access: key: refused, 0x35 invalidKey", then 0x36, 0x37 | The plan's key algorithm is not the module's; the module counts wrong keys and then refuses seeds (the simulator after two; a real module's count and delay are its own) | Fix the algorithm in keys.py or the plan |
| `flash`: "Stopped at: download ... (unknown)" | The module stopped answering during the transfer (link, supply) | Read the report; run the same command again (it starts over) |
| `flash`: "check routine: answered 01, the plan expects 00" | The module rejects what was written (missing blocks, wrong image, signature) | Nothing was reset; check the image and the plan; run again |
| `flash`: "Supply voltage ... is below the plan's" | The adapter measures less than the plan's `min_voltage` (ELM327 `ATRV`) | Raise the supply, or change the plan's `min_voltage` |
| `fw read`: "The two reads ... differ; nothing was stored" | The memory changed between the reads, or one read came back wrong | Run again; check the range |
| `fw info`: "VW/Audi flash container (.frf ...)", nothing else | FRF is encrypted (SGO: no public format) | Not opened (ADR-0042) |
| `fw info`: every CVN "no match" | The maker's CVN covers other ranges or uses another algorithm (not public, status F34) | Try `--range` over the calibration area; the CRC-32s are printed for comparison |
| `fw convert`/`compare`: "data overlaps at 0x..." | Two HEX/S-record records give the same address | The file is damaged or two images were joined; split it |
| `fw convert`: "can't tell the output format" | DST's extension is not a known one | `--to bin`, `--to ihex` or `--to srec` |
| `eec4 decode --pulses`: three-digit codes, or digits of more than 9 | The thresholds don't fit this recording's timing | Look at the `read:` line; set `--digit-gap` between the gap inside a digit and the gap between digits, `--code-gap` between that and the gap between codes |
| `eec4 decode --pulses`: nothing read, or codes that make no sense | The pulse is the other level, or the threshold is off | `--active high`, or `--threshold V` |
| `visit`: a step `FAILED` in the summary | The error is on its line and in `summary.json` | Run that step again by itself (the rows of "At the car: reads"), or `visit --vehicle NAME --only STEP` |
| `visit`: per-module steps `skipped: the module did not answer` | The module was silent in the `modules` step (ignition off, wrong id in the profile, behind a gateway) | `modules` by hand; check the profile's `[[module]]` row |
| `visit`: only the generic steps run | The profile lists no UDS or TP2.0 module (Q7, Q5 in the repo today) | Record the modules found (`profile add-module`); the next visit reads them |
| `visit`: "Changes: no earlier visit" on a later visit | The earlier one was under another profile name, or in practice mode (`sim/visits/`) | Visit with the same NAME each time |
| `regen`: "The start request for this procedure is not known yet" | The row has no `start` (status F33) | See "DPF regeneration" above for how to find it |
| `regen`: "Not started, a condition is not met" | A condition failed or no ECU reports its value (`?`) | Warm the engine, fill up; or `--force` if the reading is wrong |
| `regen`: "The vehicle is moving" | The row is a parked one | Stop; only `mode = "driving"` rows start while moving |
| `regen`: Ram start gets no answer, readings work | The gateway drops non-read requests at the OBD port | The bypass cable (docs/access-methods.md) |
| `regen`: "made up for the simulator: use it with --sim only" | `sim-practice` named on a real link | Use the vehicle's own profile |
| `procedure`: "No request is known for this procedure" | No step of the row has a `request` (status F35) | See "Maintenance procedures" above for how to find them |
| `procedure`: "Step N: the module did not accept ..." | The module refused (code shown) or did not answer; the steps after it were not run | Read the refusal code; on the Ram, the bypass cable. The run log says which steps ran |
| `procedure`: "The engine is running" | The parked check wants the engine off | Switch it off, or `--idle` if the procedure needs it |
| `procedure`: "has no maintenance procedures" | The profile has no `[[procedure]]` row (the Q7: pedal parking brake) | - |
| `service-reset`: no answer on the Ram, while `service` reads fine | The gateway drops changes at the OBD port | The bypass cable or an authorized unlock (docs/access-methods.md) |
| `service-reset`: "The new value is N bytes; the module holds M" | The row's `reset_write` has the wrong length | Fix the row (`profile add-service` again with the right bytes) |
| `service-reset`: read back OK but the dash still shows the old value | The identifier is a copy; the counter lives elsewhere (the cluster) or needs a routine | Undo with the printed command; keep looking with sweeps |
| `obd-tests`: "No ECU answered 06 00" | The car does not support service 06 on CAN, or it is a J1979-2 (OBD on UDS) car, where monitor results are UDS identifiers F6xx (ADR-0035) | `did --tx 7E0 F600` reads the J1979-2 form of 06 00 (GM's table header gives MIDs as F6xx; unverified); not decoded yet |
| `obd-tests`: a monitor listed with "(no test records)" | The monitor has not run since codes were cleared, or the ECU answered with something else | Drive a cycle, read again |
| `--can`: "Can't open CAN interface" | The interface doesn't exist or is down, or the container isn't on the host's network | `ip link show can0`; use `make can`, not `make run` |
| `--can`: every request gets no answer | Wrong bit rate, the interface is listen-only, or nothing acknowledges frames (no other node awake) | `ip -details link show can0`; ignition on; try `bus record` to see whether any traffic arrives |
| `bus record` writes 0 frames at the OBD port | A gateway passes only diagnostic answers to the port | Expected on gateway cars (unverified per car, status F28); normal traffic needs a tap behind the gateway |
| Ram: a clear, test or write gets no answer, while reads work | The security gateway drops requests that ask a module to act, silently | Expected through the OBD port; needs the bypass cable or an authorized unlock (docs/access-methods.md) |
| Ram: `modules` finds only 7E0 | Body modules answer on request id - 0x280, outside the ids the scan listens on | `modules --uds11 740-76F --rx-offset=-280` |
| `Profile ... is not valid`, naming a file in `vehicles/` | A local findings file was edited by hand and a row is wrong | The message lists each problem with its row; fix the file, then `make profile ARGS=check` |
| `No vehicle profile 'x': ... has no packaged profile to lay over` | A local findings file whose name matches no profile in the repo | Rename it to a name from `profile list`, or add the profile (a `[vehicle]` table) to the repo |
| `blocks --vehicle`: "no kwp-tp20 module at address NN" | The profile does not list that module | `profile add-module NAME ID "MODULE NAME" --tp20 NN --verified` |
| `name-field` / `name-did`: "looks like a VIN" | The text has 17 letters and digits in a row | Reword it; nothing was written |
| `blocks` shows "SOURCES DISAGREE" | The value uses the formula most sources give | Check it against a known value; the other versions are in `data/vag_measuring_blocks.toml` |
| `blocks` shows "raw a=.. b=.." | The sources are split, or no formula is known | See the entry's reason in `data/vag_measuring_blocks.toml` (ADR-0020) |
| `restore`: "the module's identity differs from the backup's" | The backup is of another module, or the module was reflashed or replaced by another part | Check with `backup compare` / `modules`; if the restore is meant, add `--force` |
| `restore`: "N of M identifier(s) were not restored" | The module refused those writes (session, conditions, security access) | See the reason per identifier; try `--extended`; securityAccessDenied stops the restore (security access is per module, ADR-0011) |
| `restore`: "Restoring a VW/Audi KWP2000 module is not built" | KWP coding writes are unverified (status F17) | The short coding is in the backup's `1A 9B` answer; `send --tp20 ADDR` under `raw` by hand |
| `backup`: "The backup stopped early" | Link errors or a module that went quiet, as for `sweep` | What was read is saved; try `--delay 100` or a smaller `--dids` range |
| `sweep`: "The sweep stopped early: 3 link errors in a row" | The link to the module broke (timing, the module went quiet, ignition off) | What was read is saved. Try `--delay 100`, a smaller range, or `--record` the run for analysis (status F11) |
| `sweep --tx`: everything refused with `0x7F serviceNotSupportedInActiveSession` | The module answers identifiers only in an extended session | Add `--extended` |
| `sweep --tx`: "does not answer" | No module at that request id, or it stopped answering | Check the id with `modules`; the file holds what was read |
| `sweep`: `(present, not shown)` | The value is a VIN, or shaped like one (17 letters and digits) | It is in the saved file |
| `provenance add`: "a discovery sweep, not an identity snapshot" | A `sweep` file was given to the register | The register takes `ecus --save` and `modules --save` files; use `compare` for sweeps |
| `No adapter found in /dev/serial/by-id/` | Not plugged in, or no driver | `dmesg | tail`; pass `DEVICE=/dev/ttyUSB0` (or ttyACM0) |
| `No ELM327 answer on ... baud` | Wrong rate, or a different command set | Try `--baud`; check the adapter's docs |
| `Permission denied` on the device | Container user not in the device's group | The Makefile adds the device's group; check `ls -l` on the real device and SELinux (`ausearch -m avc`) |
| `UNABLE TO CONNECT` | Ignition off, or no OBD-II on this car | Ignition on; check the port has power (pin 16) |
| `isn't handled yet; only CAN` | Car uses K-line or J1850 | Status F1 |
| `NO DATA` for a PID | The ECU doesn't support it | Check `pids` |
| `module-dtc`: "64 code(s) reported, 2 with a failure bit" | The module lists every code it can set; most have only "not completed" bits | Look at the listed ones; `--all` for the rest |
| `live --pids diesel`: `boost_a_pressure 0.00 kPa` at idle on the Ram | The truck sends zero (raw `41 70 02 00 00 ...`); it may report boost above atmospheric, not absolute | Status F26: compare under load |
| `modules --tp20`: "refused: 0x80" for 1A 9B | The module wants a diagnostic session (10 89); obd2tool starts it and tries once more (ADR-0010) | Note which modules |
| `modules --tp20`: module listed as `tp20-uds` | It refused KWP (0x11) and answered UDS identifiers inside the channel (ADR-0025) | Read its codes with `module-dtc --tp20 ADDR`, identifiers with `did --tp20 ADDR F187` |
| `modules --tp20`: "no UDS identifier answered" | It refused KWP and UDS identification both | Note the address; nothing more to try today |
| "TP2.0 retries and recoveries this run:" with a line per module | Frames were lost, an ACK was missing, a setup needed a second try or a channel was reopened, and the tool recovered or gave up (ADR-0038) | Nothing if the results are there; keep the printed `TP2.0 log:` file (or the `--record` file, section `tp20`) for status F25 |
| `TP2.0: frames lost from module 0xNN ... (the read was sent again on a new channel 1 time(s))` | Frames of the answer never reached the tool twice in a row (the adapter misses frames between two commands) | Run the command again; if it repeats, `--record` it for status F25 |
| `TP2.0: no ACK from module 0xNN for our frames` | The module did not acknowledge our request, also after it was sent again | Check the module still answers (`modules --tp20 NN-NN`); ignition on |
| `TP2.0: no answer from module 0xNN` | The module was still working after every channel test, or stopped answering | Run it again; a slow module may need a larger `Timing.polls` (docs/configuration.md) |
| `... The change ... was sent; whether the module carried it out is unknown` | The channel failed after a change left; changes are never sent again by themselves | Read the module (`module-dtc`, `did`, `backup`) to see whether it changed; then decide by hand |
| `... is closed; the change was not sent` | The module closed the channel before the change | Run the command again |
| `TP2.0: no parameters answer` | The module answered the setup but not the parameters, on both tries | Run again; `--record` it for status F25 |
| `TP2.0: no answer` / sequence errors on older versions | Adapter timing too slow or too fast for TP2.0 | Status F11, F25; record the session (`--record`) for analysis |
| `ecus`: "VIN differs from the other ECUs" | A replacement or donor module, or a module never initialized | Record it as provenance evidence (ADR-0007 section 4); change nothing |
| `ecus` shows no name or calibration ID | The ECU doesn't support those 09 infotypes | Normal on older ECUs; `pids` lists what 09 supports |
| Values from several ECUs | Normal: each emissions ECU answers | The ECU id is printed with each value |
