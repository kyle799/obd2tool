# Configuration

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `OBD2TOOL_PORT` | first entry in `/dev/serial/by-id/` | Serial device of the adapter (`--port` wins) |
| `OBD2TOOL_API` | `http://127.0.0.1:8765` | The app: where `obd2tool serve` is (ADR-0051) |
| `OBD2TOOL_BS_URL` | unset | The app: Battle Station's address for its button. Unset, there is no button. In the kiosk: `/etc/obd2tool/kiosk.env` |
| `OBD2TOOL_TAILNET_IP`, `OBD2TOOL_TAILNET_NAME` | from `make relay-up`; unset | `apps/relay/compose.yml`: the address the relay and the scan API listen on; a MagicDNS name the app may use as Host |
| `OBD2TOOL_DATA_DIR` | `~/.local/share/obd2tool` | Where `log` writes (`logs/YYYY-MM-DDTHHMMSS.jsonl`) and `ecus --save` writes (`snapshots/YYYY-MM-DDTHHMMSS-ecus.json`), `modules --save` and `sweep` (`snapshots/...-sweep-TARGET.json`, ADR-0021), `backup` (`backups/YYYY-MM-DDTHHMMSS-backup-TARGET.json`, ADR-0034), `visit` (`visits/YYYY-MM-DDTHHMMSS-NAME/`, ADR-0039), `fw read` (`firmware/backups/YYYY-MM-DDTHHMMSS-TX.json` with `...-TX-ADDR-SIZE.bin`, ADR-0043); also `approvals.json` and `runs/` (ADR-0011; `flash` adds `runs/...-programming-report.json`), and `provenance.json` (ADR-0018); the local findings `vehicles/<slug>.toml` (ADR-0022). Plans are kept in `plans/` by convention (ADR-0009) |

## CLI options

