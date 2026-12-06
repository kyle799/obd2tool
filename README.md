# obd2tool: vehicle diagnostics over an ELM327 adapter: OBD-II, UDS and VW TP2.0; changes only with the owner's approval

- **Library** (`src/obd2tool`): talks to a car through an ELM327-compatible adapter, reassembles CAN (ISO-TP)
  answers per ECU and decodes the standard SAE J1979 services. Reads pass an allowlist
  ([ADR-0002](docs/adr/0002-read-only-by-default.md)); changes need the owner's approval of a capability for the
  session ([ADR-0011](docs/adr/0011-session-approval.md)).
- **CLI** (`obd2tool`): `visit` (a car visit from the vehicle profile in one command, [ADR-0039](docs/adr/0039-car-visit.md)), `baseline` (a first look without a profile), `info`, `ecus`, `pids`, `live`, `dtc`, `log`, `ports`; module reads `modules`,
  `module-dtc`, `module-functions`, `blocks`, `sweep` ([ADR-0021](docs/adr/0021-discovery-sweeps.md)), `did` ([ADR-0008](docs/adr/0008-manufacturer-reads.md)), `obd-tests` ([ADR-0035](docs/adr/0035-service-06-test-results.md)), `backup`; changes `clear-codes`
  ([ADR-0012](docs/adr/0012-clear-codes.md)) `write-did` ([ADR-0014](docs/adr/0014-coding-write-did.md)), `io-control` and `routine`
  ([ADR-0015](docs/adr/0015-active-tests.md));
  `restore` ([ADR-0034](docs/adr/0034-configuration-backup-and-restore.md)), `regen` ([ADR-0036](docs/adr/0036-dpf-regeneration.md)), `send` ([ADR-0031](docs/adr/0031-guards-prevent-accidents.md)), `approve`; programming `flash` and `fw read` ([ADR-0043](docs/adr/0043-programming-runner.md)); offline `compare`, `fw` ([ADR-0042](docs/adr/0042-offline-firmware-analysis.md)), `plan`, `approvals`, `provenance`   `restore` ([ADR-0034](docs/adr/0034-configuration-backup-and-restore.md)), `regen` ([ADR-0036](docs/adr/0036-dpf-regeneration.md)), `procedure` ([ADR-0040](docs/adr/0040-maintenance-procedures.md)), `send` ([ADR-0031](docs/adr/0031-guards-prevent-accidents.md)), `approve`; offline `compare`, `plan`, `approvals`, `provenance`
  ([ADR-0018](docs/adr/0018-provenance-register.md)) and `profile` ([ADR-0019](docs/adr/0019-vehicle-profiles.md)).
- **Manufacturer reads**: UDS on 11 and 29-bit ids, KWP2000 over VW TP2.0; module discovery and
  identification. A simulated adapter with simulated modules (`sim.py`) runs them in tests.
- **Programming** ([ADR-0043](docs/adr/0043-programming-runner.md)): `flash --plan FILE` runs a hashed plan
  (ADR-0009, format 2) on one UDS module: identity check, a stored backup, the `programming` approval and the
  plan's confirmation, then sessions, security access (key algorithms in `keys.py`), erase, download,
  transfer, check, reset; a stop is reported with where it stopped. `fw read` backs up module memory, read
  twice. Built on the simulator's made-up bootloader, both links; no real module yet.
- **Planned** ([ADR-0007](docs/adr/0007-diagnostic-and-programming-architecture.md)): coding and adaptations,
  active tests, service resets, backups and calibration management.
  See the [capability matrix](docs/capabilities.md) and the [roadmap](docs/roadmap.md).
- **Scope** ([ADR-0026](docs/adr/0026-whole-vehicle-scope.md)): the whole vehicle platform. Trouble codes,
  telemetry, module communication, comfort features, maintenance procedures, service resets, configuration
  backup and restore, and the data and tests for remote start. Everything the OBD-II port allows is built
  and tried here first; for what needs CAN access through the `truck_computer` board, the data, simulator
  models and tests live here.
- **The phone relay** ([ADR-0052](docs/adr/0052-phone-relay-over-the-tailnet.md)): the Android app passes a
  Bluetooth ELM327's bytes to `obd2tool relay` on the workstation over the tailnet; the tool runs there.
- **The app** ([ADR-0051](docs/adr/0051-apps-and-local-api.md), Proposed): one Flutter app for Linux, Android
  and iOS (`apps/obd2tool_app`), Linux first. It runs the tool's read commands through `obd2tool serve`, a
  local API. On the laptop it can boot full screen from its own boot menu entry (`apps/linux/kiosk`).
- **Parameter definitions as data** (`src/obd2tool/data/*.toml`), simple enough to generate C tables from for
  ESP32 firmware later ([ADR-0004](docs/adr/0004-layers-and-data-definitions.md)); bit fields for readiness
  monitors and fuel system status ([ADR-0017](docs/adr/0017-bit-fields-in-parameter-data.md)).
