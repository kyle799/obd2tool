# Configuration

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `OBD2TOOL_PORT` | first entry in `/dev/serial/by-id/` | Serial device of the adapter (`--port` wins) |
| `OBD2TOOL_DATA_DIR` | `~/.local/share/obd2tool` | Where `log` writes (`logs/YYYY-MM-DDTHHMMSS.jsonl`) and `ecus --save` writes (`snapshots/YYYY-MM-DDTHHMMSS-ecus.json`) |

## CLI options

| Option | Default | Meaning |
|---|---|---|
| `--port DEV` | see `OBD2TOOL_PORT` | Serial device |
| `--baud N` | try 38400, 115200, 9600, 230400, 500000 | Baud rate; the first that answers `ATI` with "ELM" is used |
| `--replay FILE` | none | Use a transcript instead of an adapter |
| `--record FILE` | none | Record the session to FILE, VIN redacted |
| `compare OLD NEW` | - | Two snapshot files; needs no adapter |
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
