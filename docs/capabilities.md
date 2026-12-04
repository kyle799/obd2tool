# Capability matrix

What the tool can do, by capability (ADR-0007). Two separate questions, two columns. Updated 2026-12-03.
The owner's eight platform capabilities (ADR-0026) are the first table; the detail is in the tables after it.

**Technical:** **Supported**: built and tested (against synthetic data unless a car is named).
**Unsupported**: not built, or known not to work; the reason is given. **Not researched**: whether it can
work here isn't known yet.

**Gate:** **None**: a read, or offline work on files. **Auth**: the capability's ADR plus the owner's session
approval (W1, ADR-0011), or a hashed plan and a confirmed run (W2, ADR-0007 section 3). **Auth + review**: also a regulatory review (docs/restricted-operations.md). **Prohibited**:
on the X list; no authorization exists.

A read that needs a new service or adapter command on the read allowlists also needs an ADR first; the
"Next" column says so.

## The platform's eight capabilities (ADR-0026)

"Port" is what works through the OBD-II connector with the adapter. "Beyond the port" is what needs the
truck_computer board's CAN access; this repo holds its data, simulator models and tests.

| Capability | Port: state | Beyond the port: state | Still needed |
|---|---|---|---|
| Manufacturer trouble codes, read | Works on the Q7 (TP2.0) and the Ram (UDS, through the gateway), 2026-12-03 | - | Q7 engine and transmission don't open a channel (F25); Q5 and Jetta unread |
| Manufacturer trouble codes, clear | Built (simulator): `clear-codes` | - | First car run (F15); the Ram needs the bypass cable or an authorized unlock |
| Live telemetry to the home server | `live` and `log` work on the Q7 and Ram; no output in the server's format | Not built: C tables (F6) | Roadmap phase 11 |
| Module discovery and communication | Works on the Q7 and Ram | Not built: raw CAN link | Roadmap phase 12 |
| Comfort features (windows, lighting, climate) | UDS output tests built (simulator): `io-control`; VW/Audi KWP output tests not built | Not built: no bus message data or format | Output identifiers per car (F19); roadmap phase 13 |
| Stationary maintenance (parking brake service, ABS bleeding) | UDS `routine` built (simulator); VW/Audi basic settings not built | - | Routine identifiers and basic-settings requests from the car or a cited source; which cars have an electronic parking brake is unread; roadmap phase 14 |
| Service interval reset | Not built | - | VW/Audi adaptation requests and the cars' channels (F17) |
| Module configuration backup and restore | UDS: `did`, `sweep` and `write-did` built (simulator); no backup store. VW/Audi coding read and write not built | - | Roadmap phase 7; security access per module (RO-3) |
| Remote engine start | No diagnostic service starts an engine; the readings a start depends on are not identified for any car | Not built: data, simulator model, tests. The start runs on the truck_computer board | Roadmap phase 15 |

## Reads, analysis and infrastructure

| Capability | Technical | Gate | Where | Next |
|---|---|---|---|---|
| Adapter, protocol, VIN | Supported | None | `info` | First car run (from 2026-12-03) |
| Supported PIDs, live values, logging | Supported | None | `pids`, `live`, `log` | First car run |
| Stored, pending, permanent codes; freeze frame | Supported | None | `dtc` | First car run |
| ECU discovery and identification (generic): name, calibration IDs, CVNs | Supported | None | `ecus` | First car run |
| VIN disagreement between ECUs (provenance flag) | Supported | None | `ecus` | First car run |
| Identity snapshots and comparing them | Supported | None | `ecus --save`, `compare` | - |
| Distance and hours readings (PIDs A6, 1F, 7F, 31, 4E) | Supported | None | `live --pids` | First car run: which PIDs each car supports |
| Diesel and aftertreatment readings (EGR, boost and VGT, exhaust pressure and temperatures, DPF, NOx, DEF; standard PIDs) | Supported (synthetic) | None | `live --pids diesel`, `log --pids diesel` | First diesel run: which PIDs each car supports |
| Readiness monitors, fuel system status (bit-field PIDs 01, 41, 03) | Supported (synthetic) | None | `dtc`, `live` | First car run |
| Service 06 decoding | Unsupported: needs its own format | None | data format | When needed |
| K-line / J1850 | Unsupported: only CAN is handled (F1) | None | link | Only if a car needs it |
| UDS reads (22, 19, 3E): identification, DTCs, any identifier | Supported (simulator) | None | `uds.py`, `module-dtc`, `did` | First car run |
| UDS module discovery, 11 and 29-bit | Supported (simulator) | None | `discovery.py`, `modules` | First car run |
| VW TP2.0 + KWP2000: discovery, identification (1A 9B), DTCs (18), measuring blocks (21, raw) | Supported; on the Q7 27 modules answer, timing being tuned (ADR-0024, F25) | None; the KWP session (10 89) is sent when a module needs it (ADR-0010) | `tp20.py`, `kwp.py`, `modules --tp20` | First run on the Q7 |
| Discovery sweep of one module (KWP 21 nn groups, 1A 9B, 18; UDS 22 range) | Supported (simulator); unverified on a car | None | `sweep`, `compare` | First run on the Q7 |
| VW/Audi module supported-functions query (31 B8 00 00) | Supported (simulator); layout from an emulator's source, unverified on a car | None | `module-functions` | First run on the Q7 |
| VW/Audi measuring blocks decoded (KWP 21 nn) | Supported (simulator); formulas from public sources, unverified on a car | None | `blocks` | First run on the Q7 |
| Ram module reads behind the gateway | Not researched (docs/access-methods.md, F9) | None | `makes/stellantis` | First Ram session, reads only |
| Ford EEC-IV self-test codes | Not researched | None | separate link | Its own ADR |
| Module dependency analysis, configuration research | Unsupported: needs manufacturer reads | None | `makes/*`, profiles | Manufacturer reads |
| Provenance register | Supported (synthetic snapshots): `provenance` | None | `provenance.py` | First snapshots from the cars |
| Measuring block field names | Supported: per vehicle, module, group and field, from the profile; none recorded yet | None | `profiles.py`, `[[block_field]]` | Name fields at the car |
| Vehicle profiles | Supported: five starter profiles; local findings overlay and record commands (ADR-0022); the Ram has unverified module rows from public sources | None | `profiles.py`, `data/vehicles/` | Fill in from the cars |
| Rebuild and maintenance counters kept by the tool | Unsupported: not built | None | store | Roadmap phase 5 |
| Firmware analysis (image structure, checksums, CVN, diff) | Unsupported: not built | None | analysis | Any time: offline |
| Configuration management (decode, diff, version coding data) | Unsupported: not built | None | config | With coding reads |
| Calibration analysis (identify, compare, record source) | Unsupported: calibration IDs and CVNs are read; nothing else | None | analysis | With backups |
| Simulated adapter and modules (UDS, TP2.0/KWP) | Supported: `sim.py` | None | `sim.py` | J1979 answers beyond 01 00; used by tests today |
| Bench ECU harness | Not researched | None to build; Auth for writes | hardware | The owner's bench hardware |
| Session approvals, write guard, parked check, run log (W1) | Supported (simulator) | None | `approvals.py`, `safety.py`, `writes.py` | First car run |
| Plan format, digest, confirmation check (W2) | Supported (synthetic plans; no capability registered) | None | `plan.py`, `plan FILE` | ADR-0009 accepted |
| Write guard, runner, run log, backup store | Unsupported: not built | None to build (simulator only) | programming | Its ADR, after ADR-0009 |
| C tables for the ESP32 | Unsupported: not built (F6) | None | generator | Roadmap phase 11 (ADR-0026) |
| Telemetry output in the home server's format | Unsupported: not built | None | `live`, `log` | Roadmap phase 11 |
| Raw CAN link (SocketCAN, the board) | Unsupported: not built | As the command sent over it | link | Roadmap phase 12; its ADR |
| Bus captures and bus message definitions (normal traffic) | Unsupported: not built; no capture exists | None (offline) | data, analysis | Roadmap phase 13; format ADR after the first capture |
| Remote start readings, sequence data and simulator model | Unsupported: not built | None | data, `sim.py` | Roadmap phase 15 |

