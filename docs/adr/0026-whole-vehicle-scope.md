# ADR-0026: The whole vehicle platform is in scope here: everything through the OBD-II port first, data and tests for what the truck_computer board will reach
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03); amended by ADR-0029 (bus format decided before the first capture); Never list removed by ADR-0033

## Context
The owner listed (2026-12-03) what the vehicle platform has to do on the owner's vehicles: read and clear
manufacturer trouble codes, live telemetry to the home server, module discovery and communication, comfort
features (windows, lighting, climate), stationary maintenance procedures (electronic parking brake service,
ABS bleeding), service interval resets, module configuration backup and restore, and remote engine start.

Until now this repo's scope was diagnostics through an ELM327 (ADR-0001, ADR-0007), with the ESP32 named only
as a later consumer of the PID tables (ADR-0004). Comfort control, telemetry upload and remote start were
treated as belonging to `~/truck_computer`.

The owner decided (2026-12-03): "all of these things are going to need to be features of this repo, I want to
be able to troubleshoot and learn and test everything we can through obd2, and I assume we're going to get
can access on the truck computer project, so I'd like to have as many data and tests here".

## Decision
- **All eight capabilities are features of this repo.** Each one gets, here: its data (requests, identifiers,
  routines, bus messages; every row with a source and verified or not, as in ADR-0019), a simulator model,
  tests, and a CLI command wherever it can be done through a diagnostic connection.
- **OBD-II port first.** Whatever a capability can do through the OBD-II connector is built, tried and
  learned here with the adapter before any other route: reads, clears, output tests, routines, resets,
  coding reads and writes. The port is the bench for troubleshooting and learning each car.
- **CAN access comes from the truck_computer board.** This repo is where the knowledge for it lives:
  - bus message definitions (normal traffic, not diagnostic requests) per vehicle, as data;
  - decoding and analysis of bus captures, offline;
  - a raw CAN link next to the ELM327 one (ADR-0004), so the same commands run over a CAN interface;
  - generated C tables for the firmware (status F6);
  - simulator models and tests for all of it.
  The firmware that sends and receives on the vehicle stays in `~/truck_computer` and is not changed from
  here; it takes this repo's data files.
- **Per capability:**

  | Capability | Through the OBD-II port, here | Beyond the port: data and tests here, run by the board |
  |---|---|---|
  | Manufacturer trouble codes, read and clear | `module-dtc`, `clear-codes` (ADR-0012) | - |
  | Live telemetry to the home server | `live`, `log`; a telemetry output in the server's format | PID and bus message tables for the board's poller and listener |
  | Module discovery and communication | `modules`, `sweep`, `did`, `blocks` | The same over the raw CAN link |
  | Comfort features | Output tests (`io-control`, ADR-0015; the VW/Audi KWP form when sourced) | The bus messages that operate windows, lighting and climate |
  | Stationary maintenance procedures | `routine` and VW/Audi basic settings, per procedure, from a cited source or the car | - |
  | Service interval reset | Per make (RO-13) | - |
  | Module configuration backup and restore | Coding and adaptation reads saved as backups; restore through `write-did` (ADR-0014) and the KWP form | - |
  | Remote engine start | No diagnostic service starts an engine. Here: the readings a start depends on (gear, brake, hood, doors, engine running, immobilizer state) and their tests | The bus messages and the start sequence as data, a simulator model of it; the board and its wiring do the start (truck_computer ADR-0016 for the Q7) |

- **What stays as it is:** the guard and the owner's session approval for every change (ADR-0011, ADR-0013);
  the hashed plan for programming (ADR-0007); the Never list in docs/restricted-operations.md (X1-X4); the
  rules for vehicle facts (docs/vehicles.md). A new service, adapter command or capability request on the
  lists still records itself in its own ADR; this ADR is the owner's OK to build these capabilities, so
  those ADRs record what was added and from which source.
- A new data format (bus messages, captures) is decided in its own ADR when the first capture exists.

## Consequences
- docs/capabilities.md, docs/roadmap.md and docs/status.md list the eight capabilities and what each still
  needs. The roadmap gains the telemetry, raw CAN link, bus message and remote start work.
- ADR-0004's "later" raw CAN link and C generator are now planned work, not side tracks.
- Remote start has two homes: knowledge, readings, simulation and tests here; relays, wiring and the start
  rules on the board in truck_computer. A fact found here (a message, an interlock) reaches the board through
  the data files.
- Most of what is beyond the port is unknown for every car until the board's listen-only captures exist. Until
  then those rows are empty or marked unverified, and the simulator models are stated to be made up.
- Nothing here makes an unbuilt operation runnable: KWP coding, adaptations, basic settings and output tests
  still need requests from the car or a cited source (status F17).
