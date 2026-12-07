# Capability matrix

What the tool can do, by capability (ADR-0007). Two separate questions, two columns. Updated 2026-12-03.
The owner's eight platform capabilities (ADR-0026) are the first table; the detail is in the tables after it.

**Technical:** **Supported**: built and tested (against synthetic data unless a car is named).
**Unsupported**: not built, or known not to work; the reason is given. **Not researched**: whether it can
work here isn't known yet.

Anything a module accepts can also be sent by hand with `send` under the `raw` approval (ADR-0031); the
rows below are what the tool's own commands do.

**Gate:** **None**: a read, or offline work on files. **Auth**: the capability's ADR plus the owner's session
approval (W1, ADR-0011), or a hashed plan and a confirmed run (W2, ADR-0007 section 3).

A read that needs a new service or adapter command on the read allowlists also needs an ADR first; the
"Next" column says so.

## The platform's eight capabilities (ADR-0026)

"Port" is what works through the OBD-II connector with the adapter. "Beyond the port" is what needs the
truck_computer board's CAN access; this repo holds its data, simulator models and tests.

| Capability | Port: state | Beyond the port: state | Still needed |
|---|---|---|---|
| Manufacturer trouble codes, read | Works on the Q7 (TP2.0) and the Ram (UDS, through the gateway), 2026-12-03 | - | Q7 engine and transmission don't open a channel (F25); Q5 and Jetta unread |
| Manufacturer trouble codes, clear | Built (simulator): `clear-codes` | - | First car run (F15); the Ram needs the bypass cable or an authorized unlock |
| Live telemetry to the home server | `live` and `log` work on the Q7 and Ram; `log --format truck` writes the server's log lines (synthetic, ADR-0027) | C tables built: `gen-c` (ADR-0027) | The board writing `O` lines and the server reading them (truck_computer) |
| Module discovery and communication | Works on the Q7 and Ram | Raw CAN link built (simulated bus): `--can` (ADR-0028) | First hardware run (F29) |
| Comfort features (windows, lighting, climate) | UDS output tests built (simulator): `io-control`; VW/Audi KWP output tests not built | Format, capture tools and a simulated body controller built (made-up data, ADR-0029); no real message known | Output identifiers per car (F19); captures from each car (F28) |
| Stationary maintenance (parking brake service, ABS bleeding) | `procedure` built (simulator, both links; ADR-0040): the documented steps from the profile's `[[procedure]]` row, run in order with Enter between them once the row has requests. Rows from public sources, unverified, without requests: Q5 rear pad change (53, basic settings 007/006/010), Ram ABS bleed and ABS initialization. The Q7 (4L) has a pedal parking brake | - | The requests per car (F35): Q5, the KWP basic settings requests (F17) or a capture; Ram, a capture of a scan tool through the bypass cable |
| DPF regeneration, parked and while driving | `regen` built (simulator, both links; ADR-0036): readings, conditions and the documented procedure from the profile's `[[regen]]` row; the start and stop requests once the row has them. Ram and Jetta rows recorded from public sources, unverified, without a request | - | The start request per car (F33): Ram, a capture of AlfaOBD through the bypass cable; Jetta, the KWP basic settings and adaptation requests (F17) |
| Service intervals, see and reset | `service` and `service-reset` built (simulator, UDS; ADR-0030). No counter's identifier is known for any car | - | Find each car's identifiers (F31); VW/Audi adaptation requests and channels (F17); on the Ram a reset needs the bypass cable |
| Module configuration backup and restore | Built (simulator, both links; ADR-0034): `backup` (UDS identifiers; VW/Audi KWP identification with the short coding, raw), `backup compare`, `restore` for UDS modules under `coding`. VW/Audi KWP coding restore not built (F17) | - | Which identifiers hold each car's configuration (F32); KWP coding write request; security access per module (RO-3) |
| Remote engine start | No diagnostic service starts an engine; the readings a start depends on are not identified for any car. Ram: owners report the factory remote start can be enabled in the body computer's configuration, plus a programmed fob and a hood switch (unverified, status F38; docs/operations.md) | Start conditions as data and `bus start-check` built (made-up data, ADR-0029). The start sequence and the start run on the truck_computer board | Each car's conditions from captures; the board's sequence (truck_computer ADR-0016) |

