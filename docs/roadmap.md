# Roadmap

Phases for ADR-0007. A phase starts once the ADRs it names are Accepted. A W1 change runs on a car with the
owner's session approval (ADR-0011); programming (W2) needs a hashed plan and a confirmed run (ADR-0007
section 3). Updated 2026-12-03 (ADR-0026: the whole platform is in scope; phases 11-15 added).

| Phase | What | Class | Needs | State |
|---|---|---|---|---|
| 0 | Generic OBD-II reads: `info`, `pids`, `live`, `log`, `dtc` | R | ADR-0002 | Done (synthetic tests) |
| 1 | ECU identification (`ecus`), snapshots and `compare`, VIN disagreement flag; provenance register; first real run on each car; vehicles.md filled in | R | - | `ecus`, `compare`, VIN flag, register (ADR-0018) and starter profiles (ADR-0019) done 2026-12-02; car runs from 2026-12-03 |
| 2 | Decoding gaps: monitor status bits, service 06 | R | ADR-0017 | Bit fields and readiness built 2026-12-02; service 06 not started |
| 3 | Manufacturer reads: UDS read client; TP2.0 link and KWP2000 for Audi/VW; module discovery; vehicle profiles | R | ADR-0008 | Built and tested on the simulator 2026-12-02; ADR-0008 and ADR-0010 accepted; car runs and vehicle profiles next |
| 4 | Simulated ECUs that answer UDS/KWP like a module; bench harness notes; offline firmware, configuration and calibration analysis | - | - | Not started |
| 5 | Write infrastructure. W1: session approvals, write guard, run log (ADR-0011). W2: plan format, runner, backup store | - | ADR-0007 Accepted; ADR-0009 (plan format); a guard and runner ADR | W1 path built 2026-12-02. W2: plan format built (ADR-0009 proposed); runner and backup store not started |
| 6 | First W1 operation: clear codes (RO-1) | W1 | ADR-0012 | Built on the simulator 2026-12-02; first car run next |
| 6a | Active tests (RO-2) and service resets (RO-13) | W1 | ADR-0015; an ADR for resets; per-make facts from cited sources | UDS `io-control` and `routine` built on the simulator 2026-12-02; KWP tests and service resets not started |
| 7 | Coding and adaptations, configuration backup and restore, per make (Audi/VW first) | W1 | ADR-0014; ADR per make; vehicle profiles | UDS `write-did` built on the simulator 2026-12-02; VW KWP coding and adaptations not started |
| 8 | Firmware and calibration backups where authorized security access exists (RO-7) | R/W1 | ADR per make | Not started |
| 9 | Calibration management and writes (RO-8): bench first | W2 | ADR; bench recovery proven | Not started |
| 10 | Engine swap integration (RO-9) | W1/W2 | A project ADR per swap | Not started |
| 11 | Telemetry: `live`/`log` output in the home server's format; C table generator for the board's poller (F6) | R | ADR-0026; the server's topic and line formats (truck_computer docs/server.md) | Not started |
| 12 | Raw CAN link next to the ELM327 one (SocketCAN or the board), so every command runs over a CAN interface | R, then as the command | ADR-0026; an ADR for the link and what the guard checks on it | Not started |
| 13 | Bus messages (normal traffic): capture format, offline decoding, per-vehicle message definitions; comfort features (windows, lighting, climate) as data with a simulator model | R (offline) | ADR-0026; an ADR for the format once the board's first listen-only capture exists | Not started |
| 14 | Stationary maintenance procedures: parking brake service, ABS bleeding, per vehicle | W1 | ADR-0015 for UDS routines; an ADR for VW/Audi basic settings; identifiers from the car or a cited source | Not started; no routine identifier known for any car (F19) |
| 15 | Remote start: the readings a start depends on, the bus messages and start sequence as data, a simulator model, tests. The start itself runs on the truck_computer board | R here | ADR-0026; captures from each car | Not started |

Side tracks, any time: K-line/J1850 if a car needs it (F1); EEC-IV
self-test for the Bronco II.