- **Raw CAN link** ([ADR-0028](docs/adr/0028-raw-can-link.md)): `--can can0` runs every command over a SocketCAN
  interface instead of the adapter, with the tool's own ISO-TP, under the same guard.
- **Telemetry and firmware tables** ([ADR-0027](docs/adr/0027-c-tables-and-telemetry-lines.md)): `gen-c` writes the PID
  tables and a decoder as a C header; `log --format truck` and `telemetry decode` write and read OBD readings
  as `O` lines of the truck_computer log.
- **Bus traffic** ([ADR-0029](docs/adr/0029-bus-captures-messages-and-start-conditions.md)): `bus record` (receive
  only), `summary`, `diff`, `decode` and `start-check`; message, command and start-condition definitions as
  data in `src/obd2tool/data/bus/`: a made-up practice file, and the Ram's, Jetta's and Q5's messages
  imported from opendbc with `bus import-dbc`, unverified ([ADR-0037](docs/adr/0037-bus-definitions-from-opendbc.md)).
- **Service intervals** ([ADR-0030](docs/adr/0030-service-intervals.md)): `service` reads the counters a vehicle's
  profile lists; `service-reset` resets one the way its row says, under the owner's approval. No counter is
  known for any car yet.
- **DPF regeneration** ([ADR-0036](docs/adr/0036-dpf-regeneration.md)): `regen` shows a vehicle profile's
  regeneration procedure, soot and temperatures live and the conditions; it sends the row's start request
  (and the stop on Ctrl-C) once one is known. A driving row may start while moving: the only change that
  may. The Ram's and the Jetta's procedures are recorded from public sources, unverified; no start request
  is known for either yet.
- **Firmware and calibration files, offline** ([ADR-0042](docs/adr/0042-offline-firmware-analysis.md)): `fw info`
  (format, hashes, entropy, part and software numbers, CRC-32 against the CVNs `ecus` read), `fw compare`,
  `fw convert` (Intel HEX, S-record, binary). Synthetic files only so far; files stay outside the repo.
- **Brake procedures** ([ADR-0040](docs/adr/0040-maintenance-procedures.md)): `procedure` shows a vehicle
  profile's maintenance procedure (parking brake service position, ABS bleed) step by step, and runs the
  steps in order, parked, with Enter between them where the row says, once their requests are known. The
  Q5's rear pad change and the Ram's ABS bleed and initialization are recorded from public sources,
  unverified; no request is known for either. The Q7 (4L) has a pedal parking brake.
- **Guards for accidents, not limits** ([ADR-0031](docs/adr/0031-guards-prevent-accidents.md)): `send` sends any
  request you type to any module, programming included, under a `raw` approval once per session; never
  while moving, shown first, logged.
- **Ford EEC-IV self-test** ([ADR-0041](docs/adr/0041-ford-eec4-self-test.md)): the 1987 Bronco II has no
  OBD-II; `eec4 decode` turns the codes its engine computer flashes (counted by hand, or a pulse
  recording of the self-test output) into on-demand and memory codes with their meanings; `eec4 codes`,
  `eec4 howto`. Offline, from public sources, unverified on the truck.
- **Tests without a car**: a fake ELM327 replays recorded or synthetic sessions; VINs are redacted
  ([ADR-0006](docs/adr/0006-tests-replay-redacted-transcripts.md)).
- Runs in a container; nothing is installed on the host ([ADR-0001](docs/adr/0001-python-library-and-cli.md)).

```
 CLI (cli.py) ──> decoding (obd.py, pids.py + data/*.toml)   modules: discovery.py, uds.py, kwp.py
                        │ ObdLink.query / .uds / tp20.Tp20     <- guard (safety.py, tp20.check_frame)
                        v
                 link: Elm327Link (elm327.py, isotp.py, tp20.py)  |  CanLink (canlink.py) ──> CAN bus:
                        │ AT commands / hex lines                    SocketCAN | simulated (canbus.py)
                        v
                 transport: serial port | fake (replay) | recorder | sim (simulated modules)
                        │ USB
                        v
                 ELM327 adapter ──OBD-II port──> vehicle ECUs (CAN)
```

