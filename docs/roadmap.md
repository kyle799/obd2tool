# Roadmap

Phases for ADR-0007. A phase starts once the ADRs it names are Accepted. A W1 change runs on a car with the
owner's session approval (ADR-0011); programming (W2) needs a hashed plan and a confirmed run (ADR-0007
section 3). Updated 2026-12-03 (ADR-0026: the whole platform is in scope; phases 11-15 added; 11, 12, 13 and 15 built on synthetic data the same day; regeneration in phase 14, ADR-0036; offline file analysis in phase 4, ADR-0042). Updated 2026-12-03 (ADR-0026: the whole platform is in scope; phases 11-15 added; 11, 12, 13 and 15 built on synthetic data the same day; regeneration in phase 14, ADR-0036; brake procedures in phase 14, ADR-0040).

| Phase | What | Class | Needs | State |
|---|---|---|---|---|
| 0 | Generic OBD-II reads: `info`, `pids`, `live`, `log`, `dtc` | R | ADR-0002 | Done (synthetic tests) |
| 1 | ECU identification (`ecus`), snapshots and `compare`, VIN disagreement flag; provenance register; first real run on each car; vehicles.md filled in | R | - | `ecus`, `compare`, VIN flag, register (ADR-0018) and starter profiles (ADR-0019) done 2026-12-02; car runs from 2026-12-03 |
| 2 | Decoding gaps: monitor status bits, service 06 | R | ADR-0017 | Bit fields and readiness built 2026-12-02; service 06 (`obd-tests`, ADR-0035) built on the simulator 2026-12-03 |
| 3 | Manufacturer reads: UDS read client; TP2.0 link and KWP2000 for Audi/VW; module discovery; vehicle profiles | R | ADR-0008 | Built and tested on the simulator 2026-12-02; ADR-0008 and ADR-0010 accepted; car runs and vehicle profiles next |
| 4 | Simulated ECUs that answer UDS/KWP like a module; bench harness notes; offline firmware, configuration and calibration analysis | - | ADR-0042 for the file analysis | Offline file analysis built 2026-12-03 on synthetic files (ADR-0042): `fw info` (format, hashes, entropy, identifiers, CRC-32 against the car's CVNs), `fw compare`, `fw convert` (Intel HEX, S-record, binary). Open: the CVN method per maker (F34), FRF/SGO (not opened). Bench harness notes not started |
| 5 | Write infrastructure. W1: session approvals, write guard, run log (ADR-0011). W2: plan format, runner, backup store | - | ADR-0007 Accepted; ADR-0009 (plan format); a guard and runner ADR | W1 path built 2026-12-02. W2: plan format built (ADR-0009 proposed); runner and backup store not started |
| 6 | First W1 operation: clear codes (RO-1) | W1 | ADR-0012 | Built on the simulator 2026-12-02; first car run next |
| 6a | Active tests (RO-2) and service resets (RO-13) | W1 | ADR-0015; an ADR for resets; per-make facts from cited sources | UDS `io-control` and `routine` built on the simulator 2026-12-02; KWP tests and service resets not started. Service intervals for UDS counters built on the simulator 2026-12-03 (`service`, `service-reset`, ADR-0030) |
| 7 | Coding and adaptations, configuration backup and restore, per make (Audi/VW first) | W1 | ADR-0014, ADR-0034; ADR per make; vehicle profiles | UDS `write-did` built on the simulator 2026-12-02. Configuration backup and restore built on the simulator 2026-12-03 (ADR-0034): `backup` (UDS and VW/Audi KWP, raw), `backup compare`, `restore` for UDS modules; no car's configuration identifiers known (F32). VW KWP coding, its restore and adaptations not started (F17) |
| 8 | Firmware and calibration backups where authorized security access exists (RO-7) | R/W1 | ADR per make | Not started |
| 9 | Calibration management and writes (RO-8): bench first | W2 | ADR; bench recovery proven | Not started |
| 10 | Engine swap integration (RO-9) | W1/W2 | A project ADR per swap | Not started |
| 11 | Telemetry: `log --format truck` and `telemetry decode` (`O` lines of the truck_computer log); C table generator `gen-c` | R | ADR-0027 | Built 2026-12-03 (synthetic; the header is compiled in the tests). Open: the board writing `O` lines and the server reading them (truck_computer) |
| 12 | Raw CAN link next to the ELM327 one: `--can INTERFACE` (SocketCAN), every command | R, then as the command | ADR-0028 | Built 2026-12-03 on the simulated bus; first hardware run open (F29) |
| 13 | Bus messages (normal traffic): candump captures, `bus record/summary/diff/decode`, per-vehicle definitions of messages and comfort commands, a simulated body controller | R (receive only, offline) | ADR-0029 | Tools and format built 2026-12-03 on made-up data; no real capture or definition yet (F28, F30) |
| 14 | Stationary maintenance procedures: parking brake service, ABS bleeding, DPF regeneration, per vehicle | W1 | ADR-0015 for UDS routines; ADR-0036 for regeneration; an ADR for VW/Audi basic settings; identifiers from the car or a cited source | `regen` built on the simulator 2026-12-03 (ADR-0036), with the Ram's and the Jetta's procedures recorded unverified and no start request known (F33). Parking brake and ABS: `procedure` and `[[procedure]]` rows built on the simulator 2026-12-03 (ADR-0040); the Q5's rear pad change and the Ram's ABS bleed and initialization recorded unverified, no request known (F35); the Q7 (4L) has a pedal parking brake |
| 15 | Remote start: start conditions as data and `bus start-check`. The start sequence and the start itself run on the truck_computer board | R here | ADR-0029; captures from each car | Start check built 2026-12-03 on made-up data; no car's conditions known |

Side tracks, any time: K-line/J1850 if a car needs it (F1). EEC-IV self-test for the Bronco II: built
2026-12-03 (ADR-0041), `eec4 decode`, `codes`, `howto`, offline, from public sources; next, the first KOEO
reading on the truck, and later a logger on the STO pin for `eec4 decode --pulses`.
