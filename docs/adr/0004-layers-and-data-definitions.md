# ADR-0004: Transport, link and decoding layers; parameter definitions as TOML data
Date: 2026-12-02   Status: Accepted (the owner, 2026-12-02); amended by ADR-0017 (bit fields), ADR-0023 (flags on entries) and ADR-0026 (raw CAN link and C tables are planned work)

## Context
Today the car is reached through an ELM327 over USB. Later the truck_computer ESP32 board reads the same data
over its own CAN transceiver, and an app may use the library over Bluetooth or Wi-Fi. The meaning of the
data (which PID, how many bytes, what scaling) is the same in every case and must also be usable from C.

## Decision
- **Three layers:**
  1. *Transport* (`transport/`): lines to and from an ELM327-style adapter: serial port, a fake that replays
     transcripts, a recorder.
  2. *Link* (`link.py`, `elm327.py`): `ObdLink.query(service, data)` returns each responding ECU's
     reassembled message. ELM327 knowledge stays here. A raw CAN link (ESP32, SocketCAN) is a second
     implementation using `isotp.py`.
  3. *Decoding* (`obd.py`, `pids.py`): SAE J1979 services on any `ObdLink`.
- **Parameter definitions are data**, in `src/obd2tool/data/*.toml`: per PID a name, description, byte count,
  start byte, linear `scale` and `offset`, unit, decimals, `kind` (`linear` or `raw`). Every value is
  `raw * scale + offset`, so a generator can emit a C table of plain structs for the firmware.
- Standard PIDs come from SAE J1979 scaling. Vehicle-specific definitions come later, one file per vehicle,
  only with facts read from that vehicle or a cited source, each marked verified or not.

## Consequences
- Parameters that are not linear (bit fields, enumerations) are shown raw until the format grows; the format
  change is a new ADR so the C generator keeps up.
- The C generator itself is future work (docs/status.md).
