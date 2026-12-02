# Configuration

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `OBD2TOOL_PORT` | first entry in `/dev/serial/by-id/` | Serial device of the adapter (`--port` wins) |
| `OBD2TOOL_DATA_DIR` | `~/.local/share/obd2tool` | Where `log` writes (`logs/YYYY-MM-DDTHHMMSS.jsonl`) and `ecus --save` writes (`snapshots/YYYY-MM-DDTHHMMSS-ecus.json`); also `approvals.json` and `runs/` (ADR-0011), `provenance.json` (ADR-0018), and the local findings files `vehicles/<slug>.toml` that are laid over the vehicle profiles (ADR-0022) |

## CLI options

| Option | Default | Meaning |
|---|---|---|
| `--port DEV` | see `OBD2TOOL_PORT` | Serial device |
| `--baud N` | try 38400, 115200, 9600, 230400, 500000 | Baud rate; the first that answers `ATI` with "ELM" is used |
| `--replay FILE` | none | Use a transcript instead of an adapter |
| `--sim` | off | Practice: the built-in made-up car (`sim.practice_car()`) instead of an adapter, new on every run. The data directory becomes its `sim` subfolder (approvals, run logs, snapshots, logs, provenance register, local findings files), and the first line on stderr says it is the simulator. Not with `--replay` or `--port` (exit 2) |
| `--record FILE` | none | Record the session to FILE, VIN redacted |
| `baseline [--label NAME] [--uds11/--uds29/--tp20 RANGE]` | OBD ids only | `info`, `ecus --save`, `pids`, `dtc`, `modules --save` in one run; the snapshots go into the provenance register under NAME. Reads only |
| `dtc` | - | MIL, stored/pending/permanent codes, freeze frame 0, readiness monitors per ECU (PID 01, ADR-0017) |
| `modules --uds11 RANGE` | 7E0-7E7 when no option is given | 11-bit UDS request ids to try, hex, e.g. `700-7FF` |
| `modules --uds29 RANGE` | off | 29-bit target addresses (18 DA tt F1), e.g. `00-FF` |
| `modules --tp20 RANGE` | off | VW TP2.0 addresses, e.g. `01-7F` |
| `modules --save` | off | Save a `module-scan` snapshot (`snapshots/...-modules.json`); `compare` works on two of them |
| `module-dtc --tx ID [--rx ID]` / `--tp20 ADDR` | rx: tx + 8, or the 29-bit pair | One module's trouble codes |
| `blocks --tp20 ADDR GROUP [GROUP...] [--count N] [--interval S]` | count 1 (0: until Ctrl-C), interval 1 s; groups decimal 0-255 | VW/Audi measuring blocks of one module, each field decoded by its formula id (KWP 21 nn, ADR-0020); formulas unverified on a car |
| `blocks --vehicle NAME` | off | Print `= name` next to each field the profile names (`[[block_field]]`, ADR-0022), with `(UNVERIFIED)` when the row is not verified. The module is the profile's `kwp-tp20` module at ADDR; if it has none, one line says so. What is sent is unchanged; other lines are as without it |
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
| `provenance add SNAPSHOT... [--label NAME]` | - | Take snapshots into the register; needs no adapter. `--label` names the vehicle (needed when the snapshot has no single VIN) |
| `provenance show [--label NAME]` | all vehicles | Print the register; never a VIN |
| `provenance set-origin --label NAME MODULE_ID ORIGIN [--note TEXT]` | origin `unknown` | `original`, `replacement`, `donor` or `unknown`; adds a dated note |
| `provenance note --label NAME MODULE_ID TEXT` | - | Add a dated note to a module |
| `profile list` / `profile show NAME` | - | The vehicle profiles (ADR-0019) with the local findings laid over them (ADR-0022). `list` says which vehicles have local findings; `show` marks each row `repo` or `local`, with its source and verified/UNVERIFIED; needs no adapter |
| `profile check [FILE...]` | all shipped profiles and every local findings file | Validate them and any draft files. Exit 0 valid, 1 not valid, 2 unreadable |
| `profile add-module NAME ID MODULE_NAME --tp20 ADDR` / `--tx ID [--rx ID] [--protocol uds\|obd]` | protocol `kwp-tp20` with `--tp20`, `uds` with `--tx` | Record a module in the vehicle's local findings file. Also `--notes TEXT` |
| `profile name-field NAME --tp20 ADDR GROUP FIELD TEXT` | - | Record what one measuring block field is: GROUP decimal 1-255, FIELD its position from 1. The module at ADDR must be in the profile. Also `--unit-note TEXT`, `--notes TEXT` |
| `profile name-did NAME --tx ID DID TEXT [--meaning TEXT]` | meaning: the same as TEXT | Record what one UDS identifier is. The module with request id ID must be in the profile |
| `profile add-module/name-field/name-did --verified` | off (`verified = false`) | Read from the car or confirmed by the owner |
| `profile add-module/name-field/name-did --source TEXT` | with `--verified`: `the car, <today's date>`; otherwise required | Where the finding comes from. These three commands write only `$OBD2TOOL_DATA_DIR/vehicles/NAME.toml` (created if needed), never the packaged profiles; a row with the same key replaces the local one. Exit 2, nothing written, if the result would not be valid |
| `did/write-did/io-control/routine --vehicle NAME` | off | Print what the profile says the identifier, output or routine is; what is sent is unchanged. An unknown NAME, or a local findings file that is not valid, exits 2 before the adapter is opened |
| `plan FILE` | - | Check and show a plan file with its SHA-256 (ADR-0009); needs no adapter, sends nothing. Exit 0 valid, 1 not valid, 2 unreadable |
| `ecus --save` | off | Also save the identity snapshot (contains the VIN; stays outside the repo) |
| `live/log --pids a,b` | rpm, speed, coolant, load, module voltage (those supported) | Names or hex PIDs |
| `live/log --interval S` | 1.0 | Seconds between polls |
| `live/log --count N` | 0 (until Ctrl-C) | Number of polls |

## Makefile variables

| Variable | Default | Meaning |
|---|---|---|
| `DEVICE` | first entry in `/dev/serial/by-id/` | Adapter passed into the container as `/dev/obd` |
| `ARGS` | `info` | Arguments to `obd2tool` for `make run`; for `make profile`, what follows `profile` (`list`, `show NAME`, `name-field ...`; no adapter). For `make sim` (practice, no adapter): `baseline --label practice --uds11 700-7FF --tp20 01-7F` when not given |
| `DATA_DIR` | `~/.local/share/obd2tool` | Mounted at `/data` for logs and snapshots (`run`, `sim`, `compare`, `provenance`, `profile`); `make sim` writes only to its `sim` subfolder. Paths the tool prints start with `/data` |
| `IMAGE` | `obd2tool-dev` | Image name |
