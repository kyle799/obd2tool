# Operations

## At the car (read-only)

Parked, parking brake on; the owner present. Engine off first, then idling. Never while driving.

| Step | Command |
|---|---|
| 1. Plug the adapter into the workstation or laptop; find it | `dmesg | tail`, `make ports` |
| 2. Note the USB chip and device node from `dmesg` in docs/status.md | (first time only) |
| 3. Adapter into the car's OBD-II port, ignition on, engine off | |
| 4. Adapter, protocol, VIN | `make run ARGS="info"` |
| 5. Supported PIDs per ECU | `make run ARGS="pids"` |
| 5a. ECUs, calibration IDs, CVNs; save the baseline | `make run ARGS="ecus --save"` |
| 5b. Later visits: what changed since the baseline | `make compare ARGS="/data/snapshots/OLD.json /data/snapshots/NEW.json"` (no adapter needed) |
| 6. Codes and freeze frame | `make run ARGS="dtc"` |
| 7. Start the engine, idle; live values | `make run ARGS="live"` |
| 8. Log a few minutes | `make run ARGS="log --count 120"` |
| 9. Record a session for test fixtures | `make run ARGS="--record /data/q7-info.json info"` (lands in `~/.local/share/obd2tool/`) |

A recording is read by a person before it is copied into `tests/fixtures/`, with the car named in its
`description`.

## Troubleshooting

| Symptom | Likely cause | Do |
|---|---|---|
| `No adapter found in /dev/serial/by-id/` | Not plugged in, or no driver | `dmesg | tail`; pass `DEVICE=/dev/ttyUSB0` (or ttyACM0) |
| `No ELM327 answer on ... baud` | Wrong rate, or a different command set | Try `--baud`; check the adapter's docs |
| `Permission denied` on the device | Container user not in the device's group | The Makefile adds the device's group; check `ls -l` on the real device and SELinux (`ausearch -m avc`) |
| `UNABLE TO CONNECT` | Ignition off, or no OBD-II on this car | Ignition on; check the port has power (pin 16) |
| `isn't handled yet; only CAN` | Car uses K-line or J1850 | Status F1 |
| `NO DATA` for a PID | The ECU doesn't support it | Check `pids` |
| `ecus`: "VIN differs from the other ECUs" | A replacement or donor module, or a module never initialized | Record it as provenance evidence (ADR-0007 section 6); change nothing |
| `ecus` shows no name or calibration ID | The ECU doesn't support those 09 infotypes | Normal on older ECUs; `pids` lists what 09 supports |
| Values from several ECUs | Normal: each emissions ECU answers | The ECU id is printed with each value |