Status (2026-12-03): 1006 tests pass against synthetic sessions and the simulator: generic OBD-II, ECU
identification, and manufacturer reads (UDS module discovery, identification, DTCs; VW TP2.0 with KWP2000).
First car run 2026-12-03 (2009 Audi Q7, read-only): generic OBD-II works; 27 VW TP2.0 modules answer and 12 identify themselves (ADR-0024); TP2.0 recovery from what the recordings show built on the simulator (ADR-0038, F25); the rest is open in docs/status.md. Only CAN is handled. ADR-0007 and
ADR-0008 are Accepted. Built on the simulator only: `clear-codes`, `write-did`, `io-control` and `routine`, under a session
approval the owner gives at a terminal or through an agent (ADR-0011 to ADR-0015). ADR-0009 (the plan format) accepted 2026-12-03; the programming runner `flash` and the firmware backup store `fw read` built on the simulator the same day (ADR-0043); no real module's key algorithm or files are known (F37).
Configuration `backup`, `backup compare` and UDS `restore` built on the simulator 2026-12-03 (ADR-0034); KWP coding restore not built. `regen` built on the simulator 2026-12-03 (ADR-0036); no car's start request is known (F33). Built 2026-12-03 on synthetic data only (ADR-0026 to ADR-0029): the C tables, the telemetry lines, the raw CAN link and the bus capture, definition and start-check tools; none has run on a car or a CAN interface. Bus definitions for the Ram, the Jetta and the Q5 imported from opendbc 2026-12-03, unverified (ADR-0037). See [docs/status.md](docs/status.md). Offline firmware file analysis (`fw`) built 2026-12-03 on synthetic files (ADR-0042); CVN method per maker open (F34). `procedure` (brake procedures) built on the simulator 2026-12-03 (ADR-0040); no car's requests are known (F35). VW/Audi KWP2000 login, basic settings, adaptation, coding and output test requests recorded 2026-12-03 from one open-source tool (kw1281test), unverified; `send --tp20` names them (ADR-0044, F17).
Bronco II EEC-IV self-test codes (`eec4`, ADR-0041) built offline 2026-12-03 from public sources; not used on the truck yet.
TDI swap started 2026-12-03 (ADR-0045; immobilizer on the ESP32 board, ADR-0047): the 2013 Jetta's 2.0 TDI and its engine computer go into the Bronco II; the bench ECU is the first target for backups, flashing and coding out modules (RO-5). Nothing read from the bench yet; ECU variant, bench pinout, immobilizer approach and minimum CAN messages open (F36).
`bus deps` (ADR-0046, 2026-12-03): which CAN messages a module sends and reads and what it loses when others are gone, for the Jetta engine going into the Bronco II; from opendbc, unverified, most Jetta senders inferred from message names; a made-up engine ECU on the simulated bus.
Configuration `backup`, `backup compare` and UDS `restore` built on the simulator 2026-12-03 (ADR-0034); KWP coding restore not built. `regen` built on the simulator 2026-12-03 (ADR-0036); no car's start request is known (F33). Built 2026-12-03 on synthetic data only (ADR-0026 to ADR-0029): the C tables, the telemetry lines, the raw CAN link and the bus capture, definition and start-check tools; none has run on a car or a CAN interface. See [docs/status.md](docs/status.md).
Configuration `backup`, `backup compare` and UDS `restore` built on the simulator 2026-12-03 (ADR-0034); KWP coding restore not built. `regen` built on the simulator 2026-12-03 (ADR-0036); no car's start request is known (F33). `visit` (one command per car visit, from the profile, ADR-0039) built on the simulator 2026-12-03; not yet run at a car. Built 2026-12-03 on synthetic data only (ADR-0026 to ADR-0029): the C tables, the telemetry lines, the raw CAN link and the bus capture, definition and start-check tools; none has run on a car or a CAN interface. See [docs/status.md](docs/status.md).

## Where to go

