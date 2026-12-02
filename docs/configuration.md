# Configuration

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `OBD2TOOL_PORT` | first entry in `/dev/serial/by-id/` | Serial device of the adapter (`--port` wins) |
| `OBD2TOOL_DATA_DIR` | `~/.local/share/obd2tool` | Where `log` writes (`logs/YYYY-MM-DDTHHMMSS.jsonl`) and `ecus --save` writes (`snapshots/YYYY-MM-DDTHHMMSS-ecus.json`); also `approvals.json` and `runs/` (ADR-0011) |

## CLI options

| Option | Default | Meaning |
|---|---|---|
| `--port DEV` | see `OBD2TOOL_PORT` | Serial device |
| `--baud N` | try 38400, 115200, 9600, 230400, 500000 | Baud rate; the first that answers `ATI` with "ELM" is used |
| `--replay FILE` | none | Use a transcript instead of an adapter |
| `--record FILE` | none | Record the session to FILE, VIN redacted |
| `modules --uds11 RANGE` | 7E0-7E7 when no option is given | 11-bit UDS request ids to try, hex, e.g. `700-7FF` |
| `modules --uds29 RANGE` | off | 29-bit target addresses (18 DA tt F1), e.g. `00-FF` |
| `modules --tp20 RANGE` | off | VW TP2.0 addresses, e.g. `01-7F` |
| `modules --save` | off | Save a `module-scan` snapshot (`snapshots/...-modules.json`); `compare` works on two of them |
| `module-dtc --tx ID [--rx ID]` / `--tp20 ADDR` | rx: tx + 8, or the 29-bit pair | One module's trouble codes |
| `module-functions --tp20 ADDR` | - | What one VW/Audi module says it supports (KWP 31 B8 00 00, ADR-0016) |
| `did --tx ID [--rx ID] DID...` | - | Read identifiers by name or hex |
| `compare OLD NEW` | - | Two snapshot files; needs no adapter |
| `did/module-dtc --extended` | off | Start an extended session (UDS 10 03) before reading (ADR-0010) |
| `clear-codes [--tx ID [--rx ID] \| --tp20 ADDR]` | OBD service 04 to the emissions ECUs | Clear codes; needs the session approval (ADR-0011, ADR-0012) |
| `clear-codes --idle` | off | Allow an idling engine |
| `clear-codes --parked` | off | No ECU reports speed (bench): the owner states it is parked |
| `clear-codes --hours N` | 2 (at most 12) | How long a new approval lasts |
| `write-did --tx ID [--rx ID] DID VALUE` | - | Write one UDS identifier (hex value, same length as the current one); needs the `coding` approval (ADR-0014). Also `--extended`, `--idle`, `--parked`, `--hours` |
| `io-control --tx ID [--rx ID] DID STATE` | - | Hold one output at STATE (hex), then return control; needs the `active-test` approval (ADR-0015) |
| `io-control --seconds N` | 3 (at most 30) | How long the output is held |
| `routine --tx ID [--rx ID] start\|stop\|results RID [--data HEX]` | - | One routine request; needs the `active-test` approval |
| `io-control/routine --no-session` | off | Don't start an extended session (10 03) first. Also `--idle`, `--parked`, `--hours` |
| `approve CAPABILITY [--hours N]` | terminal prompt | Approve `clear-codes`, `coding` or `active-test` on the connected vehicle |
| `approve CAPABILITY --owner-said TEXT` | - | Record an approval the owner gave in conversation, with the owner's words (ADR-0013) |
| `approvals [--revoke]` | - | List or revoke the approvals in force; needs no adapter |
| `plan FILE` | - | Check and show a plan file with its SHA-256 (ADR-0009); needs no adapter, sends nothing. Exit 0 valid, 1 not valid, 2 unreadable |
| `ecus --save` | off | Also save the identity snapshot (contains the VIN; stays outside the repo) |
| `live/log --pids a,b` | rpm, speed, coolant, load, module voltage (those supported) | Names or hex PIDs |
| `live/log --interval S` | 1.0 | Seconds between polls |
| `live/log --count N` | 0 (until Ctrl-C) | Number of polls |

## Makefile variables

| Variable | Default | Meaning |
|---|---|---|
| `DEVICE` | first entry in `/dev/serial/by-id/` | Adapter passed into the container as `/dev/obd` |
| `ARGS` | `info` | Arguments to `obd2tool` for `make run` |
| `DATA_DIR` | `~/.local/share/obd2tool` | Mounted at `/data` for logs and snapshots (`run`, `compare`) |
| `IMAGE` | `obd2tool-dev` | Image name |
