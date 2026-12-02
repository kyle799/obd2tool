# obd2tool: read-only OBD-II diagnostics over an ELM327 adapter

- **Library** (`src/obd2tool`): talks to a car through an ELM327-compatible adapter, reassembles CAN (ISO-TP)
  answers per ECU and decodes the standard SAE J1979 services. It only reads ([ADR-0002](docs/adr/0002-read-only-by-default.md)).
- **CLI** (`obd2tool`): `info`, `ecus`, `pids`, `live`, `dtc`, `log`, `ports`, and offline `compare`.
- **Planned** ([ADR-0007](docs/adr/0007-diagnostic-and-programming-architecture.md), proposed): manufacturer
  protocols, backups, coding and calibration management, each write only through a plan the owner approves.
  See the [capability matrix](docs/capabilities.md) and the [roadmap](docs/roadmap.md).
- **Parameter definitions as data** (`src/obd2tool/data/*.toml`), simple enough to generate C tables from for
  ESP32 firmware later ([ADR-0004](docs/adr/0004-layers-and-data-definitions.md)).
- **Tests without a car**: a fake ELM327 replays recorded or synthetic sessions; VINs are redacted
  ([ADR-0006](docs/adr/0006-tests-replay-redacted-transcripts.md)).
- Runs in a container; nothing is installed on the host ([ADR-0001](docs/adr/0001-python-library-and-cli.md)).

```
 CLI (cli.py) ──> decoding (obd.py, pids.py + data/*.toml)
                        │ ObdLink.query(service, data)   <- read-only guard (safety.py)
                        v
                 link: Elm327Link (elm327.py, isotp.py)    [later: raw CAN link, ESP32]
                        │ AT commands / hex lines
                        v
                 transport: serial port | fake (replay) | recorder
                        │ USB
                        v
                 ELM327 adapter ──OBD-II port──> vehicle ECUs (CAN)
```

Status (2026-12-02): the library, CLI (now with `ecus`: ECU names, calibration IDs, CVNs) and 93 tests pass
against a synthetic CAN session. Nothing has run on a car yet: the adapter arrives 2026-12-03. Only CAN
protocols are handled. Manufacturer (Audi/VW, Ram) module diagnostics are not started. ADR-0007 (the
programming architecture) is Proposed; nothing writes. See [docs/status.md](docs/status.md).

## Where to go

| Want to | Go |
|---|---|
| Run the tests | `make test` |
| Read a car | [docs/operations.md](docs/operations.md), then `make run ARGS="info"` |
| See what's known about each vehicle | [docs/vehicles.md](docs/vehicles.md) |
| Add or fix a PID definition | `src/obd2tool/data/sae_j1979_service01.toml` (format in [ADR-0004](docs/adr/0004-layers-and-data-definitions.md)) |
| Know what may be sent to a car | [ADR-0002](docs/adr/0002-read-only-by-default.md), `src/obd2tool/safety.py` |
| Identify a car's ECUs | `make run ARGS="ecus --save"` |
| See what changed between two snapshots | `make compare ARGS="/data/snapshots/OLD.json /data/snapshots/NEW.json"` |
| Know what may never be built, and why | [docs/restricted-operations.md](docs/restricted-operations.md) |
| See what the tool can and will do | [docs/capabilities.md](docs/capabilities.md), [docs/roadmap.md](docs/roadmap.md) |
| See what's open | [docs/status.md](docs/status.md) |

## Documentation

| Doc | What's in it |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Layers, the ELM327 session, data flow, the data file format |
| [docs/configuration.md](docs/configuration.md) | Environment variables, CLI options, Makefile variables |
| [docs/operations.md](docs/operations.md) | Runbook at the car; troubleshooting table |
| [docs/security.md](docs/security.md) | What the tool may send, privacy (VINs, logs), known weaknesses |
| [docs/status.md](docs/status.md) | Where things stand, findings F1..., next steps |
| [docs/vehicles.md](docs/vehicles.md) | The vehicles, what's verified and what isn't |
| [docs/capabilities.md](docs/capabilities.md) | Capability matrix: technical state and gate per capability |
| [docs/roadmap.md](docs/roadmap.md) | Phases from reads to programming |
| [docs/restricted-operations.md](docs/restricted-operations.md) | Each restricted or prohibited operation, why, and its constraints |
| [docs/access-methods.md](docs/access-methods.md) | How modules are reached (OBD port, Ram gateway unlock or bypass cable, bench, simulator): authorization and limits |
| [docs/adr/](docs/adr/README.md) | Decisions |

## Layout

```
Dockerfile, Makefile        dev/run image and the only way to run things (no host installs)
pyproject.toml              package metadata; pyserial pinned
src/obd2tool/
  cli.py                    the commands
  obd.py                    SAE J1979 services: supported PIDs, values, DTCs, freeze frame, VIN, ECU identity
  pids.py                   loads data/*.toml, decodes values
  data/sae_j1979_service01.toml   standard PID scaling
  safety.py                 read-only allowlists (ADR-0002)
  link.py                   ObdLink: the interface decoding uses
  elm327.py                 ObdLink over an ELM327 (AT session, line parsing, protocols)
  isotp.py                  ISO-TP reassembly per sender
  snapshots.py              ECU identity snapshots; compare two, offline
  logfile.py                JSONL logs under ~/.local/share/obd2tool/logs
  transport/serial_port.py  USB serial, baud probing
  transport/fake.py         replays a transcript
  transport/recorder.py     records a transcript, VIN redacted
tests/                      pytest; fixtures/ holds transcripts and make_synthetic.py
docs/                       see Documentation
```

## Thanks

Thank you to the projects this tool uses or learns from:

- [pyserial](https://github.com/pyserial/pyserial): the serial port this tool talks through.
- [pytest](https://github.com/pytest-dev/pytest): the tests.
- [python-OBD](https://github.com/brendan-w/python-OBD): the reference for how an ELM327 library behaves.
- [VAG Blocks](https://github.com/jazdw/vag-blocks): the reference for reading VW/Audi measuring blocks over
  an ELM327 (VW TP2.0, KWP2000).
- [OVMS3](https://github.com/openvehicles/Open-Vehicle-Monitoring-System-3): the reference for embedded vehicle
  drivers and VW TP2.0.
- [isotp-c](https://github.com/SimonCahill/isotp-c) (and the original
  [lishen2/isotp-c](https://github.com/lishen2/isotp-c)) and [iso14229](https://github.com/driftregion/iso14229):
  ISO-TP and UDS in C, for the ESP32 work ahead.
- The [Ross-Tech wiki](https://wiki.ross-tech.com/): the reference for VW/Audi modules and fault codes.
- Elm Electronics, for the ELM327 datasheet, and the editors of Wikipedia's
  [OBD-II PIDs](https://en.wikipedia.org/wiki/OBD-II_PIDs) table.

License: MIT ([LICENSE](LICENSE)).