| Want to | Go |
|---|---|
| Run the tests | `make test` |
| Practise without an adapter | `make sim` (a made-up car; data in `~/.local/share/obd2tool/sim/`), then `make sim ARGS="clear-codes"` etc.; [docs/operations.md](docs/operations.md) |
| Read a car: the whole baseline from its profile, one folder per visit, what changed since the last | `make run ARGS="visit --vehicle NAME"` (`ARGS="visit --vehicle NAME --list"` shows the plan; practice: `make sim ARGS="visit --vehicle sim-practice"`); [docs/operations.md](docs/operations.md) ([ADR-0039](docs/adr/0039-car-visit.md)) |
| Read a car without a profile | `make run ARGS="baseline --label q7"` (or step by step from `info`) |
| Use the app (a scan screen), or boot the laptop straight into it | `make serve` (`SIM=1` for the practice car), `make app-linux`; the kiosk: `sudo apps/linux/kiosk/install.sh`; [docs/operations.md](docs/operations.md) ([ADR-0051](docs/adr/0051-apps-and-local-api.md)) |
| Scan from the phone through its Bluetooth ELM327 (over the tailnet) | `make relay-up` on the workstation, `make app-android`, then the app's Adapter tab; [docs/operations.md](docs/operations.md) ([ADR-0052](docs/adr/0052-phone-relay-over-the-tailnet.md)) |
| See what's known about each vehicle | [docs/vehicles.md](docs/vehicles.md) |
| Add or fix a PID definition | `src/obd2tool/data/sae_j1979_service01.toml` (format in [ADR-0004](docs/adr/0004-layers-and-data-definitions.md)) |
| Know what may be sent to a car | [ADR-0002](docs/adr/0002-read-only-by-default.md), `src/obd2tool/safety.py` |
| Identify a car's ECUs | `make run ARGS="ecus --save"` |
| Find and identify modules (UDS, VW TP2.0) | `make run ARGS="modules"`; options in [docs/operations.md](docs/operations.md) |
| Watch a diesel's boost, exhaust temperatures, DPF, NOx and DEF | `make run ARGS="live --pids diesel"` (the standard PIDs the car lists; [ADR-0023](docs/adr/0023-supported-field-flags-for-multi-field-pids.md)) |
| See each emissions monitor's test results against its limits (service 06, PASS/FAIL) | `make run ARGS="obd-tests"` (practice: `make sim ARGS="obd-tests"`); tables in `src/obd2tool/data/sae_j1979_service06.toml` ([ADR-0035](docs/adr/0035-service-06-test-results.md)) |
| See the trouble codes and the freeze frame (service 02: the code that stored it and the values kept with it) | `make run ARGS="dtc"` (practice: `make sim ARGS="dtc"`, also `--can sim`) |
| Clear trouble codes | `make run ARGS="clear-codes"` ([docs/operations.md](docs/operations.md)); asks for approval once per session |
| Change a coding value (UDS) | `make run ARGS="write-did --tx 7E0 DID VALUE"` |
| Drive an output or run a routine (UDS) | `make run ARGS="io-control --tx 7E0 DID STATE"`, `routine --tx 7E0 start RID` |
| Keep the record of each module (first seen, changes, origin) | `make provenance ARGS="add /data/snapshots/NEW.json --label q7"`, then `ARGS="show"`; offline |
| See or check the vehicle profiles | `make profile ARGS=list`, `ARGS="show NAME"`, `ARGS=check`; files in `src/obd2tool/data/vehicles/` |
| Record what was found at a car (module, block field name, identifier) | `make profile ARGS='name-field NAME --tp20 01 1 1 "TEXT" --verified'`; [docs/operations.md](docs/operations.md) "Recording what was found". Findings stay in `~/.local/share/obd2tool/vehicles/` until moved by hand ([ADR-0022](docs/adr/0022-local-profile-overlay-and-block-field-names.md)) |
| Dump everything one module answers, to study offline | `make run ARGS="sweep --tp20 01"` or `ARGS="sweep --tx 7E0"` (practice: `make sim ARGS=...`) |
| Back up a module's configuration, compare two backups, restore one (UDS) | `make run ARGS="backup --tx 7E0 --dids 0600-06FF"` or `ARGS="backup --tp20 01"`; `make compare ARGS="/data/backups/OLD.json /data/backups/NEW.json"`; `make run ARGS="restore /data/backups/FILE.json --dry-run"`, then without `--dry-run` ([ADR-0034](docs/adr/0034-configuration-backup-and-restore.md)) |
| Run a command over a CAN interface instead of the adapter | `make can CAN=can0 ARGS="info"` ([ADR-0028](docs/adr/0028-raw-can-link.md)); practice: `make sim ARGS="--can sim info"` |
| Generate the C tables for firmware | `make gen-c` (writes `build/obd2tool_pids.h`; `OUT=` for another path inside the repo folder) ([ADR-0027](docs/adr/0027-c-tables-and-telemetry-lines.md)) |
| Log OBD readings as truck_computer log lines, and read them back | `make run ARGS="log --format truck"`, then `obd2tool telemetry decode FILE` |
| Record bus traffic and find what a message means | `make can CAN=can0 ARGS="bus record --seconds 30"` (or with the ELM327 adapter: `make run ARGS="bus record --elm --seconds 30"`, ADR-0048), then `make bus ARGS="summary FILE"`, `ARGS="diff BEFORE AFTER"`; [docs/operations.md](docs/operations.md) "Bus traffic" |
| Decode a capture with opendbc's published definitions (Ram, Jetta, Q5; unverified), or import another DBC file | `make bus ARGS="decode FILE --defs ram-2500-2022-opendbc"`; `make bus ARGS="import-dbc /data/FILE.dbc --source TEXT --out /data/bus/NAME.toml"` ([ADR-0037](docs/adr/0037-bus-definitions-from-opendbc.md)) |
| See which CAN messages the Jetta's engine ECU sends and reads, and what it loses in the Bronco II without the Jetta's other modules | `make bus ARGS="deps vw-jetta-tdi-2013-opendbc --module Motor --missing ABS,KOMBI"`; practice: `make bus ARGS="deps sim-swap --module sim_engine"`; [docs/operations.md](docs/operations.md) "What an engine swap loses" ([ADR-0046](docs/adr/0046-bus-senders-and-receivers.md)) |
| Check a remote start's conditions against a capture | `make bus ARGS="start-check FILE --defs NAME"` ([ADR-0029](docs/adr/0029-bus-captures-messages-and-start-conditions.md)) |
| See and reset service counters (oil life, filters) | `make run ARGS="service --vehicle NAME"`, `ARGS="service-reset --vehicle NAME COUNTER"`; finding and recording them: [docs/operations.md](docs/operations.md) "Service intervals" ([ADR-0030](docs/adr/0030-service-intervals.md)) |
| Watch a diesel's soot and DPF temperatures, check the regeneration conditions, start a regeneration (parked or while driving) | `make run ARGS="regen --vehicle ram-2500-2022 --watch"`; practice: `make sim ARGS="regen --vehicle sim-practice practice-parked --dry-run"`; outdoors only: [docs/operations.md](docs/operations.md) "DPF regeneration" ([ADR-0036](docs/adr/0036-dpf-regeneration.md)) |
| Record a regeneration procedure found for a vehicle | `make profile ARGS='add-regen NAME ROW --module engine --mode parked --procedure "TEXT" --source "TEXT"'` (every `[[regen]]` key is an option: [docs/configuration.md](docs/configuration.md)) |
| See or run a maintenance procedure (parking brake service position for a pad change, ABS bleed) | `make run ARGS="procedure --vehicle audi-q5-2011"`, `ARGS="procedure --vehicle ram-2500-2022 abs-bleed"`; practice: `make sim ARGS="procedure --vehicle sim-practice --dry-run"`; [docs/operations.md](docs/operations.md) "Maintenance procedures" ([ADR-0040](docs/adr/0040-maintenance-procedures.md)) |
| Read the Bronco II's trouble codes (EEC-IV, no OBD-II) | `make eec4 ARGS=howto` (the jumper, the meter, KOEO and KOER), then `make eec4 ARGS="decode KOEO 11 10 11"`; a logger file: `ARGS="decode KOEO --pulses /data/sto.csv"`; the table: `ARGS=codes`; [docs/operations.md](docs/operations.md) "Bronco II" |
| Work on the TDI swap into the Bronco II: the bench engine computer, its labels, a bench `visit`, backups | [ADR-0045](docs/adr/0045-tdi-swap-into-bronco-ii.md); [docs/operations.md](docs/operations.md) "Bench"; `make run ARGS="visit --vehicle vw-jetta-tdi-2013"`; facts in [docs/vehicles.md](docs/vehicles.md); open questions: [docs/status.md](docs/status.md) F36 |
| Send any request by hand (reads, writes, security access, flashing) | `make run ARGS="send --tx 7E0 1003 2E060001"`; changes ask for the `raw` approval once per session ([ADR-0031](docs/adr/0031-guards-prevent-accidents.md)) |
| Look at a firmware or calibration file, check it against the car's CVNs, compare two, convert HEX/S-record/binary | `make fw ARGS="info /data/firmware/FILE.bin --snapshot /data/snapshots/TIME-ecus.json"`, `ARGS="compare A B"`, `ARGS="convert SRC DST"`; files in `~/.local/share/obd2tool/firmware/` ([ADR-0042](docs/adr/0042-offline-firmware-analysis.md)) |
| Check a plan file | `obd2tool plan FILE` ([ADR-0009](docs/adr/0009-plan-format.md)); offline |
| Write a programming plan for a module | `make run ARGS="plan /data/plans/NAME.json --new --name NAME --tx 7E0 --identity F187=... --image /data/plans/app.bin@ADDR --algorithm ALG"`; keys in [docs/configuration.md](docs/configuration.md) "Plan format 2" ([ADR-0043](docs/adr/0043-programming-runner.md)) |
| Back up a module's memory (firmware or calibration), read twice | `make can ARGS="fw read --plan /data/plans/NAME.json"` or `ARGS="fw read --tx 7E0 --address ADDR --size SIZE --algorithm ALG"`; stored in `~/.local/share/obd2tool/firmware/backups/` |
| Flash a module from a plan | `make can ARGS="flash --plan /data/plans/NAME.json --dry-run"`, then without `--dry-run`: identity, backup, the `programming` approval, the plan's name typed; [docs/operations.md](docs/operations.md) "Programming a module". Raw CAN link for real images |
| See what changed between two snapshots | `make compare ARGS="/data/snapshots/OLD.json /data/snapshots/NEW.json"` |
| Know what may never be built, and why | [docs/restricted-operations.md](docs/restricted-operations.md) |
| See what the tool can and will do | [docs/capabilities.md](docs/capabilities.md), [docs/roadmap.md](docs/roadmap.md) |
| See what's open | [docs/status.md](docs/status.md) |