## Reads, analysis and infrastructure

| Capability | Technical | Gate | Where | Next |
|---|---|---|---|---|
| Adapter, protocol, VIN | Supported | None | `info` | First car run (from 2026-12-03) |
| Supported PIDs, live values, logging | Supported | None | `pids`, `live`, `log` | First car run |
| Stored, pending, permanent codes; freeze frame | Supported | None | `dtc` (freeze frame 0, service 02; the practice car has a made-up one, both links) | First car run |
| ECU discovery and identification (generic): name, calibration IDs, CVNs | Supported | None | `ecus` | First car run |
| VIN disagreement between ECUs (provenance flag) | Supported | None | `ecus` | First car run |
| Identity snapshots and comparing them | Supported | None | `ecus --save`, `compare` | - |
| Distance and hours readings (PIDs A6, 1F, 7F, 31, 4E) | Supported | None | `live --pids` | First car run: which PIDs each car supports |
| Diesel and aftertreatment readings (EGR, boost and VGT, exhaust pressure and temperatures, DPF, NOx, DEF; standard PIDs) | Supported (synthetic) | None | `live --pids diesel`, `log --pids diesel` | First diesel run: which PIDs each car supports |
| Readiness monitors, fuel system status (bit-field PIDs 01, 41, 03) | Supported (synthetic) | None | `dtc`, `live` | First car run |
| Service 06 decoding (on-board monitor test results against limits) | Supported (simulator); tables from two GPL libraries read for facts and GM's published tables (ADR-0035) | None | `obd-tests`, `monitors.py`, `data/sae_j1979_service06.toml` | First car run: compare with another scan tool's mode 6 screen |
| K-line / J1850 | Unsupported: only CAN is handled (F1) | None | link | Only if a car needs it |
| UDS reads (22, 19, 3E): identification, DTCs, any identifier | Supported (simulator) | None | `uds.py`, `module-dtc`, `did` | First car run |
| UDS module discovery, 11 and 29-bit | Supported (simulator) | None | `discovery.py`, `modules` | First car run |
| VW TP2.0 + KWP2000: discovery, identification (1A 9B), DTCs (18), measuring blocks (21, raw) | Supported; on the Q7 27 modules answer, timing being tuned (ADR-0024, F25) | None; the KWP session (10 89) is sent when a module needs it (ADR-0010) | `tp20.py`, `kwp.py`, `modules --tp20` | First run on the Q7 |
| Module configuration backup (UDS identifiers raw; KWP 1A 9B, 1A 9A, 31 B8 00 00 raw) and comparing two | Supported (simulator); unverified on a car (F32) | None | `backup`, `backup compare` | First backups at the cars |
| Discovery sweep of one module (KWP 21 nn groups, 1A 9B, 18; UDS 22 range) | Supported (simulator); unverified on a car | None | `sweep`, `compare` | First run on the Q7 |
| VW/Audi module supported-functions query (31 B8 00 00) | Supported (simulator); layout from an emulator's source, unverified on a car | None | `module-functions` | First run on the Q7 |
| VW/Audi measuring blocks decoded (KWP 21 nn) | Supported (simulator); formulas from public sources, unverified on a car | None | `blocks` | First run on the Q7 |
| VW/Audi KWP2000 login, basic settings, adaptation, short coding, output tests (27, 31 B8/B9/BA/BB, 32 B8, 3B 9A) | Requests recorded as data from one source, unverified (ADR-0044); `send --tp20` names them; no command of its own | `raw` (ADR-0031) | `send --tp20 ADDR`, `vagkwp.py`, `data/vag_kwp2000_requests.toml` | First try by hand on a parked car (F17) |
| Ram module reads behind the gateway | Not researched (docs/access-methods.md, F9) | None | `makes/stellantis` | First Ram session, reads only |
| Ford EEC-IV self-test codes (1987 Bronco II, no OBD-II) | Supported offline (synthetic pulses): codes decoded and split at the separator, pulse recordings decoded; 37 codes of the 2.9L from Ford's charts and two code lists, unverified on the truck (ADR-0041) | None: nothing is sent | `eec4 decode/codes/howto`, `eec4.py`, `data/ford_eec4_codes.toml` | First KOEO reading on the truck with a meter or lamp |
| Module dependency analysis, configuration research | Unsupported: needs manufacturer reads | None | `makes/*`, profiles | Manufacturer reads |
| Provenance register | Supported (synthetic snapshots): `provenance` | None | `provenance.py` | First snapshots from the cars |
| Measuring block field names | Supported: per vehicle, module, group and field, from the profile; none recorded yet | None | `profiles.py`, `[[block_field]]` | Name fields at the car |
| Vehicle profiles | Supported: five starter profiles; local findings overlay and record commands (ADR-0022); the Ram has unverified module rows from public sources | None | `profiles.py`, `data/vehicles/` | Fill in from the cars |
| Rebuild and maintenance counters kept by the tool | Unsupported: not built | None | store | Roadmap phase 5 |
| Firmware analysis (format, hashes, entropy, identifiers, CRC-32 against CVNs, diff, HEX/S-record conversion) | Supported (synthetic files): `fw info`, `fw compare`, `fw convert` (ADR-0042). FRF and SGO named, not opened; ODX blocks unpacked only when plain | None | `fw.py` | The CVN algorithm per maker (F34); a first real file |
| Configuration management (decode, diff, version coding data) | Partly: backups and their diff (`backup compare`, ADR-0034) keep raw values; decoding is not built | None | config | Named coding definitions per make |
| Calibration analysis (identify, compare, record source) | Partly: calibration IDs and CVNs are read (`ecus`); a file is searched for them and its CRC-32s matched against the CVNs (`fw info --snapshot`, ADR-0042); recording a file's source is not built | None | `fw.py` | With backups (phase 8) |
| Simulated adapter and modules (UDS, TP2.0/KWP) | Supported: `sim.py` | None | `sim.py` | J1979 answers beyond 01 00; used by tests today |
| Bench ECU harness | Not built: the TDI engine computer's harness from the owner's wiring diagram (ADR-0045) | None to build; Auth for writes | hardware | The owner's bench hardware; docs/operations.md "Bench" |
| Session approvals, write guard, parked check, run log (W1) | Supported (simulator) | None | `approvals.py`, `safety.py`, `writes.py` | First car run |
| Plan format, digest, confirmation check (W2) | Supported: format 1 (synthetic) and format 2 for programming, `plan FILE --new` (ADR-0009 accepted 2026-12-03, ADR-0043) | None | `plan.py`, `plan FILE` | - |
| Programming runner, write guard (`programming`), run log and report, firmware backup store | Supported (simulator, both links; ADR-0043): `flash`, `fw read`; key algorithms in `keys.py` (only the made-up `sim`) | Auth: `programming` and the plan's confirmation | `flash.py`, `keys.py`, `sim.Bootloader` | A real module's key algorithm, files and block sizes (F37) |
| C tables for the ESP32 | Supported (compiled and compared with Python in the tests): `gen-c` | None | `cgen.py` | Use in the firmware (F6) |
| Telemetry lines of the truck_computer log (`O`) | Supported (synthetic) | None | `log --format truck`, `telemetry decode` | The board and server side (truck_computer) |
| Raw CAN link (SocketCAN) | Supported (simulated bus only) | As the command sent over it | `--can`, `canlink.py` | First hardware run (F29) |
| Bus captures: record (receive only), summary, diff | Supported (synthetic) | None | `bus`, `buscap.py` | First capture at a car (F28) |
| Bus message, command and start-condition definitions; decode; start check | Supported (made-up practice file only) | None; nothing here sends a bus message | `busmsg.py`, `data/bus/` | Real definitions from captures (F30) |