## Writes (each needs its own ADR before it is built)

| Capability | Technical | Gate | Restricted operation |
|---|---|---|---|
| Clear codes (OBD 04, UDS 14, KWP 14) | Supported (simulator); KWP form unverified on a car | Auth | RO-1 |
| Active tests: UDS output control and routines | Supported (simulator): `io-control`, `routine` | Auth | RO-2 |
| Active tests over KWP (VW/Audi output tests), OBD service 08 | Unsupported: not built; requests need a cited source | Auth | RO-2 |
| Security access, programming sessions | Not researched per module | Auth, per module | RO-3 |
| Coding: write one UDS identifier | Supported (simulator): `write-did` | Auth | RO-4 |
| VW/Audi coding and adaptations over KWP; named coding definitions; configuration restore | Unsupported: not built; requests need a cited source | Auth | RO-4 |
| Coding out a removed module | Unsupported: not built; none authorized | Auth, in a project ADR | RO-5 |
| Replacement-module VIN initialization | Unsupported: not built | Auth | RO-6 |
| Firmware or calibration backup | Not researched per module | Auth (if it needs RO-3) | RO-7 |
| Firmware or calibration write: manufacturer release or own backup | Unsupported: not built | Auth | RO-8 |
| Firmware or calibration write: any other source | Unsupported: not built | Auth + review | RO-8 |
| Engine swap integration | Not researched | Auth + review | RO-9 |
| Replacement-module mileage or hours initialization | Unsupported: not built | Auth (+ review if not established) | RO-12 |
| Service counter reset | Not researched per make | Auth | RO-13 |
| Adapter configuration writes | Unsupported: refused by `safety.py` | Auth | RO-11 |

## Prohibited

| Capability | Gate | Why |
|---|---|---|
| Emissions control or monitor defeat, on any vehicle | Prohibited | X1 |
| Defeating security access, immobilizers or keys | Prohibited | X2 |
| Writes or active tests while moving | Prohibited | X3 |
| False mileage or hours; a VIN other than the recipient vehicle's | Prohibited | X4 |

## Per vehicle

What has been read from each car (docs/vehicles.md). Everything here is unverified until the first runs.

| Vehicle | Generic OBD-II | Manufacturer access | Notes |
|---|---|---|---|
| VW TP2.0 + UDS reads (identification, DTCs 19 02) | Supported (simulator), for modules that refuse KWP | None; reads only (ADR-0025) | `tp20.py` `UdsOverTp20`, `module-dtc --tp20`, `did --tp20` | Re-run on the Q7 |
| 2009 Audi Q7 | Works (2026-12-03): engine 7E8, transmission 7E9 | TP2.0: 27 modules answer; KWP and UDS-inside-TP2.0 modules (ADR-0024, ADR-0025) | First car read 2026-12-03 |
| 2011 Audi Q5 | Not researched (expected) | Not researched | |
| 2013 VW Jetta TDI | Not researched (expected) | Not researched | |
| 2022 Ram 2500 (6.7 Cummins) | Not researched (expected) | Not researched: AutoAuth or bypass cable (docs/access-methods.md) | |
| 1987 Ford Bronco II | Unsupported: no OBD-II | Not researched: EEC-IV self-test | Doesn't start today (owner) |