## Documentation

| Doc | What's in it |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Layers, the ELM327 session, the raw CAN link, data flow, the data file formats |
| [docs/configuration.md](docs/configuration.md) | Environment variables, CLI options, Makefile variables |
| [docs/operations.md](docs/operations.md) | Runbook at the car; troubleshooting table |
| [docs/security.md](docs/security.md) | What the tool may send, privacy (VINs, logs), known weaknesses |
| [docs/status.md](docs/status.md) | Where things stand, findings F1..., next steps |
| [docs/vehicles.md](docs/vehicles.md) | The vehicles, what's verified and what isn't |
| [docs/capabilities.md](docs/capabilities.md) | Capability matrix: technical state and gate per capability |
| [docs/roadmap.md](docs/roadmap.md) | Phases from reads to programming |
| [docs/restricted-operations.md](docs/restricted-operations.md) | Each restricted operation, why, and its constraints |
| [docs/access-methods.md](docs/access-methods.md) | How modules are reached (OBD port, Ram gateway unlock or bypass cable, bench, simulator): authorization and limits |
| [docs/adr/](docs/adr/README.md) | Decisions |

## Layout

```
Dockerfile, Makefile        dev/run image and the only way to run things (no host installs)
pyproject.toml              package metadata; pyserial pinned
src/obd2tool/
  cli.py                    the commands
  obd.py                    SAE J1979 services: supported PIDs, values, DTCs, freeze frame (service 02), VIN, ECU identity
  pids.py                   loads data/*.toml, decodes values
  data/sae_j1979_service01.toml   standard PID scaling
  monitors.py               service 06 test results: loads data/sae_j1979_service06.toml, decodes, PASS/FAIL (ADR-0035)
  data/sae_j1979_service06.toml   service 06 monitor and test names, unit and scaling ids, each row with its sources
  safety.py                 the guard: read allowlists (ADR-0002) and write capabilities under a grant (ADR-0011)
  approvals.py              the owner's session approvals, per capability and vehicle
  writes.py                 changes: parked check, save, send, read back, run log; holding an output; the driving-regeneration exception
  eec4.py                   Ford EEC-IV self-test codes: table loader, code sequences, pulse timing, the `eec4` command (ADR-0041); offline
  data/ford_eec4_codes.toml the Bronco II 2.9L's two-digit codes per test, timing and steps, each row with its sources
  regen.py                  DPF regeneration from the profile's [[regen]] rows: readings, conditions, start and stop (ADR-0036)
  procedure.py              maintenance procedures from the profile's [[procedure]] rows: steps in order, waits, Enter pauses (ADR-0040)
  link.py                   ObdLink: the interface decoding uses
  elm327.py                 ObdLink over an ELM327 (AT session, line parsing, protocols)
  isotp.py                  ISO-TP: reassembly per sender, and the frames of a message to send
  canbus.py                 CAN buses: SocketCAN, and the simulator's modules on a bus (ADR-0028)
  canlink.py                ObdLink over a CAN bus: the tool's own ISO-TP and flow control (ADR-0028)
  cgen.py                   C header with the PID tables and a decoder, for firmware (ADR-0027)
  telemetry.py              OBD readings as `O` lines of the truck_computer log (ADR-0027)
  buscap.py                 bus captures: candump log files, record (receive only), summary, diff (ADR-0029)
  busmsg.py                 bus message, command and start-condition definitions; a simulated body controller (ADR-0029)
  busdeps.py                which module sends and reads what, what it loses without others; a made-up engine ECU (ADR-0046)
  buscli.py                 the `bus` command
  dbc.py                    DBC import: messages, signals, senders and receivers into the bus definitions format, every row unverified (ADR-0037, ADR-0046)
  data/bus/*.toml           bus definitions per vehicle: sim-practice.toml, sim-swap.toml (made up); *-opendbc.toml imported from opendbc, unverified
  data/bus-senders/vw-pq.toml   message name -> sending module rules for vw_pq.dbc, inferred (ADR-0046)
  uds.py                    UDS reads on one module: identifiers, DTCs, negative responses
  tp20.py                   VW TP2.0 channel over the ELM327 in raw mode, with its frame guard; timing in one place,
                            retries and recovery, the report of what it took (ADR-0038)
  kwp.py                    KWP2000 reads over TP2.0: identification, DTCs, measuring blocks
  kwpisotp.py               KWP2000 on plain ISO-TP (`--kwp-tx`, ADR-0049), the shape of a TP2.0 channel
  discovery.py              module scans (UDS 11/29-bit, TP2.0) and identification
  sim.py                    simulated ELM327 with simulated UDS and TP2.0 modules (tests); practice_car() for --sim (made-up freeze frame, service 06, regeneration);
                            Faults: TP2.0 trouble injected on purpose, seeded (ADR-0038); Bootloader: a made-up module to
                            flash and back up, FlashFaults (ADR-0043)
  data/iso14229_identification.toml   standard UDS identification identifiers
  blocks.py                 VW/Audi measuring block decoding from data/vag_measuring_blocks.toml (ADR-0020)
  vagkwp.py                 VW/Audi KWP2000 login, basic settings, adaptation, coding and output test requests from
                            data/vag_kwp2000_requests.toml, each row cited and unverified; names them for `send` (ADR-0044)
  sweep.py                  discovery sweeps of one module, saved as a module-sweep snapshot (ADR-0021)
  snapshots.py              identity snapshots and sweeps; compare two, offline
  backup.py                 module configuration backups, comparing two, and the restore plan (ADR-0034)
  visit.py                  the car visit: the profile's read-only steps into one dated folder, summary, changes since the last visit (ADR-0039)
  provenance.py             the local provenance register: modules seen, changes, VIN match, origin, notes (ADR-0018); offline
  profiles.py               vehicle profiles: load, validate, lay the local findings over them, write the local file (`profile add-*`; ADR-0019, ADR-0022); offline
  data/vehicles/*.toml      one profile per vehicle; every row has source and verified; never a VIN. sim-practice.toml: made up, for --sim
  fw.py                     firmware and calibration files, offline: Intel HEX and S-record readers and writers, format detection, entropy, identifiers, CRC-32 and CVNs, compare, convert (ADR-0042)
  plan.py                   plan format (1, and 2 for programming runs), validation, SHA-256 digest, confirmation check (ADR-0009, ADR-0043); offline
  flash.py                  the UDS programming runner (`flash`), the firmware backup store (`fw read`), `plan --new` (ADR-0043)
  keys.py                   security access key algorithms by name; only `sim` (made up) so far (ADR-0043)
  serve.py                  `obd2tool serve`: the app's API, the tool's own read commands one at a time (ADR-0051, ADR-0052)
  relay.py                  `obd2tool relay`: the phone's adapter bytes from the tailnet to socket://127.0.0.1:8767 (ADR-0052)
  logfile.py                JSONL logs under ~/.local/share/obd2tool/logs
  transport/serial_port.py  USB serial, baud probing
  transport/fake.py         replays a transcript
  transport/recorder.py     records a transcript, VIN redacted, with times and the TP2.0 report
tests/                      pytest; fixtures/ holds transcripts and make_synthetic.py; test_freeze_frame.py: service 02 on the practice car; test_tp20_faults.py: TP2.0 recovery; test_bus_deps.py: senders, receivers, `bus deps`, the made-up engine ECU; test_flash.py: programming and firmware backups
apps/Dockerfile             the app's build image (Flutter, pinned); `make app-test`, `make app-linux`
apps/obd2tool_app/          the Flutter app (Linux, Android, iOS): lib/api.dart the API client, lib/main.dart the scan screen,
                            lib/bridge.dart and lib/phone.dart the phone's bridge and tabs, android/.../MainActivity.kt Bluetooth
apps/relay/compose.yml      the relay and the scan API on the workstation's tailnet address (`make relay-up`)
apps/linux/kiosk/           the laptop's kiosk boot: install.sh, the target and services, the boot entry script, the kernel-install plugin
docs/                       see Documentation
```