## Writes (each needs its own ADR before it is built)

| Capability | Technical | Gate | Restricted operation |
|---|---|---|---|
| Clear codes (OBD 04, UDS 14, KWP 14) | Supported (simulator); KWP form unverified on a car | Auth | RO-1 |
| Active tests: UDS output control and routines | Supported (simulator): `io-control`, `routine`; the Ram's horn (BCM D0AD) verified 2026-12-07 | Auth | RO-2 |
| Ram cruise button presses on the bus (high idle) | Built (simulator), ADR-0051: `cruise-button` | Auth (`cruise-buttons`) | RO-2 |
| Active tests over KWP (VW/Audi output tests), OBD service 08 | Unsupported: not built; requests need a cited source | Auth | RO-2 |
| Security access, programming sessions | Supported (simulator) inside `flash` and `fw read`, through a key algorithm named in `keys.py` (only the made-up `sim`, ADR-0043); not researched per module | Auth, per module: `programming` and the plan | RO-3 |
| Coding: write one UDS identifier | Supported (simulator): `write-did` | Auth | RO-4 |
| Configuration restore, UDS: the backup's differing identifiers through `write-did` | Supported (simulator): `restore` (ADR-0034); identification (F180-F19F) skipped, by hand with `send` under `raw` | Auth: `coding` | RO-4 |
| VW/Audi coding and adaptations over KWP; named coding definitions; KWP configuration restore | Unsupported: not built; requests need a cited source (F17) | Auth | RO-4 |
| Coding out a removed module | Unsupported: not built; none authorized | Auth, in a project ADR | RO-5 |
| Replacement-module VIN initialization | Unsupported: not built | Auth | RO-6 |
| Firmware or calibration backup | Supported (simulator, both links): `fw read`, UDS upload or read memory, read twice, stored with a sidecar (ADR-0043); not researched per module | Auth: `programming` | RO-7 |
| Firmware or calibration write: manufacturer release or own backup | Supported (simulator, both links): `flash` from a hashed plan, UDS erase, download, transfer, check, reset (ADR-0043); no real module's files or key known (F37) | Auth: `programming` and the plan's confirmation | RO-8 |
| Firmware or calibration write: any other source | Same runner as above: the plan names any image by SHA-256 | Auth: `programming` and the plan's confirmation | RO-8 |
| Engine swap integration | Started: the 2013 Jetta's 2.0 TDI into the 1987 Bronco II, bench ECU first (ADR-0045, status F36); nothing read from the bench yet | Auth | RO-9 |
| Replacement-module mileage or hours initialization | Unsupported: not built | Auth | RO-12 |
| Service counter reset | Supported (simulator) for UDS counters with a profile row: `service-reset` (ADR-0030); no counter known for any car; VW/Audi KWP adaptation not built | Auth | RO-13 |
| Adapter configuration writes | Supported by hand: `send --at` (ADR-0032) | Auth: `raw` | RO-11 |
| Any request by hand, programming included (`send`) | Supported (simulator; both links) | Auth: the `raw` approval (ADR-0031) | any |