| Option | Default | Meaning |
|---|---|---|
| `--port DEV` | see `OBD2TOOL_PORT` | Serial device |
| `--baud N` | try 38400, 115200, 9600, 230400, 500000 | Baud rate; the first that answers `ATI` with "ELM" is used |
| `--replay FILE` | none | Use a transcript instead of an adapter |
| `--sim` | off | Practice: the built-in made-up car (`sim.practice_car()`) instead of an adapter, new on every run. The data directory becomes its `sim` subfolder (approvals, run logs, snapshots, logs, provenance register, local findings files), and the first line on stderr says it is the simulator. Not with `--replay` or `--port` (exit 2) |
| `--record FILE` | none | Record the session to FILE, VIN redacted; with the time of each exchange and the TP2.0 report (ADR-0038) |
| `--can INTERFACE` | none | The raw CAN link (ADR-0028): a SocketCAN interface (`can0`) instead of an ELM327 adapter. With `--sim`: the practice car on a simulated bus (any name, e.g. `sim`). Not with `--replay`, `--port` or `--record` (exit 2). The bit rate is set on the interface, outside the tool |
| `serve [--host ADDR] [--port N]` | 127.0.0.1, 8765 | The app's local API (ADR-0051): runs `info`, `dtc`, `ecus --save`, `obd-tests`, `live --count N` (1-3600) and `visit --vehicle NAME` as their own processes, one at a time. With `--sim`, every run uses the practice car. Local Host headers only; a POST must be `application/json` |
| `relay --phone-host ADDR [--phone-port N] [--tool-port N]` | -, 8766, 8767 | The phone relay (ADR-0052): phones connect on ADDR:8766 (the tailnet address) and send `{"hello": "obd2tool-phone", "adapter": NAME}`; the tool reaches the phone's adapter at `socket://127.0.0.1:8767`. One phone and one tool connection at a time. State in `$OBD2TOOL_DATA_DIR/relay.json` |
| `--port socket://HOST:PORT` | - | The adapter as a TCP stream (the relay, ADR-0052): opened with pyserial's `serial_for_url`, no baud search, 5 s for the first `ATI` |
| `serve --host ADDR` (repeated), `--allow-host NAME` | 127.0.0.1 | More addresses to listen on (the tailnet address) and Host names to accept. Peers must be this machine or the tailnet (100.64.0.0/10, fd7a:115c:a1e0::/48). With `OBD2TOOL_PORT=socket://...` health shows `phone: NAME` only while a phone is connected, and a run without one is refused (409). A run with `"practice": true` uses the practice car (`--sim`) and needs no adapter (the app's **Practice car** switch) |
| `--can-29bit` | off | With `--can`: OBD-II broadcasts on 29-bit ids (18DB33F1) instead of 7DF |
| `baseline [--label NAME] [--uds11/--uds29/--tp20 RANGE]` | OBD ids only | `info`, `ecus --save`, `pids`, `dtc`, `modules --save` in one run; the snapshots go into the provenance register under NAME. Reads only |
| `dtc` | - | MIL, stored/pending/permanent codes, freeze frame 0, readiness monitors per ECU (PID 01, ADR-0017). Freeze frame: service 02 `02 PID 00`, answers `42 PID 00 data`; PID 02 is the code that stored it, the other PIDs are decoded with the service 01 table |
| `visit --vehicle NAME` | every step | The whole read-only baseline of one vehicle from its profile (ADR-0039), in this order: `ecus`, `modules` (OBD ids 7E0-7E7 and the profile's UDS and TP2.0 modules), `dtc`, `freeze-frame` (once that command exists), `module-dtc` per module, `obd-tests`, `identifiers` (the profile's `[[identifier]]` rows), `blocks` (the groups `[[block_field]]` and `[[regen]]` rows name), `service`, `sweep` per module whose row has `sweep`, `backup` per module (F180-F19F, the row's `backup_dids`, the profile's identifiers). A module that does not answer `modules` is skipped in the per-module steps. Saved to `visits/YYYY-MM-DDTHHMMSS-NAME/`: each command's own file (`ecus.json`, `modules.json`, `obd-tests.json`, `sweep-TARGET.json`, `backup-TARGET.json`), `dtc.json`, `module-dtc.json`, `identifiers.json`, `blocks.json`, `service.json`, and `summary.json` (each step `ok`/`failed`/`skipped` with the reason, modules answering, codes, what changed since the previous visit of the same profile; no VIN). A failed step is recorded and the visit goes on (exit 2 at the end); Ctrl-C stops and keeps what was saved (exit 0). Reads only |
| `visit --list` | off | Print the plan from the profile; opens no adapter, writes nothing |
| `visit --only STEP,...` / `--skip STEP,...` | every step | Run only these steps / all but these. Steps: `ecus`, `modules`, `dtc`, `freeze-frame`, `module-dtc`, `obd-tests`, `identifiers`, `blocks`, `service`, `sweep`, `backup`. An unknown name exits 2. Without `modules`, the per-module steps try every profile module |
| `visit --sweep` | off (only modules with `sweep`) | Sweep every module: the row's `sweep` range, or the `sweep` defaults (groups 1-255, identifiers F180-F19F) |
| `visit --extended`, `--delay MS` | off; 20 | UDS: an extended session (10 03) before identifiers, counters, sweeps and backups; the pause between requests of sweeps and backups |
| `obd-tests [--mid HEX,...] [--save]` | every MID the ECU lists | Service 06 on-board monitor test results (ADR-0035): per ECU, per monitor (MID) and test (TID), the value, min and max limits scaled by the data file `sae_j1979_service06.toml`, and PASS (min <= value <= max), FAIL, or `?` when the unit and scaling id is not in the file. A scaling with one source only is shown as raw hex, marked. `--mid 01,21`: only these monitors. `--save`: also write `snapshots/YYYY-MM-DDTHHMMSS-obd-tests.json` (kind `obd-tests`, no VIN; not taken by `compare` or the provenance register). Reads only |
| `modules --uds11 RANGE` | 7E0-7E7 when no option is given | 11-bit UDS request ids to try, hex, e.g. `700-7FF` |
| `modules --rx-offset HEX` | off | With `--uds11`: listen on request id + HEX instead of any 7XX id, e.g. `--rx-offset=-280` for Stellantis body modules |
| `modules --uds29 RANGE` | off | 29-bit target addresses (18 DA tt F1), e.g. `00-FF` |
| `modules --tp20 RANGE` | off | VW TP2.0 addresses, e.g. `01-7F` |
| `modules --save` | off | Save a `module-scan` snapshot (`snapshots/...-modules.json`); `compare` works on two of them |
| `module-dtc --tx ID [--rx ID]` / `--tp20 ADDR` | rx: tx + 8, or the 29-bit pair | One module's trouble codes |
| `blocks --tp20 ADDR GROUP [GROUP...] [--count N] [--interval S]` | count 1 (0: until Ctrl-C), interval 1 s; groups decimal 0-255 | VW/Audi measuring blocks of one module, each field decoded by its formula id (KWP 21 nn, ADR-0020); formulas unverified on a car |
| `sweep --tp20 ADDR [--groups LO-HI]` | groups `1-255` (decimal, within 0-255) | VW/Audi: identification (1A 9B), trouble codes (18) and every measuring block group of the range (21 nn) of one module, raw and decoded, saved to `snapshots/YYYY-MM-DDTHHMMSS-sweep-tp20-ADDR.json` (kind `module-sweep`). Reads only (ADR-0021). The `10 89` session is started once per channel if the module refuses |
| `sweep --tx ID [--rx ID] [--dids LO-HI]` | dids `F180-F19F` (hex; the ISO 14229-1 identification range); rx: tx + 8, or the 29-bit pair | UDS: every data identifier of the range (22) of one module, as hex and text, saved to `snapshots/...-sweep-TX-RX.json`; refusals counted per negative response code. Reads only |
| `sweep --extended` | off | With `--tx`: start an extended session (10 03) first (ADR-0010); TesterPresent (3E 00) is sent when the module has heard nothing for 2 s |
| `sweep --delay MS` | 20 (0 to 10000) | Pause between two requests, in milliseconds: 255 groups add about 5 s of pauses. Raise it if a module answers with errors or `busyRepeatRequest` |
| `backup --tx ID [--rx ID]` | rx: tx + 8, or the 29-bit pair | Save one UDS module's configuration (ADR-0034): identifiers F180-F19F always, raw hex per identifier, refusals with their code, to `backups/YYYY-MM-DDTHHMMSS-backup-TX-RX.json` (kind `module-backup`). Reads only. May hold the VIN: it stays outside the repo, the screen never shows it |
| `backup --dids LO-HI` | none (only F180-F19F) | With `--tx` (or a `--tp20` module that speaks UDS inside TP2.0): also read this range, hex; may be given more than once |
| `backup --vehicle NAME` | off | Also read every `[[identifier]]` the profile lists for the module, with its name |
| `backup --extended` | off | With `--tx`: start an extended session (10 03) first and keep it alive with TesterPresent |
| `backup --delay MS` | 20 (0 to 10000) | Pause between two reads, as for `sweep` |
| `backup --tp20 ADDR` | - | VW/Audi: KWP2000 `1A 9B` (holds the short coding), `1A 9A`, `31 B8 00 00`, raw, to `backups/...-backup-tp20-ADDR.json`. A module that refuses KWP with serviceNotSupported is read as UDS inside TP2.0 (ADR-0025) |
| `backup compare OLD NEW` | - | Two backups of the same module: identifiers or KWP answers that changed, appeared or disappeared, over what both tried; needs no adapter. `compare OLD NEW` takes two backups too |
| `restore FILE` | engine off; approval 2 h | UDS backups: read the module, show what differs, write each differing identifier back under the `coding` approval (old value logged, read back, undo printed). F180-F19F and values of another length are skipped and listed with a `send` command for the `raw` approval. Exit 2 if any write was refused. KWP and UDS-inside-TP2.0 backups: refused, not built |
| `restore --dry-run` | off | Show the plan only: nothing is sent, no approval is asked |
| `restore --force` | off | Restore although the module's part, hardware or software numbers (F187, F188, F189, F191) differ from the backup's, or the backup has none |
| `restore --extended`, `--delay MS`, `--idle`, `--parked`, `--hours H` | off; 20 ms; engine off; 2 h | As for `backup` and `write-did` |
| `blocks --vehicle NAME` | off | Print `= name` next to each field the profile names (`[[block_field]]`, ADR-0022), with `(UNVERIFIED)` when the row is not verified. The module is the profile's `kwp-tp20` module at ADDR; if it has none, one line says so. What is sent is unchanged; other lines are as without it |
| `module-functions --tp20 ADDR` | - | What one VW/Audi module says it supports (KWP 31 B8 00 00, ADR-0016) |
| `did --tx ID [--rx ID] DID...` | - | Read identifiers by name or hex |
| `did --tp20 ADDR DID...` | - | Same, from a VW/Audi module that speaks UDS inside TP2.0 (ADR-0025) |
| `compare OLD NEW` | - | Two snapshot files of one kind (`ecus --save`, `modules --save`, or two `sweep` files of the same module); needs no adapter. For sweeps: groups or identifiers that appeared, disappeared or changed, over the range both tried; a VIN is never printed |
| `module-dtc --all` | off | Also list codes whose status has only "not completed" bits. By default only codes with a failure bit are listed (failed now or this cycle, pending, confirmed, failed since the last clear, warning lamp), confirmed first, with a count of the rest |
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
| `approve CAPABILITY [--hours N]` | terminal prompt | Approve `clear-codes`, `coding`, `active-test` or `raw` on the connected vehicle |
| `approve CAPABILITY --owner-said TEXT` | - | Record an approval the owner gave in conversation, with the owner's words (ADR-0013) |
| `approvals [--revoke]` | - | List or revoke the approvals in force; needs no adapter |
| `provenance add SNAPSHOT... [--label NAME]` | - | Take `ecus --save` and `modules --save` snapshots into the register (a `sweep` file is refused, exit 2); needs no adapter. `--label` names the vehicle (needed when the snapshot has no single VIN) |
| `provenance show [--label NAME]` | all vehicles | Print the register; never a VIN |
| `provenance set-origin --label NAME MODULE_ID ORIGIN [--note TEXT]` | origin `unknown` | `original`, `replacement`, `donor` or `unknown`; adds a dated note |
| `provenance note --label NAME MODULE_ID TEXT` | - | Add a dated note to a module |
| `profile list` / `profile show NAME` | - | The vehicle profiles (ADR-0019) with the local findings laid over them (ADR-0022). `list` says which vehicles have local findings; `show` marks each row `repo` or `local`, with its source and verified/UNVERIFIED; needs no adapter |
| `profile check [FILE...]` | all shipped profiles and every local findings file | Validate them and any draft files. Exit 0 valid, 1 not valid, 2 unreadable |
| `profile add-module NAME ID MODULE_NAME --tp20 ADDR` / `--tx ID [--rx ID] [--protocol uds\|obd]` | protocol `kwp-tp20` with `--tp20`, `uds` with `--tx` | Record a module in the vehicle's local findings file. Also `--notes TEXT` |
| `profile name-field NAME --tp20 ADDR GROUP FIELD TEXT` | - | Record what one measuring block field is: GROUP decimal 1-255, FIELD its position from 1. The module at ADDR must be in the profile. Also `--unit-note TEXT`, `--notes TEXT` |
| `profile name-did NAME --tx ID DID TEXT [--meaning TEXT]` | meaning: the same as TEXT | Record what one UDS identifier is. The module with request id ID must be in the profile |
| `profile add-service NAME --tx ID DID COUNTER [--unit TEXT] [--scale F] [--offset F] [--reset-write HEX \| --reset-routine RID] [--notes TEXT]` | scale 1, offset 0, no reset | Record a service counter in the local findings file (ADR-0030). Takes `--verified` and `--source` like the others |
| `profile add-regen NAME ROW --module ID --mode parked\|driving --procedure TEXT [--protocol uds\|kwp] [--start HEX] [--stop HEX] [--duration TEXT] [--coolant-min-c C] [--fuel-min-pct PCT] [--engine-running] [--conditions TEXT] [--pids HEX,...] [--blocks N,...] [--drive-speed-min-kmh KMH] [--drive-rpm-min RPM] [--drive-rpm-max RPM] [--notes TEXT]` | the `[[regen]]` defaults below | Record a DPF regeneration row in the local findings file (ADR-0036); each option is the row key of the same name. ID is a `[[module]]` id of the profile. Refuses (exit 2, nothing written) a ROW name the profile already has, packaged or local, and any row the `[[regen]]` rules refuse. Takes `--verified` and `--source` like the others |
| `service --vehicle NAME [--extended]` | - | Read every `[[service_interval]]` of the profile: value, raw bytes, verified or not, how it resets |
| `service-reset --vehicle NAME COUNTER [--extended] [--idle] [--parked] [--hours H]` | engine off; approval 2 h | Reset one counter as its row says: write `reset_write` (approval `coding`) or start `reset_routine` (approval `active-test`). Refused when the row has neither |
| `send --tx ID [--rx ID] \| --tp20 ADDR [--uds] \| --obd  HEX... [--timeout-ms N] [--idle] [--parked] [--hours H]` | rx: tx + 8; engine off; approval 2 h | Send the requests typed, in order (ADR-0031). Each is printed with its name and read/CHANGE/PROGRAMMING first. All reads: sent at once. Any change: parked check, the `raw` approval, a run log (`runs/*-raw.jsonl`); a UDS 2E reads the old value first and prints an undo. `--obd`: the first byte is the service |
| `send --at CMD...` | - | ELM327 adapter commands, `AT` optional (ADR-0032). Session settings and queries go at once; anything else needs the `raw` approval and is logged. ELM327 link only |
| `service-reset ... --value HEX` | the row's reset value | Write this value instead (ADR-0031) |
| `regen --vehicle NAME [ROW]` | the profile's only `[[regen]]` row; with several, they are listed | DPF regeneration (ADR-0036): the row's procedure and source, the readings (speed, rpm, coolant, fuel level, the row's `pids` and `blocks`) and its conditions (`ok`, `FAIL`, `?` for not reported). No `start` in the row: says how to find it, sends nothing. A `start`: each request shown, the approval of the capability that covers the start and stop requests (`active-test` for UDS 31 routines, else `raw`), a run log (`runs/*-CAPABILITY.jsonl`), the start, readings live (each round logged) until Ctrl-C or `--count`, then the `stop` requests. Parked rows: the parked check with the engine allowed to idle; driving rows may start while the vehicle moves. The profile `sim-practice` only with `--sim` |
| `regen --watch` | off | No start request: keep refreshing the readings until Ctrl-C |
| `regen --count N`, `--interval S` | 0 (until Ctrl-C); 2 s | Rounds of readings and the pause between them |
| `regen --dry-run` | off | Show the requests, the approval it would ask, the vehicle check and the conditions; send nothing, ask nothing |
| `regen --force` | off | Start although a condition fails or is not reported. It does not override the moving check of a parked row |
| `regen --parked`, `--hours H` | off; 2 h | As for `write-did` (no `--idle`: idling is allowed) |
| `profile add-module/name-field/name-did/add-service/add-regen --verified` | off (`verified = false`) | Read from the car or confirmed by the owner |
| `profile add-module/name-field/name-did/add-service/add-regen --source TEXT` | with `--verified`: `the car, <today's date>`; otherwise required | Where the finding comes from. These commands write only `$OBD2TOOL_DATA_DIR/vehicles/NAME.toml` (created if needed), never the packaged profiles; a row with the same key replaces the local one. Exit 2, nothing written, if the result would not be valid |
| `procedure --vehicle NAME [ROW]` | the profile's only `[[procedure]]` row; with several, they are listed | A stationary maintenance procedure (ADR-0040): the row's procedure, source, conditions and steps, each with its requests and `[Enter first]` where the row pauses. No request in any step: says how to find them, sends nothing. Requests: the approval of the capability that covers them (`active-test` for UDS 31 and 2F, else `raw`; none when all are reads), the parked check, a run log (`runs/*-CAPABILITY.jsonl`), then the steps in order: Enter before a pausing step, the parked check again before a step that sends, each request (a refused one stops the procedure), the step's wait. The profile `sim-practice` only with `--sim` |
| `procedure --dry-run` | off | Show the steps, the approval it would ask and the vehicle check; send nothing, ask nothing |
| `procedure --idle`, `--parked`, `--hours H` | engine off; off; 2 h | As for `write-did` |
| `profile add-module/name-field/name-did --verified` | off (`verified = false`) | Read from the car or confirmed by the owner |
| `profile add-module/name-field/name-did --source TEXT` | with `--verified`: `the car, <today's date>`; otherwise required | Where the finding comes from. These three commands write only `$OBD2TOOL_DATA_DIR/vehicles/NAME.toml` (created if needed), never the packaged profiles; a row with the same key replaces the local one. Exit 2, nothing written, if the result would not be valid |
| `did/write-did/io-control/routine --vehicle NAME` | off | Print what the profile says the identifier, output or routine is; what is sent is unchanged. An unknown NAME, or a local findings file that is not valid, exits 2 before the adapter is opened |
| `plan FILE` | - | Check and show a plan file with its SHA-256 (ADR-0009; format 2, ADR-0043); needs no adapter, sends nothing. Exit 0 valid, 1 not valid, 2 unreadable |
| `plan FILE --new --name NAME --tx ID --identity DID=TEXT... --image FILE@ADDR... --algorithm NAME` | - | Offline (ADR-0043): write a programming plan (format 2) to FILE; each image is hashed, the `backup` section covers the blocks. Images must be in FILE's folder or below. Refuses an existing FILE without `--force`; exit 1 (nothing written) if the result is not valid |
| `plan --new` options | `--vehicle unknown`, `--access obd-port`, `--rx` the usual answer id, `--level 1`, `--alfid 44`, `--data-format 00`, no `--pre-check`, `--erase-routine FF00`, `--check-routine FF01`, `--check-expect 00`, `--verify none`, `--backup-method upload`, `--backup-session programming`, `--engine off`, `--min-voltage 12.0`, `--recovery` two default lines; `--identity-after DID=TEXT` none | The plan's fields of the same names (see "Plan format 2" below) |
| `flash --plan FILE [--confirm SHA256] [--force] [--parked] [--hours H]` | confirm by typing the plan's name | Program a module from a format 2 plan (ADR-0043): images checked, request sizes against the link, parked check (engine off unless the plan says idle), supply voltage (ELM327 only), identity, stored backup, the `programming` approval, the confirmation, then the sequence; prints progress per 10 %, the identity after; run log `runs/*-programming.jsonl`, report `runs/*-programming-report.json`. Exit 2 when refused or stopped (where it stopped is printed and in the report) |
| `flash --confirm SHA256` | none | The plan's full SHA-256 (as `plan FILE` and `--dry-run` print it) instead of typing the name; needed without a terminal |
| `flash --force` | off | Flash a module whose identity fields differ from the plan's, or that has no stored backup (the confirmation is bound to the identity it reports) |
| `flash --dry-run` | off | The plan as it would be confirmed, the images checked, the longest fixed request; opens no adapter |
| `fw read --plan FILE` or `fw read --tx ID [--rx ID] --address HEX --size HEX` | - | Back up module memory (ADR-0043, RO-7): under the `programming` approval, parked, read twice, stored under `firmware/backups/` only if both reads match; back to the default session after. With `--plan`: the plan's `backup` section, target, identity fields and security; `--address`/`--size` replace its ranges |
| `fw read` options | `--method upload`, `--session programming`, no `--algorithm` (no security access), `--level 1`, `--alfid 44`, `--data-format 00`, `--chunk 128`, `--identity F187,F189` | upload: 35/36/37; read-memory: 23 in pieces of `--chunk` bytes. `--algorithm NAME` (keys.py) turns security access on. `--identity`: identifiers stored with the backup and matched by `flash` |
| `ecus --save` | off | Also save the identity snapshot (contains the VIN; stays outside the repo) |
| `live/log --pids a,b` | rpm, speed, coolant, load, module voltage (those supported) | Names or hex PIDs. A hex PID with several values (`78`) gives all of them; a name gives one (`egt_b1s1`) |
| `live/log --pids diesel` | - | Preset (ADR-0023): the diesel and aftertreatment PIDs the car lists as supported, out of 5C, 5E, 61-63, 69, 6B, 6D, 70, 71, 73-79, 7A-7C, 83, 85, 88, 8B, 9B, A1, A4. Can be mixed with others (`diesel,engine_rpm`). A value the ECU flags as absent reads `not supported`; a NOx sensor with no result reads `no data`. Exit 2 when the car lists none of them. Several of these answers are multi-frame, so a poll of the whole preset takes longer than the default five |
| `live/log --interval S` | 1.0 | Seconds between polls |
| `live/log --count N` | 0 (until Ctrl-C) | Number of polls |
| `log --format jsonl\|truck` | `jsonl` | `truck`: raw answers as `O,unix,uptime_ms,ecu,pid,data` lines of the truck_computer log, in `logs/<time>-obd.csv` (ADR-0027) |
| `telemetry decode FILE` | - | Offline: decode the `O` lines of a truck_computer log with the data file; other line types are skipped |
| `gen-c [--out FILE]` | standard output | Offline: the C header with the PID tables, bit fields and decoder for firmware (ADR-0027) |
| `bus record [--seconds S] [--out FILE]` | 10 s; `captures/<time>-<interface>.log` in the data directory | Needs `--can`. Writes the bus traffic as a candump log; opens the bus listen-only and never sends (ADR-0029) |
| `bus record --elm [--seconds S] [--out FILE]` | 10 s; `captures/<time>-elm.log` | Through the ELM327 adapter instead of a CAN interface (ADR-0048): `ATCAF0`, `ATCRA`, `ATCSM1` (silent; refused adapter: nothing monitored), `ATMA`; restarted after `BUFFER FULL`, and the overflows counted. Not with `--can`. With `--sim`: the practice car's made-up traffic |
| `bus record --sim-model practice\|swap` | `practice` | With `--sim --can sim`: the made-up body controller (`sim-practice`), or the made-up engine swap (`sim-swap`, ADR-0046): a made-up engine ECU and the modules it reads from |
| `bus record --sim-missing MOD1,MOD2` | none | With `--sim-model swap`: modules left off the made-up bus (`sim_abs`, `sim_gearbox`, `sim_cluster`, `sim_body`); the made-up engine's faults are printed on standard error |
| `bus record --cycles N` | 10 | With `--sim-model swap`: cycles simulated; the made-up engine sets a fault after 3 cycles without an input |
| `bus deps NAME\|FILE [--module MOD] [--missing MOD1,MOD2]` | no module: the list of modules | Offline (ADR-0046): from the `sender` and `receivers` of a definitions file. Without `--module`: each module with the messages it sends (and how many inferred) and reads. With `--module`: what it sends, what it receives (a signal names it as a receiver), grouped by sender with cycle times, and what it might receive (messages naming no receiver). With `--missing`: only what those modules send, i.e. what the module loses. Exit 1 when the file names no senders or receivers, 2 for an unknown module |
| `bus summary FILE` | - | Offline: per id the count, period, length and which bits ever changed |
| `bus diff BEFORE AFTER` | - | Offline: ids, byte values and changing bits only the second capture has |
| `bus decode FILE --defs NAME\|FILE [--all]` | the last value of each signal | Offline: signal values from a definitions file (a packaged name, or a path to a `.toml`) |
| `bus start-check FILE --defs NAME\|FILE` | - | Offline: the start conditions against the last values in the capture. Exit 0 only if every one holds; 1 otherwise, also when a signal is missing or no condition is defined |
| `fw info FILE` | - | Offline (ADR-0042): size, SHA-256, MD5, format (raw, Intel HEX, S-record, ODX, FRF and SGO by file name, ZIP, gzip), address ranges, entropy per block, identifiers, CRC-32 over the image. FRF, SGO, ZIP and gzip are named and not opened. ODX: the `FLASHDATA` blocks, plain or not |
| `fw info --base HEX` | `0` | Load address of a raw file |
| `fw info --block N` | 4096 | Entropy block size in bytes; 7.5 bits per byte and up shows as `high (compressed or encrypted?)`, a block of one value as `fill 0xNN` |
| `fw info/compare --min-len N` | 6 | Shortest printable string |
| `fw info --strings` | off | Every printable string, not only the identifiers |
| `fw info --range START-END` | none | Also a CRC-32 over this address range (hex, inclusive); repeatable; exit 2 if nothing is there |
| `fw info --crc-init HEX` | `FFFFFFFF` | CRC-32 start value (polynomial and final XOR stay IEEE 802.3) |
| `fw info --cvn HEX`, `--calid TEXT` | none | A CVN to match against the CRC-32s (as is, byte-reversed, without the final XOR); a calibration ID to find in the file. Repeatable. A match is unverified (the maker's CVN method is not public) |
| `fw info --snapshot FILE` | none | An `ecus --save` snapshot: its calibration IDs and CVNs are used as `--calid` and `--cvn`; nothing else is read from it |
| `fw compare A B` | - | Offline: both files as images (HEX and S-record by address, raw from 0), length, differing regions, a hex view, strings only in A (`-`) and only in B (`+`) |
| `fw compare --regions N`, `--rows N`, `--gap N` | 10; 4; 16 | Regions shown in hex; hex rows per region; differences closer than N bytes are one region |
| `fw convert SRC DST` | - | Offline: Intel HEX, S-record and raw binary in any direction; prints the address ranges. Refuses an existing DST |
| `fw convert --to bin\|ihex\|srec` | from DST's extension (`.bin`; `.hex`, `.ihex`, `.ihx`; `.s19`, `.s28`, `.s37`, `.srec`, `.mot`) | Output format. S-record output uses S1, S2 or S3 from the highest address |
| `fw convert --base HEX`, `--range START-END`, `--fill HEX`, `--force` | `0`; all; `FF`; off | A raw input's load address; keep only these ranges (repeatable); the byte for gaps in a binary output; overwrite DST |
| `fw convert --odx-block ID` | none | With an ODX input: the `FLASHDATA` block (ID or short name) to take out; only inline blocks with no `ENCRYPT-COMPRESS-METHOD` in BINARY, INTEL-HEX or MOTOROLA-S |
| `eec4 decode TEST CODES...` | - | Offline (ADR-0041): Ford EEC-IV self-test codes as read; `TEST` is `KOEO`, `KOER` or `memory`. KOEO: codes before the separator (`10`, or `1` for the single pulse) are on-demand, after it continuous memory. KOER: a leading single digit is the engine identification (3 expected), a following `1` or `10` the goose pulse. Each code with its meaning and sources; `unknown` when not in the table, flagged when listed for another test |
| `eec4 decode TEST --pulses FILE` | - | A CSV of `timestamp,level` (seconds; level in any unit; header and `#` lines skipped) from a logger on the STO pin |
| `eec4 decode TEST --durations ON,OFF,...` | - | Pulse and gap lengths in seconds, in turn, starting with a pulse |
| `eec4 decode --active low\|high` | `low` | Which level of `--pulses` is a pulse (STO is pulled to ground during a pulse: an inference from the published hookups) |
| `eec4 decode --threshold V` | halfway between the lowest and highest level | Level between off and on |
| `eec4 decode --min-pulse S` | 0.15 | Pulses shorter than this are dropped (bounce, the fast codes) |
| `eec4 decode --glitch S` | 0.08 | Spikes shorter than this are dropped, and dropouts shorter than this inside a pulse joined |
| `eec4 decode --digit-gap S` | 1.6 x the median pulse length (0.8 s at 0.5 s) | A gap longer than this starts a new digit |
| `eec4 decode --code-gap S` | midpoint of the published digit and code gaps (3 s), scaled by pulse length | A gap longer than this starts a new code |
| `eec4 codes [--test T]` | every code | Offline: the code table, each row with its sources and whether they agree |
| `eec4 howto` | - | Offline: the test connector, the STI jumper, the meter or lamp, KOEO and KOER steps, erasing, timing; each with its sources |
| `bus defs [NAME]`, `bus check` | - | Offline: list or show the packaged definitions (every row with its source); validate them all (exit 1 if one is bad) |
| `bus import-dbc FILE --source TEXT --out FILE [--vehicle NAME] [--bus NAME] [--note LINE]...` | vehicle: the `--out` file name without `.toml`; bus: none; no notes | Offline (ADR-0037): the messages and signals of a DBC file into a definitions file. `--source` goes on every row, every row is `verified = false`; `--bus` on every message; each `--note` is a header comment line. Signal names become `MESSAGE.SIGNAL`. Multiplexed, float and out-of-range signals and messages over 8 bytes are skipped and listed in the header. Never writes commands or start conditions. Exit 2 on a bad DBC line or a missing file |
| `bus import-dbc --sender-rules FILE` | none | ADR-0046: for messages whose DBC sender is `XXX`, a sender from the message name: a TOML file with `source` and `[[rule]]` rows `prefix`, `module` (first match wins; `""` leaves it unknown). Written with `sender_inferred = true`. The DBC's own senders and receivers are always kept (placeholders `XXX`, `Vector__XXX` left out); receivers are never inferred. The Jetta's rules: `src/obd2tool/data/bus-senders/vw-pq.toml` |

## Vehicle profile keys: `[[module]]` keys for `visit` (ADR-0039)

Optional, on a `[[module]]` row; `profile check` refuses a value that breaks the rule. Add them by editing the
profile or the local findings file.

| Key | Default | Meaning |
|---|---|---|
| `sweep` | none (no sweep at a visit, unless `--sweep`) | The range `visit` sweeps: on a `kwp-tp20` module measuring block groups, decimal `LO-HI` within 0-255 (e.g. `"1-255"`); on a `uds` module identifiers, hex `LO-HI` (e.g. `"F180-F19F"`). Not on `obd` modules |
| `backup_dids` | none (F180-F19F only) | Identifier ranges, hex, comma-separated (e.g. `"0600-06FF,0700"`), that `visit` backs up besides F180-F19F, as `backup --dids` does. Not on `obd` modules |

## Vehicle profile keys: `[[regen]]` (ADR-0036)

In `src/obd2tool/data/vehicles/NAME.toml` or the local findings file (`profile add-regen` writes one there). Every row also has `source` and
`verified`. `profile check` refuses a row that breaks a rule below.

| Key | Default | Meaning |
|---|---|---|
| `name` | required | Unique in the profile; what `regen ... ROW` takes |
| `module` | required | A `[[module]]` id of the profile (UDS request id, or a TP2.0 address) |
| `mode` | required | `parked` (vehicle stopped, engine may idle) or `driving` (may start while moving) |
| `procedure` | required | The documented steps, as the source gives them; printed |
| `protocol` | `uds`; `kwp` on a TP2.0 module | On a TP2.0 module, `uds` means UDS inside TP2.0 (always under `raw`) |
| `start`, `stop` | none | Requests as hex, several separated by spaces, sent in order, e.g. `"1003 3101ABCD"`. `stop` only with `start` |
| `duration` | none | Printed |
| `coolant_min_c`, `fuel_min_pct` | none | Conditions checked from PIDs 05 and 2F (float, e.g. `60.0`) |
| `engine_running` | false | Condition: rpm above 0 (PID 0C) |
| `conditions` | none | Conditions the tool can't check (gear, parking brake, hood); printed |
| `pids` | none | Service 01 PIDs to show, hex, comma-separated, e.g. `"8B, 7C, 78"` |
| `blocks` | none | Measuring block groups to show, decimal, comma-separated (TP2.0 modules only); field names from `[[block_field]]` |
| `drive_speed_min_kmh`, `drive_rpm_min`, `drive_rpm_max` | none | Driving rows only: targets shown live as `IN BAND` or `not now` |
| `notes` | none | Printed |

## VW TP2.0 timing (`tp20.Timing`, ADR-0038)

Not command-line options: one dataclass in `src/obd2tool/tp20.py`, so every time and count is in one
place. The module's A1 answer replaces the block size, T1 and T3 for its channel.

| Field | Default | Meaning |
|---|---|---|
| `setup_ms` | 40 | Adapter listen window after the setup request and after A0. Longer lets the module's repeated setup answers delay A0 past the point where it gives up (Q7, 200 ms: no answer) |
| `setup_tries` | 2 | Channel setups per open; a refusal (D6-D8) is not repeated |
| `ack_timeout_ms` | 100 | How long to wait for the module's ACK until its A1 gives its T1 |
| `module_t1_ms` | 100 | How long the module waits for our ACK: the T1 our A0 sends (`8A`); the listen window stays inside it |
| `window_min_ms`, `window_max_ms`, `window_share` | 40, 150, 0.7 | Data listen window: `window_share` of the module's T1, within min and max (70 ms for 100 ms) |
| `ack_retries` | 2 | Times a read's block is sent again without an ACK (the Q7's modules repeat theirs twice) |
| `polls` | 40 | Channel tests (A3) while a module works on an answer, per message |
| `keepalive_s` | 0.5 | A channel test after this long without traffic |
| `keepalive_tries` | 2 | Channel tests without an answer before the channel counts as lost |
| `read_resends` | 1 | Times a read is sent again on a new channel after the channel failed; changes: never |

When a run needed any retry or recovery, it prints a per-module summary on stderr and writes
`$OBD2TOOL_DATA_DIR/logs/YYYY-MM-DDTHHMMSS-tp20.jsonl` (one line per event with `ms` from the start, then
`tp20_summary`). `--record` adds the same as `tp20` to the recording, and every recorded exchange now has
`ms` (when it was sent, from the start) and `took_ms` (how long the adapter took).
## Vehicle profile keys: `[[procedure]]` (ADR-0040)
In `src/obd2tool/data/vehicles/NAME.toml` or the local findings file. Every row also has `source` and
`verified`. `profile check` refuses a row that breaks a rule below.
| Key | Default | Meaning |
| `name` | required | Unique in the profile; what `procedure ... ROW` takes |
| `module` | required | A `[[module]]` id of the profile (UDS request id, or a TP2.0 address); not an `obd` module |
| `kind` | required | What it is for, e.g. `parking-brake`, `abs-bleed`, `abs-initialization`; printed |
| `procedure` | required | The documented procedure, as the source gives it; printed |
| `protocol` | `uds`; `kwp` on a TP2.0 module | On a TP2.0 module, `uds` means UDS inside TP2.0 (always under `raw`) |
| `conditions`, `duration`, `notes` | none | Printed |
| `steps` | none | An array of inline tables, in order: `{ description = "...", request = "1003 31010B01", wait_s = 2.0, pause = true }` |
| step `description` | required | What the step does; printed, and the Enter prompt's text |
| step `request` | none | Requests as hex, several separated by spaces, sent in order |
| step `wait_s` | 0 | Seconds to wait after the step (0 to 600, a float); TesterPresent (UDS) or the channel test (TP2.0) keeps the session |
| step `pause` | false | The owner presses Enter before the step (the work between two steps, e.g. changing the pads) |

## Plan format 2: a programming run (ADR-0043)

One JSON object; `plan FILE --new` writes one, `plan FILE` checks it. The SHA-256 covers everything below, so
any change needs a new confirmation. Hex values are strings.

| Key | Default | Meaning |
|---|---|---|
| `kind`, `format`, `name`, `capability`, `class` | required | `plan`, `2`, a-z 0-9 `-` (typed to confirm), `programming`, `W2` |
| `target.vehicle`, `.access` | required | A label; `obd-port`, `gateway-bypass`, `bench` or `simulator` |
| `target.protocol`, `.tx`, `.rx` | required | `uds`; request and answer CAN ids (3 or 8 hex digits) |
| `target.identity` | required | `{"F187": "...", "F189": "..."}`: what the module must report (22 DID, as text); also the fields a stored backup must match |
| `preconditions.engine`, `.stationary`, `.min_voltage` | required | `off` or `idle`; `true`; volts, checked where the link measures them (ELM327) |
| `sequence.security.level`, `.algorithm` | required | The seed request's level (odd); a name in `keys.py` (only `sim` today, made up) |
| `sequence.erase_routine` | required | Routine id of the erase, `FF00` |
| `sequence.check.routine`, `.data`, `.expect` | required | Check routine (`FF01`), its option bytes, the start its status must have (`00`; empty: anything) |
| `sequence.reset` | required | `01` (hard reset; the only one the capability covers) |
| `sequence.pre_check` | none | `{routine, data, expect}` run in the extended session before 10 02 |
| `sequence.tester_present_s` | 2.0 | 3E 80 when the module has heard nothing this long |
| `sequence.reset_wait_s` | 1.0 | Wait after the reset before the identity is read |
| `sequence.erase_timeout_ms`, `.check_timeout_ms`, `.transfer_timeout_ms` | 10000, 10000, 1000 | Answer timeouts (an ELM327 waits at most about 1 s per frame) |
| `sequence.max_block_length` | the module's | Cap on the bytes of one 36 request |
| `blocks[].name`, `.file`, `.sha256`, `.bytes` | required | The image: a file in the plan's folder, its SHA-256 and size |
| `blocks[].address`, `.data_format`, `.address_and_length_format` | required | Where it goes; the data format identifier (`00`: plain); the address and length format (`44`: 4 + 4 bytes; `22` fits an ELM327) |
| `blocks[].erase` | the block's address and length record | The erase routine's option bytes; `""` for none |
| `backup.method`, `.session`, `.security`, `.address_and_length_format`, `.data_format`, `.ranges`, `.chunk` | none (no section) | What `fw read --plan` reads: `upload` or `read-memory`, `programming` or `extended`, security access or not, `[{address, size}]` |
| `verify` | `none` | `upload` or `read-memory`: read each block back after the check routine and compare its SHA-256 |
| `identity_after` | none | What the module should report after the reset; a difference is reported, exit 2 |
| `recovery` | required | Text lines shown with the plan |
| `notes` | none | Text |

## Makefile variables

| Variable | Default | Meaning |
|---|---|---|
| `DEVICE` | first entry in `/dev/serial/by-id/` | Adapter passed into the container as `/dev/obd` |
| `ARGS` | `info` | Arguments to `obd2tool` for `make run`; for `make profile`, what follows `profile` (`list`, `show NAME`, `name-field ...`; no adapter). For `make fw`, what follows `fw` (`info /data/firmware/FILE.bin`, `compare A B`, `convert SRC DST`). For `make sim` (practice, no adapter): `baseline --label practice --uds11 700-7FF --tp20 01-7F` when not given |
| `DATA_DIR` | `~/.local/share/obd2tool` | Mounted at `/data` for logs and snapshots (`run`, `sim`, `compare`, `provenance`, `profile`, `fw`; firmware files go in its `firmware/`); `make sim` writes only to its `sim` subfolder. Paths the tool prints start with `/data` |
| `IMAGE` | `obd2tool-dev` | Image name |
| `OUT` | `build/obd2tool_pids.h` | Where `make gen-c` writes the header (a path inside the repo folder; `build/` is not committed) |
| `SIM` | unset | `make serve SIM=1`: the server runs every command on the practice car and takes no adapter |
| `SERVE_PORT` | `8765` | The port `make serve` listens on, on 127.0.0.1 (the container uses the host network, so serve sees local requests as local) |
| `APP_IMAGE` | `obd2tool-app-dev` | The app's build image (`apps/Dockerfile`, Flutter 3.44.0) for `make app-test`, `make app-linux`; Dart packages are cached in the Docker volume `obd2tool-pub-cache` |
| `TAILNET_IP` | the address of `tailscale0` | `make relay-up`: where the relay and the scan API listen for the phone |
| `WORKSTATION` | `TAILNET_IP` | `make app-android`: the workstation address built into the Android app as its default (`--dart-define=OBD2TOOL_WORKSTATION`; not committed) |
| `CAN` | `can0` | The SocketCAN interface for `make can` (runs with the host's network) |
| `ARGS` for `make eec4` | `howto` | What follows `eec4` (`howto`, `codes`, `decode KOEO 11 10 11`, `decode KOEO --pulses /data/FILE.csv`); `DATA_DIR` is mounted at `/data` |
