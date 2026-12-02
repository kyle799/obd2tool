# Roadmap

Phases for ADR-0007. A phase starts once the ADRs it names are Accepted. Accepting an ADR permits building
and simulator testing only; no phase runs anything physical without an approved plan and a confirmed run
(ADR-0007 section 3). Updated 2026-12-02.

| Phase | What | Class | Needs | State |
|---|---|---|---|---|
| 0 | Generic OBD-II reads: `info`, `pids`, `live`, `log`, `dtc` | R | ADR-0002 | Done (synthetic tests) |
| 1 | ECU identification (`ecus`), snapshots and `compare`, VIN disagreement flag; provenance register; first real run on each car; vehicles.md filled in | R | - | `ecus`, `compare`, VIN flag done 2026-12-02; register not started; car runs from 2026-12-03 |
| 2 | Decoding gaps: monitor status bits, service 06 | R | Data format ADR (F3) | Not started |
| 3 | Manufacturer reads: UDS read client; TP2.0 link and KWP2000 for Audi/VW; module discovery; vehicle profiles | R | ADR-0008 | Built and tested on the simulator 2026-12-02; car runs and vehicle profiles next |
| 4 | Simulated ECUs that answer UDS/KWP like a module; bench harness notes; offline firmware, configuration and calibration analysis | - | - | Not started |
| 5 | Write infrastructure: plan format, hash and approval, write guard, runner, run log, backup store. Tested against simulators only; no write operation registered | - | ADR-0007 Accepted; ADR-0009 (plan format); a guard and runner ADR | Plan format, digest and confirmation check built 2026-12-02 (ADR-0009 proposed); guard, runner, run log, backup store not started |
| 6 | First W1 operation: clear codes (RO-1), on a simulator, then a car with an approved plan | W1 | Its ADR | Not started |
| 7 | Coding and adaptations, configuration backup and restore, per make (Audi/VW first) | W1 | ADR per make; vehicle profiles | Not started |
| 8 | Firmware and calibration backups where authorized security access exists (RO-7) | R/W1 | ADR per make | Not started |
| 9 | Calibration management and writes (RO-8): bench first | W2 | ADR; bench recovery proven | Not started |
| 10 | Engine swap integration (RO-9) | W1/W2 | A project ADR per swap | Not started |

Side tracks, any time: C table generator for the ESP32 (F6); K-line/J1850 if a car needs it (F1); EEC-IV
self-test for the Bronco II.