## Per vehicle

What has been read from each car (docs/vehicles.md). Everything here is unverified until the first runs.

| Vehicle | Generic OBD-II | Manufacturer access | Notes |
|---|---|---|---|
| Volvo 29-bit module addressing: `modules --volvo`, `--tx 1DD0xxxx` on the UDS commands | Built (simulator), ADR-0050 | None; reads only | `Target.volvo`, `discovery.scan_volvo`, `elm327.py` (`ATTP`, `ATCP`) | The XC90 T5 |
| KWP2000 on plain ISO-TP: identification, DTCs, measuring blocks; `probe` (how one module talks) | Built (simulator), ADR-0049 | None; reads only | `kwpisotp.py`, `--kwp-tx`, `probe` | The Q7 engine at 7E0 |
| VW TP2.0 + UDS reads (identification, DTCs 19 02) | Supported (simulator), for modules that refuse KWP | None; reads only (ADR-0025) | `tp20.py` `UdsOverTp20`, `module-dtc --tp20`, `did --tp20` | Re-run on the Q7 |
| 2009 Audi Q7 | Works (2026-12-03): engine 7E8, transmission 7E9 | TP2.0: 27 modules answer; KWP and UDS-inside-TP2.0 modules (ADR-0024, ADR-0025) | First car read 2026-12-03 |
| 2011 Audi Q5 | Not researched (expected) | Not researched | |
| 2013 VW Jetta TDI | Not researched (expected) | Not researched | |
| 2022 Ram 2500 (6.7 Cummins) | Not researched (expected) | Not researched: AutoAuth or bypass cable (docs/access-methods.md) | |
| 1987 Ford Bronco II | Unsupported: no OBD-II | EEC-IV self-test codes: `eec4` (ADR-0041), from public sources, unverified on the truck | Doesn't start today (owner); KOEO and memory codes can be read without the engine running |
