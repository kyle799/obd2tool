# Capability matrix

What the tool can do, by capability (ADR-0007). Class: **R** read, **W1** reversible change, **W2**
programming (docs/restricted-operations.md). Phase: docs/roadmap.md. Updated 2026-12-02.

## Capabilities

| Capability | Class | Layer / where | State | Needs before it can start |
|---|---|---|---|---|
| Adapter, protocol, VIN | R | `obd.py`, `info` | Works (synthetic tests) | First car run (2026-12-03 or later) |
| Supported PIDs, live values, logging | R | `obd.py`, `pids.py`, `live`, `log` | Works (synthetic tests) | First car run |
| Stored, pending, permanent codes; freeze frame | R | `obd.py`, `dtc` | Works (synthetic tests) | First car run |
| ECU discovery and identification (generic): name, calibration IDs, CVNs | R | `obd.py`, `ecus` | Works (synthetic tests), 2026-12-02 | First car run |
| Identity snapshot (`ecus --save`) | R | `cli.py`, `$OBD2TOOL_DATA_DIR/snapshots` | Works (synthetic tests), 2026-12-02 | - |
| Bit-field PIDs (monitor status), service 06 decoding | R | data format | Not started (status F3) | ADR for the data format change |
| K-line / J1850 | R | link | Not started (F1) | Only if a car needs it |
| UDS read client (22 ReadDataByIdentifier, 19 ReadDTCInformation) | R | protocols | Not started | ADR: services and addressing commands (`ATSH`, `ATCRA`...) on the read lists |
| Audi/VW module discovery and reads (KWP2000 over TP2.0, UDS) | R | link (TP2.0), `makes/vag` | Not started (F5) | Same ADR, plus a TP2.0 link |
| Ram module reads behind the gateway | R | `makes/stellantis` | Not started | Access method (docs/access-methods.md); bypass cable bought and checked on the bench |
| Ford EEC-IV self-test codes (Bronco II) | R | separate link | Not started | Its own ADR; separate hardware |
| Simulated ECUs (J1979, UDS, KWP) | - | `sim/` | Partly: the transcript replayer answers fixed requests | Nothing (no hardware) |
| Bench ECU harness | - | docs, hardware | Not started | Owner's bench hardware |
| Change plans, approval, write guard, run log | - | plans, guards | Not started | ADR-0007 accepted |
| Clear codes | W1 (RO-1) | operations | Not started | Write guard; its own ADR |
| Active tests, routines | W1 (RO-2) | operations | Not started | Its own ADR |
| Coding and adaptations | W1 (RO-4) | `makes/*`, operations | Not started | UDS/KWP reads; write guard; its own ADR per make |
| Module dependency analysis, configuration research | R | `makes/*`, vehicle profiles | Not started | Manufacturer reads |
| Coding out removed modules | W1 (RO-5) | `makes/*` | Not started; none authorized | A vehicle or swap project ADR |
| Distance and hours readings (odometer A6, run time 1F/7F, since-clear 31/4E) | R | `data/*.toml`, `live` | Works (synthetic tests): 7F added 2026-12-02 | First car run |
| Rebuild and maintenance counters kept by the tool | - | store | Not started | Store (phase 5) |
| Service counter reset | W1 (RO-13) | `makes/*`, operations | Not started | Its own ADR per make |
| Replacement-module init: VIN, mileage, with donor provenance | W1 (RO-6, RO-12) | `makes/*`, operations | Not started | Its own ADR; write guard |
| Configuration backup and restore | R / W1 (RO-4) | store, operations | Not started | Coding reads |
| Firmware / calibration backup | R or W1 (RO-7) | store, `makes/*` | Not started | Authorized security access for that module |
| Calibration management (identify, compare, version) | R | store | Started: calibration IDs and CVNs are read | Backups |
| Calibration or firmware write | W2 (RO-8) | operations | Not started | Backups, bench recovery, its own ADR |
| Engine swap integration | W1/W2 (RO-9) | per project | Not started | A project ADR per swap |
| C tables for the ESP32 | - | generator | Not started (F6) | When truck_computer needs it |

## Per vehicle

What has been read from each car (docs/vehicles.md). Everything here is unverified until the first runs.

| Vehicle | Generic OBD-II | Manufacturer access | Notes |
|---|---|---|---|
| 2009 Audi Q7 | Expected, unverified | KWP2000/TP2.0 or UDS per module: unknown | First car to read |
| 2011 Audi Q5 | Expected, unverified | Unknown | |
| 2013 VW Jetta TDI | Expected, unverified | Unknown | Diesel: emissions systems are X1 |
| 2022 Ram 2500 (6.7 Cummins) | Expected, unverified | Behind the security gateway: AutoAuth or bypass cable (docs/access-methods.md) | Diesel: emissions systems are X1 |
| 1987 Ford Bronco II | No OBD-II | EEC-IV self-test | Doesn't start today (owner) |
