# ADR-0001: A Python library plus a CLI, MIT licensed, run in a container
Date: 2026-12-02   Status: Accepted (the owner, 2026-12-02)

## Context
The first goal is read-only OBD-II diagnostics on the workstation, through a USB ELM327-compatible adapter
(a Vgate vLinker FS). Later the same knowledge is reused by an app (platform not decided) and by an ESP32
controller in the owner's truck_computer project, which will read the same data over its own CAN interface.
The workstation rule is that toolchains are not installed on the host.

## Options considered
- **Python library plus CLI:** quick to iterate on with a car connected, pyserial is mature, and the standard
  library reads TOML. The ESP32 can't run it, but it can run C tables generated from the same data files
  (ADR-0004).
- **C or C++ shared with the firmware from day one:** one codebase, but slow to iterate on at the car, and the
  firmware's needs (no OS, its own CAN driver) differ from a laptop tool's.
- **Rust:** good fit for both later, but no existing code here uses it, and the owner's other projects are
  Python and C.

## Decision
- Python 3.11+ (the image uses 3.13), package `obd2tool` under `src/`, a CLI `obd2tool` (`python -m obd2tool`).
- One runtime dependency, pyserial (BSD-3-Clause), pinned. Tests with pytest, pinned.
- **MIT license**, so code and data can be reused in the firmware and elsewhere without conditions.
- Everything runs in a container built from `Dockerfile` via the `Makefile` (`make test`, `make run`); the
  adapter is passed in with `--device`. Nothing is installed on the host.
- The repo is public on GitHub (the owner, 2026-12-02).

## Consequences
- No GPL code can be copied or imported into the package (see ADR-0003, ADR-0005).
- Firmware reuse goes through data files, not through Python code.