## Thanks

Thank you to the projects this tool uses or learns from:

- [pyserial](https://github.com/pyserial/pyserial): the serial port this tool talks through.
- [pytest](https://github.com/pytest-dev/pytest): the tests.
- [python-OBD](https://github.com/brendan-w/python-OBD): the reference for how an ELM327 library behaves, and
  (GPL-2.0, facts only) one of the two sources of the service 06 monitor names and unit and scaling ids.
- [Scapy](https://github.com/secdev/scapy) (`contrib/automotive/obd`, GPL-2.0, facts only): the second source of
  the service 06 names, unit and scaling ids and record layout.
- General Motors, for publishing its [mode $06 data definitions](https://gsi.ext.gm.com/gmspo/mode6/): the
  cross-check for the service 06 scalings.
- [VAG Blocks](https://github.com/jazdw/vag-blocks) and Jared Wiltshire's
  [TP 2.0 article](https://jazdw.net/tp20): the reference for VW TP2.0 and KWP2000 over an ELM327.
- [python-udsoncan](https://github.com/pylessard/python-udsoncan): the reference for UDS identifier names,
  negative response codes and DTC status bits.
- [KWP1281-VWTP2.0_converter_ESP32](https://github.com/domnulvlad/KWP1281-VWTP2.0_converter_ESP32): a TP2.0
  module emulator; the reference for what VW diagnostic software expects from KWP2000 clear and query requests.
- [kw1281test](https://github.com/gmenounos/kw1281test) (MIT, facts only): the source of the VW/Audi measuring
  block formulas, and of the KWP2000 login, basic settings, adaptation, coding and output test requests in
  `data/vag_kwp2000_requests.toml` (`Tester.Kwp2000Diag.cs`, ADR-0044).
- [OpenHaldex-C6](https://github.com/Forbes-Automotive/OpenHaldex-C6) (MIT, Copyright (c) 2026 Forbes Automotive;
  facts only): the second source of the KWP2000 login requests (27 03 / 27 04) over TP2.0.
- [opentune](https://github.com/ebjerk01/opentune) (GPL-3.0, facts only): read to compare the KWP2000 requests;
  it repeats kw1281test's, so it is not counted as a source.
- Florian Schäffer's [KW 1281 pages on blafusel.de](https://www.blafusel.de/obd/obd2_kw1281.html) and the
  NefMoto forum's [measuring block formula list](https://gist.github.com/mnaberez/453fb349a9a46283ac4f789181b792ac)
  (mirrored by mnaberez): the cross-check for those formulas.
- [KLineKWP1281Lib](https://github.com/domnulvlad/KLineKWP1281Lib): a second cross-check for the measuring block formulas.
- [opendbc](https://github.com/commaai/opendbc) (MIT, Copyright (c) 2020 Comma.ai, Inc.): the reference for Ram
  HD module addresses and the Chrysler answer-id offset, and the source of the bus message definitions in
  `data/bus/*-opendbc.toml` (commit 8bbfd0aa, ADR-0037); the DBC start-bit convention from its dbc/README.md.
- [OBDb SAEJ1979 signal set](https://github.com/OBDb/SAEJ1979) (CC BY-SA 4.0): the cross-check for the byte and
  bit layouts of the diesel and aftertreatment PIDs.
- The Jeep JL community's UDS module spreadsheet and rstellhorn/jeep-jl-powernet-scripts (no license; facts
  read only), and ScanGauge's 6.7 Cummins X-Gauge list: unverified starting points for the Ram's body
  modules, two output tests and DPF identifiers.
- [OBDb Volvo-XC90](https://github.com/OBDb/Volvo-XC90) (CC BY-SA 4.0),
  [WiCAN firmware](https://github.com/meatpiHQ/wican-fw) (GPL-3.0, reference only),
  [polestar-diag](https://github.com/martti/polestar-diag) and
  [python-doipclient](https://github.com/jacobschaer/python-doipclient) issue 2: Volvo's 29-bit id pattern
  and module numbers (facts only, no code or data rows; ADR-0050).
- [OVMS3](https://github.com/openvehicles/Open-Vehicle-Monitoring-System-3): the reference for embedded vehicle
  drivers and VW TP2.0 (its TP2.0 poller, for how a transfer is aborted and a channel closed, ADR-0038).
- [isotp-c](https://github.com/SimonCahill/isotp-c) (and the original
  [lishen2/isotp-c](https://github.com/lishen2/isotp-c)) and [iso14229](https://github.com/driftregion/iso14229):
  ISO-TP and UDS in C, for the ESP32 work ahead.
- [can-utils](https://github.com/linux-can/can-utils): the `candump` log format the bus captures use.
- The [Ross-Tech wiki](https://wiki.ross-tech.com/): the reference for VW/Audi modules and fault codes, and
  (facts only) the Jetta's DPF regeneration procedures and measuring blocks, the electro-mechanical parking
  brake's basic settings, and the Q7 (4L) module list.
- [vag-coding.net](https://www.vag-coding.net/tutorials-information/vcds-fap-regeneration/) (facts only): the
  second source of the VW DPF measuring blocks.
- [OpenRemap](https://github.com/v-arapidis/openremap-core) (MIT, facts only): the shapes of Bosch hardware and
  software numbers, Bosch ECU family names and VW/Audi part numbers that `fw info` looks for.
- [medc17-checksum-tool](https://github.com/ConnorHowell/medc17-checksum-tool) (MIT, facts only): the description
  of the Bosch MED17/EDC17 CVN as a CRC-32 over regions of the file.
- Bosch's [repair service ECU pages](https://www.bosch-repair-service.com/en/category/engine-control-unit/): the 0261/0281
  hardware number prefixes.
- Greg Cook's [CRC catalogue](https://reveng.sourceforge.io/crc-catalogue/): the CRC-32 parameters and check values.
  second source of the VW DPF measuring blocks, and the Q5 (8R) rear pad change steps.
- [CarPort](https://carport-obd.com/en/wiki/kwp2000-epb-service) (MPP-Engineering; facts only): the EPB
  service groups, the 12.0 V minimum and the KWP2000 protocol of module 53.
- The [OBDeleven forum](https://forum.obdeleven.com/) (facts only): the parking brake service channels and an
  owner's report that they differ on a 2014 Q5.
- [Ram Forum](https://www.ramforum.com/) owners (facts only): the Ram's ABS bleed sequence and the tools that
  run it; Stellantis bulletins and the NHTSA files published at static.nhtsa.gov: the ABS initialization
  routine and a dealer's bleed sequence; the Audi Q7 repair manual on manualslib.com: the Q7's pedal
  parking brake.
- [The Ranger Station](https://www.therangerstation.com/tech/ford-eec-iv-and-tfi-diagnostics-manual/) (Jim
  Oaks; facts only): the EEC-IV code meanings, the self-test hook-up and the KOEO and KOER steps.
- [troublecodes.net](https://www.troublecodes.net/ford/eec-iv/) (facts only): the second EEC-IV code list,
  with its engine notes, and the separator and digit timing.
- Ford's 1987 light truck Quick Test charts, as reproduced at
  [workshop-manuals.com](https://workshop-manuals.com/ford/bronco_ii_4wd/v6-177_2.9l/) (facts only): which
  codes the 2.9L sends in each test. Wikipedia's [Ford Bronco II](https://en.wikipedia.org/wiki/Ford_Bronco_II)
  article: the engine.
- Elm Electronics, for the ELM327 datasheet, and the editors of Wikipedia's
  [OBD-II PIDs](https://en.wikipedia.org/wiki/OBD-II_PIDs) table.
- [x-engineer.org](https://x-engineer.org/?p=5052) "OBD Diagnostic Service (Mode) $02": the cross-check for the
  freeze frame request and answer layout.
- [Flutter](https://github.com/flutter/flutter) and [lints](https://github.com/dart-lang/lints) (BSD-3-Clause): the app.
- [Cirrus Labs' Flutter images](https://github.com/cirruslabs/docker-images-flutter) (MIT): the app's build image.
- [cage](https://github.com/cage-kiosk/cage) (MIT): the laptop's kiosk, and the example its service follows.
- [ShellCheck](https://github.com/koalaman/shellcheck) (GPL-3.0, a dev tool, run from its image): the kiosk scripts' lint.

License: MIT ([LICENSE](LICENSE)).
