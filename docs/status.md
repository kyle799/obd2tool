# Status (2026-12-03)

## Works
- Library and CLI: `info`, `ecus`, `pids`, `live`, `dtc`, `log`, `ports`, with `--replay` and `--record`.
- Manufacturer reads (2026-12-02, ADR-0008): `modules` (UDS discovery on 7E0-7E7, or `--uds11 RANGE`,
  `--uds29 RANGE`, `--tp20 RANGE`; reads the standard identification identifiers), `module-dtc` (UDS 19 02,
  or KWP 18 over TP2.0), `did`. Tested against the simulator (`sim.py`) only.
- KWP2000 on plain ISO-TP and `probe` (2026-12-04, ADR-0049): `--kwp-tx` on `module-dtc`, `blocks`,
  `module-functions`; `probe --tx ID [--tp20 ADDR]` says how one module talks. Simulator only.
- `ATM0` before `ATSP0`: the protocol search no longer saves to the adapter's EEPROM.
- `compare OLD NEW` (2026-12-02): offline diff of two snapshots (reflash, module replaced, VIN changed; the
  VIN itself is never printed). `ecus` flags an ECU whose VIN disagrees with the others (provenance).
- `ecus` (2026-12-02): every ECU answering services 01/09, with its name (09 0A), calibration IDs (09 04)
  and CVNs (09 06); `--save` writes a snapshot under `$OBD2TOOL_DATA_DIR/snapshots`.
- Changes (2026-12-02, ADR-0011, ADR-0012): session approvals (`approvals.py`), grants in the guard, parked
  check and run log (`writes.py`), and the first capability, `clear-codes` (OBD 04, UDS 14, KWP 14).
  Simulator only.
- Relayed approval (2026-12-02, ADR-0013): `approve CAP --owner-said "..."` lets the owner approve through
  an agent; the words are kept with the grant and in the run logs.
- Coding, first part (2026-12-02, ADR-0014): `write-did` writes one UDS identifier with old value saved,
  read-back and an undo command. Simulator only.
- Active tests (2026-12-02, ADR-0015): `io-control` holds a UDS output and always returns control;
  `routine` starts, stops or reads a routine. Airbag deployment and programming routines are excluded.
  Simulator only.
- Diagnostic sessions as reads (2026-12-02, ADR-0010): KWP `10 89` when a module refuses a read; UDS `10 03`
  with `--extended`.
- `provenance` (2026-12-02, ADR-0018): the local register. `provenance add` takes `ecus --save` and
  `modules --save` snapshots into `$OBD2TOOL_DATA_DIR/provenance.json`: per vehicle (VIN hash, optional label)
  and module, first and last seen, identifiers, dated changes, VIN match or mismatch (no VIN stored), origin
  set by the owner, notes. Offline. Not built: mileage and hours records (ADR-0007 section 4).
- Vehicle profiles (2026-12-02, ADR-0019): five starter profiles holding only what docs/vehicles.md states;
  no module, identifier, output or routine is known yet. `--vehicle NAME` on `did`, `write-did`, `io-control`
  and `routine` prints what the profile says an identifier is.
- Readiness (2026-12-02, ADR-0017): PID 01, 41 and 03 decoded from bit fields in the data file; `dtc` prints
  each supported monitor per ECU, `clear-codes` prints them after an OBD clear. Synthetic data only.
- `baseline` (2026-12-02): `info`, `ecus --save`, `pids`, `dtc`, `modules --save` in one run, then the
  snapshots go into the provenance register. Reads only.
- Practice mode (2026-12-02): `--sim` / `make sim` runs every command against a built-in made-up car
  (`sim.practice_car()`), data kept in the `sim` subfolder. It models no vehicle: it rehearses the commands
  and the approval flow, and verifies nothing about any car.
- `blocks` (2026-12-02, ADR-0020): VW/Audi measuring blocks decoded from a formula table kept as data
  (161 formula ids decoded, 17 of them marked "sources disagree" and decoded from the majority; 7 left
  raw). Simulator only.
- `sweep` (2026-12-02, ADR-0021): reads-only dump of one module to `snapshots/...-sweep-TARGET.json`: VW/Audi
  TP2.0 identification, codes and measuring block groups 1-255 (raw and decoded), or a range of UDS
  identifiers (default F180-F19F). Paced (20 ms); Ctrl-C or three link errors in a row stop and still save;
  `compare` works on two sweeps. Simulator only: how a module behaves under hundreds of reads in a row is
  unverified (F11).
- Local findings (2026-12-02, ADR-0022): `profile add-module`, `name-field` and `name-did` write
  `~/.local/share/obd2tool/vehicles/NAME.toml`, laid over the packaged profile; `blocks --vehicle` prints
  field names. No finding recorded yet for any car.
- Diesel and aftertreatment PIDs (2026-12-02, ADR-0023): 61-63, 69, 6B, 6D, 70, 71, 73-79, 7A-7C, 83, 85, 88,
  8B, 9B, A1, A4 decode from data, honouring the ECU's supported-field flags; `live`/`log --pids diesel`.
  Synthetic data only.
- First car run (2026-12-03, 2009 Audi Q7, vLinker FS, laptop with Fedora and SELinux enforcing; reads only):
  `info` and `baseline` work (two OBD ECUs, 7E8 and 7E9; supported PIDs, codes, freeze frame, readiness).
  The UDS scan of 7E0-7E7 found no module. The TP2.0 scan found 27 modules after ADR-0024; 12 gave
  their identification. Recordings and snapshots are on the laptop, outside the repo.
- First Ram run (2026-12-03, 2022 Ram 2500 Cummins, parked and idling; reads only): one OBD ECU (7E8, CAN 11-bit,
  six calibrations); no engine codes, 8 of 8 monitors complete; the diesel PIDs answer (ADR-0023). Body
  modules on tx - 0x280 answer UDS reads through the OBD port: 740, 742, 744, 747, 74B, 754, 763. A module
  that sends "response pending" and its answer in one batch is now read (isotp.py). Most module code
  lists are every code the module can set; `module-dtc` now lists only those with a failure bit.
  The module addresses are recorded as local findings, not yet in the repo profile.
- Ram profile, sourced from the Jeep JL (2026-12-03, unverified): BCM at 620/504 (outside the range scanned),
  drivetrain module 74B, HVAC/radio/center stack on the second bus; horn (BCM D0AD) and courtesy lamp (D1BE)
  output tests; four engine DPF identifiers (8100, 8122, 810D, 8142). Not found: the cluster, lock, wiper
  and chime outputs, any routine, a forced regeneration, and the vLinker's bus-select command.
- Second Ram visit (2026-12-03, reads only): the BCM answers at 620/504 (local finding). The four ScanGauge DPF
  identifiers and F194 are refused by the 2022 engine (requestOutOfRange): that list is for 2013-2019. 74B
  refuses 22 and 19 (serviceNotSupported) and 10 03 (subFunctionNotSupported). Charging 13.7-14.3 V at idle;
  the cranking dip was not captured (the log started after the engine did).
- Built 2026-12-03 for ADR-0026, synthetic data and the simulator only; nothing below has run on a car, a
  CAN interface or the board:
  - C tables (ADR-0027): `gen-c` writes the PID tables, bit fields and a decoder as one C99 header; the
    tests compile it and compare every entry with the Python decoder.
  - Telemetry lines (ADR-0027): `log --format truck` writes `O,unix,uptime_ms,ecu,pid,data` lines;
    `telemetry decode` reads them from any truck_computer log.
  - Raw CAN link (ADR-0028): `--can INTERFACE` runs every command over SocketCAN with the tool's own ISO-TP;
    `--sim --can sim` is the practice car on a simulated bus, TP2.0 modules included.
  - Bus traffic (ADR-0029): `bus record` (receive only), `summary`, `diff`, `decode`, `start-check`, `defs`,
    `check`; the definitions format for messages, commands and start conditions; a made-up practice file
    and a simulated body controller that applies each command's expected effect.
  - Bus definitions from opendbc (2026-12-03, ADR-0037): `bus import-dbc` turns a DBC file's messages and
    signals into a definitions file, every row sourced and unverified. Imported from opendbc at commit
    8bbfd0aa (MIT): `ram-2500-2022-opendbc` (Ram HD, 23 messages), `vw-jetta-tdi-2013-opendbc` (VW PQ, 86),
    `audi-q5-2011-opendbc` (MLB, 145). opendbc does not list the Jetta's or the Q5's model year, and has no
    file for the Q7. None of it has been seen on a car (F28).
  - Senders and receivers (2026-12-03, ADR-0046): bus definitions keep who sends a message (`sender`,
    `sender_inferred`) and who reads a signal (`receivers`); the Jetta and Q5 files re-imported at the same
    commit with them (vw_pq names 6 senders, 36 more inferred from the message names; vw_mlb names 134 with
    real ECU names; the Ram file unchanged, its sources name one). `bus deps FILE --module MOD [--missing
    MODS]`: what a module sends, receives (grouped by sender, with cycle times) and loses without other
    modules. For the Bronco II swap, per opendbc the Jetta engine ECU is named as reader of Bremse_1 (ABS)
    and Getriebe_1 (transmission) only; 72 messages name no reader (docs/vehicles.md). A made-up engine ECU
    (`busdeps.SimEngine`, `sim-swap`) sets a fault when an input stays away 3 cycles; `bus record --sim-model
    swap --sim-missing MODS`. Offline and simulator only.
- Service intervals (2026-12-03, ADR-0030): `[[service_interval]]` rows in the vehicle profile,
  `profile add-service`, `service` (reads every counter) and `service-reset` (writes the row's value under
  `coding`, or starts the row's routine under `active-test`). Simulator only; no row exists for any car.
- `send` and the `raw` approval (2026-12-03, ADR-0031): any OBD, UDS or KWP2000 request the owner types, to
  any module, over either link, programming included; shown and decoded first, parked check, logged.
  `service-reset --value`; `send --at` for the owner's own adapter commands (ADR-0032). Simulator only.
- Configuration backup and restore (2026-12-03, ADR-0034): `backup --tx ID` saves a UDS module's identifiers
  (F180-F19F, `--dids` ranges, the profile's identifiers) raw, refusals with their code, to `backups/`;
  `backup --tp20 ADDR` keeps KWP `1A 9B` (short coding), `1A 9A` and `31 B8 00 00` raw, or reads UDS inside
  TP2.0. `backup compare` (and `compare`) diffs two. `restore FILE` writes a UDS module's differing
  identifiers back through `write-did` under `coding`, `--dry-run` shows the plan, a module with other part
  or software numbers needs `--force`; identification and the VIN are skipped (by hand with `send`). KWP
  restore not built (F17). Simulator only, both links.
- `bus record --elm` (2026-12-03, ADR-0048): the bus recorded through the ELM327 adapter's silent monitor
  mode (`ATCSM1`, `ATMA`), restarted after `BUFFER FULL` with the overflows counted; same candump log.
  Simulator only; first use: whether the Jetta's OBD port carries the engine bus (F28).
- `obd-tests` (2026-12-03, ADR-0035): service 06 on-board monitor test results per ECU, MID and TID, scaled
  from `data/sae_j1979_service06.toml`, with PASS/FAIL against the limits; `--mid`, `--save`. The practice
  car answers three made-up monitors, over the adapter and `--can sim`. Simulator only.
- DPF regeneration (2026-12-03, ADR-0036): `[[regen]]` profile rows and `regen --vehicle NAME [ROW]`: the
  documented procedure with its source, readings (speed, rpm, coolant, fuel, the row's PIDs and measuring
  blocks) and conditions; with a start request in the row: the requests shown, the approval of the
  capability that covers them, the start, readings live and logged, the stop on Ctrl-C; `--dry-run`,
  `--force`, `--watch`. A row with `mode = "driving"` may start while the vehicle moves, the only change
  that may (`writes.check_regen_vehicle`). Rows recorded from public sources, unverified: Ram "forced
  stationary desoot"; Jetta "Regeneration while Standing" and "while Driving", with the engine module (01)
  and the measuring block fields of groups 099 and 108. No start request is known for either (F33). The
  practice car has a made-up regeneration (profile `sim-practice`, `--sim` only). Simulator only, both links.
- `profile add-regen` (2026-12-03): records a `[[regen]]` row in the local findings file, one option per
  row key, checked by the same `[[regen]]` rules; refuses a row name the profile already has. Offline.
- Freeze frame 0 (service 02; in `dtc` and the `clear-codes` run log since 2026-12-02): checked 2026-12-03,
  decoding was already complete (frame 0's support bitmaps, PID 02 the code that stored it, the other PIDs
  with the service 01 table; layout `42 PID FRAME data`, Wikipedia "OBD-II PIDs" and x-engineer.org
  "OBD Diagnostic Service (Mode) $02"), so no separate command was added. Added 2026-12-03: the practice
  car answers a made-up frame 0 stored by P0133, erased by service 04, over the adapter and `--can sim`.
- TP2.0 recovery (2026-12-03, ADR-0038): from what the Q7's recordings show (F25). Channel setup tried twice; a read's block sent again when its ACK is missing; lost frames, a closed channel, a silent module or unanswered channel tests reopen the channel and send a read again once, with its `10 89` session; a change is never sent again and a failure after it left is reported as an unknown outcome; the block size, T1 and T3 of the module's A1 honoured; every time and count in `tp20.Timing`. A per-module report of retries and recoveries on stderr, in `logs/...-tp20.jsonl` and in `--record` files, which now also time each exchange. The simulator injects each fault, seeded (`sim.Faults`), over the adapter and `--can sim`. Simulator only.
- Offline firmware and calibration files (2026-12-03, ADR-0042): `fw info` (size, SHA-256, MD5, format:
  raw, Intel HEX, S-record, ODX with its flash data blocks, FRF and SGO named and not opened, ZIP, gzip;
  entropy per block; Bosch hardware and software numbers, Bosch family names, VW/Audi part numbers,
  versions; CRC-32 over the image and `--range`s matched against CVNs from `--cvn` or an `ecus --save`
  snapshot, whose calibration IDs are also searched for), `fw compare` (length, differing regions, hex view,
  changed strings), `fw convert` (Intel HEX, S-record, binary, address ranges; plain ODX blocks out). Our
  own readers, no new dependency. Synthetic files only; no real firmware file has been read (F34).
- Maintenance procedures (2026-12-03, ADR-0040): `[[procedure]]` profile rows (ordered steps, each a
  description and, once known, its requests, a wait and an Enter pause) and `procedure --vehicle NAME [ROW]`:
  the documented procedure with its source and steps; with requests in the row: the approval of the
  capability that covers them, the parked check (again before every step that sends), the steps in order
  with Enter where the row pauses, a refused step stops it, everything logged; `--dry-run`. Rows recorded
  from public sources, unverified, without requests: Q5 "epb-pad-change" (module 53, basic settings 007,
  006, 010); Ram "abs-bleed" and "abs-initialization" (ABS 747). The Q7 (4L) has a pedal parking brake
  (fact). The practice car has a made-up parking brake (routines 0B01/0B02). Simulator only, both links.
- VW/Audi KWP2000 requests as data (2026-12-03, ADR-0044): login, basic settings, adaptation, short coding
  and output test requests in `data/vag_kwp2000_requests.toml` (17 rows, loader `vagkwp.py`, validated),
  every row from kw1281test (login also OpenHaldex-C6), unverified; `send --tp20` names each request before
  it goes (`safety.describe`). Nothing in the guard changed: they go under `raw` only. No car has answered
  one yet (F17).
- Ram 2500 rows recorded 2026-12-03 from public sources, unverified: engine answer id 7E8, transmission
  7E1/7E9 (other FCA vehicles), F132 on the six opendbc modules and F195 on the engine and transmission,
  oil life in the ECM (bulletin, no identifier), PID 8B's contents, and a forum hint that enhanced engine
  identifiers need a session (docs/vehicles.md).
- `visit --vehicle NAME` (2026-12-03, ADR-0039): one command per car visit. From the profile: ECUs, modules
  (OBD ids and the profile's UDS and TP2.0 modules), generic codes and readiness, each module's codes,
  service 06 results, the profile's identifiers, measuring blocks and service counters, sweeps of modules
  marked `sweep` (or all with `--sweep`), a backup of each module; freeze frames once the `freeze-frame`
  command exists (skipped until then). Everything in `visits/<time>-NAME/` with `summary.json` (per step
  ok/failed/skipped, codes, modules answering, what changed since the previous visit). A failed step does
  not stop the visit; Ctrl-C keeps what was saved; `--only`, `--skip`, `--list`. Reads only (the tests wrap
  the guard and fail on any grant). The profile's `[[module]]` rows take `sweep` and `backup_dids`. Simulator
  only, both links (`sim-practice` now lists the practice car's four modules, made up); not yet run at a car.
- Plan format (2026-12-02; ADR-0009 accepted by the owner 2026-12-03): `plan.py` validates a plan, computes
  its SHA-256 and checks a confirmation against plan, target identity, session and age; `plan FILE` shows
  one. Format 2 for programming runs and `plan FILE --new` (2026-12-03, ADR-0043).
- Programming runner and firmware backup store (2026-12-03, ADR-0043), simulator only, both links: the
  `programming` capability (UDS 10 02, 27, 31 01/03 outside E200-E2FF, 34-37, 23, 11 01; never picked by a
  profile row); `flash --plan FILE` (images by SHA-256, request sizes against the link, parked and engine
  off, supply voltage where measured, identity compared, a stored backup required, the approval, the
  plan's name typed or its SHA-256 given, then 10 03, pre-check, 10 02, 27 through a key algorithm in
  `keys.py`, erase, 34, 36 with the block counter, 37, check routine, optional read-back, 11 01, identity
  after; 3E 80 in long waits; "response pending" waited out; progress per 10 %; a stop is reported with
  the step, block, counter, address and bytes acknowledged in `runs/*-programming-report.json`, and the
  same command starts over); `--dry-run`, `--force`, `--confirm`; `fw read` (upload or read memory, read
  twice, stored in `firmware/backups/` with a sidecar only when both match). The practice car has a made-up
  bootloader at 6E0 (`sim.Bootloader`, `sim.FlashFaults`: wrong key, wrong counter, interruption, failing
  check) and the made-up key algorithm `sim`. Over an ELM327 only plans whose requests fit one CAN frame
  run (7 bytes; 5 data bytes per transfer): real images need the raw CAN link. Nothing has run on a module
  (F37).
- The guard (reads and granted changes) with tests; VIN redaction with tests.
- Volvo 29-bit module addressing (2026-12-04, ADR-0050), simulator only: `Target.volvo`, `modules --volvo`,
  `--tx 1DD0xxxx` on the UDS commands; the ELM327 link switches between 11 and 29-bit ids in RAM (`ATTP`,
  only with memory off) and sends 29-bit headers as `ATCP` plus a 3-byte `ATSH`.
- The app (2026-12-05, ADR-0051 Proposed, branch `apps`): `obd2tool serve`, the local API that runs the
  tool's own read commands; the Flutter app's Linux build (a scan screen: adapter state, `info`, `dtc`,
  `ecus`, `obd-tests`, `live`, `visit`, output, Stop, Find adapter, a Battle Station button); the laptop's
  kiosk boot entry (cage, `apps/linux/kiosk/install.sh`). Tested on the practice car and in the app's
  widget tests. Installed on the laptop 2026-12-24 (boot entry added, normal entry still the default; `obd2tool-serve`
  checked; the kiosk boot itself not tried yet, F40).
- The phone relay (2026-12-05, ADR-0052 Accepted): `obd2tool relay` and `serve` on the workstation's tailnet
  address (`make relay-up`, running on the workstation since 2026-12-05), `--port socket://` in the tool,
  the Android Adapter tab (Bluetooth Classic through the app's own Kotlin, no plugin: the maintained one,
  flutter_blue_classic, is GPL-3.0) and Scan tab. Tested with a fake phone playing the practice car through
  the running relay over the tailnet address; not yet with a real phone or adapter (F41).
- 1061 tests pass in the container (`make test`) against a **synthetic** CAN 11-bit session and the simulator.

## Not done
- Nothing has run on a car or on the real adapter (arrives 2026-12-03).

## Findings

| # | Severity | Finding | Next step |
|---|---|---|---|
| F1 | Medium | Only CAN protocols (ELM327 6-9) are handled. Fine if every OBD-II car here is CAN, which is unverified. The 1987 Bronco II has no OBD-II at all: its EEC-IV self-test codes are read with a jumper and a meter or lamp and decoded offline by `eec4` (ADR-0041, 2026-12-03); unverified on the truck: the engine, the connector, the timing (gap inside a digit, code gap), the engine id count, code 67 on a manual | Check each car with `info`; add K-line/J1850 only if one needs it. Bronco II: a first KOEO reading (`make eec4 ARGS=howto`), then record the codes and timing in docs/vehicles.md |
| F2 | Medium | The adapter's USB chip, device node and baud rate are unknown | First plug-in: `dmesg`, `make ports`, `make run ARGS=info`; record here |
| F3 | Low | PID 1C (obd_standard) is still raw. Bit-field PIDs 01, 41, 03 done 2026-12-02 (ADR-0017), unverified on a car. Service 06 decoded 2026-12-03 (ADR-0035) on the simulator only: names and scalings from python-OBD and scapy (GPL, facts only) checked against GM's published tables; 11 UASIDs with one source are shown raw, MIDs B0-B3 are unnamed (sources disagree), J1979-2 (F6xx identifiers) is not read | Read PID 01 and `obd-tests` on a car and compare with another scan tool |
| F4 | Low | `make run` device access from the container (group, SELinux) untested on this host | Test with the adapter |
| F5 | Info | Manufacturer module diagnostics (Audi/VW KWP2000-over-TP2.0, UDS; Ram behind its gateway) not started; needs addressing commands that ADR-0002 doesn't allow yet | Propose an ADR after the generic OBD-II run on the Q7 |
| F6 | Low | The C table generator exists (ADR-0027, 2026-12-03); the header has not been compiled for the ESP32 or used by the firmware | In truck_computer: take the `make gen-c` header into the firmware build |
| F13 | Info | Closed 2026-12-03: the owner accepted ADR-0009 ("Yes, accept and build"); the runner is built on the simulator (ADR-0043, F37) | - |
| F15 | Medium | `clear-codes` has only run on the simulator. The KWP2000 form (`14 FF 00`, answer `54 FF 00`) agrees with a TP2.0 module emulator built against real diagnostic software (domnulvlad/KWP1281-VWTP2.0_converter_ESP32, `responses.h`), but has not been sent to a car | First use on the Q7: one module with `--tp20`, then check with `module-dtc` |
| F17 | Info | Still to build of the owner's list (2026-12-02): service resets, and the VW/Audi KWP side of coding, adaptations and output tests. Each needs an ADR, and requests from the car or a cited source | Researched 2026-12-02 and 2026-12-03, see "VW/Audi KWP2000 research" below. Since 2026-12-03 the requests for login, basic settings, adaptation, short coding and output tests have one unverified source, kw1281test (Bosch EDC16 over K-line; login also OpenHaldex-C6 over TP2.0), recorded in `data/vag_kwp2000_requests.toml` (ADR-0044) and named by `send`. Service resets: still the Ross-Tech adaptation channel only. Next: try them by hand on a parked car with `send --tp20 ADDR` (docs/operations.md, "VW/Audi KWP2000 by hand"), start with an adaptation read; what works becomes verified rows, then commands with their own ADR |
| F19 | Medium | `io-control` and `routine` have only run on the simulator; no output or routine identifier is known for any car, and whether a module releases an output by itself when the link drops is unverified | Identifiers from the car or a cited source into docs/vehicles.md; first test on something harmless (a lamp, a fan) |
| F18 | Medium | `write-did` has only run on the simulator, and no identifier's meaning is known for any of the cars | First use: read identifiers with `did`, record their meaning and source in docs/vehicles.md, then write. Identifiers also go into the vehicle profile (`data/vehicles/*.toml`) |
| F20 | Low | `--vehicle NAME` (also on `blocks`) is not checked against the connected car: the wrong name prints the wrong meaning | Bind a profile to the vehicle by the VIN hash the approvals use, kept outside the repo |
| F23 | Low | Local findings exist on one machine until moved into the repo by hand; a local row wins over a later-corrected packaged row | Move rows after each visit (docs/vehicles.md); `profile show` marks which is which |
| F24 | Medium | The diesel PID layouts rest on Wikipedia and the OBDb signal set (both CC BY-SA; only facts used); PID 70's scaling and PID 7C's byte positions are uncertain in Wikipedia and follow OBDb; 6B wide-range sensors are not decoded. Which PIDs the Ram and the Jetta list is unknown. OBDb asks products shipping its data to contact the project | First diesel run: `pids`, then `live --pids diesel`; compare boost and exhaust temperature with something known. Owner: decide whether to contact OBDb |
| F25 | High | TP2.0 on the Q7 is not reliable yet. What the five recordings of 2026-12-03 show (ADR-0038, Context): a parameters request sent too late after a 200 ms window; a frame repeated twice without our ACK, then the channel closed; frames of an answer lost between adapter commands (03, 05, 34, 52); "response pending" only after 4-5 channel tests and up to 8 in a row (20, 21, 31, 3C; 31 then closed); 01 and 02 never answer a setup. Done 2026-12-03, simulator only (ADR-0038): frames that arrive with an ACK are kept; setup tried twice; a read's block sent again without an ACK; lost frames, a closed channel or a silent module reopen the channel and send a read again once (never a change: its outcome is reported unknown); the module's A1 timings honoured; a report of every retry and recovery in the run output, `logs/...-tp20.jsonl` and the recording, which now has times. About 10 modules refuse KWP `1A` with serviceNotSupported; UDS reads inside TP2.0 are built for them (ADR-0025). Needs the car: whether recovery is enough, how a real module takes a resent block, the times in the recording, why 01 and 02 do not answer | Re-run `--record /data/q7-tp20.json modules --tp20 01-7F`; read the `tp20` report; then `module-dtc --tp20` on each module |
| F26 | Low | The Ram reports `boost_a_pressure` 0 kPa at idle (raw byte values zero, support bit set), while exhaust pressure reads 85.56 kPa, about barometric. The SAE definition is absolute pressure; the truck may send gauge pressure | Read `live --pids diesel` under load; compare with a known gauge |
| F21 | Low | The register lists one ECU twice when it appears in both snapshot kinds (`7E8` from `ecus`, `7E0/7E8` from `modules`) | Merge them for 11-bit OBD ids once seen on a car |
| F22 | Medium | Measuring block formulas (ADR-0020) are a community table published for KWP1281, never checked on a car; 17 ids are decoded from the majority of sources and marked on screen (the owner, 2026-12-02), among them air mass (49), injection quantity (39) and mass flow (25, 53); 7 stay raw (32, 37, 45, 46, 72, 127, 164); fields have a value and unit but no name. Ids 71-181 come from one MIT source that cross-checked a GPL one | First run on the Q7: check 3 known values; settle the marked ids from the car. Ids 71-181 from the one MIT source: accepted by the owner 2026-12-02 |
| F10 | Low | Decided (ADR-0010): a module that refuses a read gets KWP `10 89` and one retry. Whether the Q7's modules need it is unverified | See on the Q7 |
| F11 | Medium | TP2.0 through an ELM327 depends on the adapter's timing (ATST, 100 ms default here); untested on hardware. Waiting answers are polled with channel tests (A3) | First run on the Q7: `modules --tp20 01-01`, then wider |
| F12 | Low | VW module address names (01 engine, ...) aren't shown: no source was readable on 2026-12-02 | Add from a cited list, or from the car's gateway list (KWP 1A 9F, used by VAG Blocks) |
| F9 | Info | Ram: researched 2026-12-02 (profile `ram-2500-2022`, docs/access-methods.md). Sourced but unverified on the truck: reads pass the gateway and actions are silently dropped; six module request ids; body modules answer on id - 0x280 (`modules --rx-offset`). Not found: the full module list (transmission, body, DEF), manufacturer identifiers for soot load or regen, the cable's pinout, 29-bit use, J1939 access, the platform code | First Ram session, reads only: `baseline --label ram`, `modules --uds11 740-76F --rx-offset=-280`, `modules --uds29 00-FF`, then the supported-PID list for the diesel PIDs |
| F27 | Medium | ADR-0026 scope, what is still not built: the board and home server side of the `O` line (truck_computer); real bus definitions for any car; maintenance procedures (no routine identifier known, F19); VW/Audi KWP output tests, basic settings, adaptation and coding (F17); a start sequence (the board's) | docs/capabilities.md, first table |
| F29 | Medium | The raw CAN link (ADR-0028) has only run against the simulated bus. Untested: SocketCAN on real hardware, the container reaching the interface (`--network host`, SELinux), bit rates per car, TP2.0 timing without the adapter | First run with a USB CAN interface or the board: `make can ARGS=info` on the Q7, then `modules --tp20 01-01` |
| F31 | Medium | No service counter's identifier or reset is known for any car. Ram: on Cummins trucks the oil life is in the engine computer (ECM): the dealer restores it with wiTECH, "Oil Life Restore" in the ECM's "Misc Functions" (Stellantis TSB 18-019-20, 2019 Ram 4500/5500, manufacturer, unverified on the 2500); no identifier or request bytes are known. Fuel filter life: not known. The cluster is expected at 742/4C2 (opendbc, unverified). A reset through the tool needs the bypass cable. A forum (4th gen) says enhanced engine identifiers answer only in a diagnostic session. Whether the dash reset (cluster menu, pedal procedure) exists on this truck: unverified, check the owner's manual | Ram, reads only: `sweep --tx 7E0 --extended --dids 0000-FFFF` (long), reset oil life from the dash, sweep again, `compare`; `profile add-service`; then `service --vehicle ram-2500-2022` |
| F30 | Low | The bus definitions format (ADR-0029) was decided before any real capture: no multiplexed signals, counters or checksums, no CAN FD, no C tables for bus signals. DBC import exists (ADR-0037, 2026-12-03); it skips multiplexed signals (73 in the Jetta's file, 86 in the Q5's) and 14 Jetta signals opendbc places beyond their message's length | Amend after the first captures; multiplexing first if a capture needs it |
| F28 | Medium | Nothing beyond the OBD-II port is known for any car: no bus capture exists, and whether normal traffic is visible at each car's port is unverified. Published definitions from opendbc exist for the Ram, the Jetta and the Q5 (ADR-0037), unverified on each | The truck_computer board's listen-only capture at each car; decode it with the car's `-opendbc` file and mark what matches; then the format ADR |
| F32 | Medium | Configuration backup and restore (ADR-0034) has only run on the simulator. Unverified on any car: which identifiers hold each car's configuration (no range is known; F180-F19F alone is identity), whether modules accept their old values back one by one (sessions, security access, values checked as a set), and the `1A 9A` answer on VW/Audi modules. KWP coding restore is not built (F17) | At each car, parked: `sweep` a module, then `backup --tx ID --dids RANGES` (VW/Audi: `backup --tp20 ADDR`) before any coding change; first restore on a module whose old value is known, with `--dry-run` first |
| F33 | Medium | DPF regeneration (ADR-0036): no start request is known for any car. Ram: the dealer tool's "forced stationary desoot" and AlfaOBD's "Particulate filter regeneration" exist (manufacturer bulletin, forum), the bytes are not published, and the gateway drops the start at the OBD port; the conditions on record are from a bulletin for 2010-2012 trucks; no driving regeneration found for a pickup. Jetta: the Ross-Tech procedures (Basic Settings 04, Adaptation 10, Security Access 16) without bytes; KWP or UDS engine computer unconfirmed (F17). Reading OBD PIDs between TP2.0 requests on one open channel has run on the simulator only | Ram, with the bypass cable: a `bus record` capture while AlfaOBD starts a regeneration, then the row's `start`/`stop`. Jetta: `modules --tp20 01-01`, `blocks --tp20 01 99 108`, then the Ross-Tech steps by hand with `send --tp20 01`. Check the Ram's PIDs 8B, 7C, 78 with `regen --vehicle ram-2500-2022 --watch` |
| F34 | Low | Offline file analysis (ADR-0042) has run on synthetic files only. The CVN algorithm and the ranges it covers are the maker's and not public: `fw info` tries the common CRC-32 (as is, byte-reversed, without the final XOR) over the whole image and the owner's `--range`s, so a match is unverified and no match proves nothing. No pattern found for Cummins calibration IDs (the car's own IDs are searched for instead). ODX handling follows the standard's element names, not a real VW/Audi file; FRF (encrypted) and SGO are named, not opened | With a first file of a car's own module (an RO-7 read, or one the owner has): `fw info --snapshot` against that car's `ecus --save`; record which method and range match, per make, in docs/vehicles.md with the source |
| F35 | Medium | Brake procedures (ADR-0040): no request is known for any car. Q5: the module at 53 and its basic settings groups (007 open, 006 close, 010 test) come from tool vendors and a third-party guide written for the B8 platform; one OBDeleven forum user reported other channels on a 2014 Q5; KWP2000 over TP2.0 is assumed; the KWP basic settings requests are F17. Ram: the ABS bleed and the ABS Initialization Routine are documented for the 3500 and 4500/5500 and on forums, none names the 2500; the requests are not published and the gateway drops them at the OBD port. Q7 (4L): pedal parking brake; no ABS bleed source found for it. The step runner has run on the simulator only | Q5, parked: `modules --tp20 53-53`, `module-functions --tp20 53`, then a `bus record` capture while VCDS or OBDeleven runs group 007 and 006, or the groups by hand with `send --tp20 53`. Ram, with the bypass cable: a capture of AlfaOBD's ABS bleed; then the rows' steps |
| F36 | Medium | The TDI swap into the Bronco II (ADR-0045): open questions. ECU variant: the bench ECU's Bosch type is unresolved (EDC17CP14 per sellers, EDC17C46 per Bosch under another part number), and the bulletin's UDS against the profile's KWP2000-over-TP2.0 row is unsettled. Bench pinout: no public pinout found; the owner's wiring diagram. Immobilizer: decided 2026-12-03, the ESP32 board replaces the VW one (ADR-0047); open: the request or file that turns the VW immobilizer off in this engine computer, and the home server's side (unlock: a phone over Bluetooth with the owner's Android key app, ADR-0047). Minimum CAN messages: which messages from the cluster, ABS, gateway and transmission the engine computer needs to run without faults, and which modules are coded out (RO-5, authorized for this project's ECUs). Nothing has been read from the bench yet | Read each ECU's label into docs/vehicles.md; build the bench harness from the wiring diagram; `visit --vehicle vw-jetta-tdi-2013` over it (docs/operations.md "Bench"); backups; the owner decides the immobilizer approach; then the CAN map and a first start |
| F37 | Medium | The programming runner and the backup store (ADR-0043) have run on the simulator only. Needed for a real module, none known yet (first target: the 2013 Jetta TDI engine computer, researched separately): its security access key algorithm and level, from a cited source, into `keys.py`; its flash files as raw images with their addresses (VW/Audi ship FRF containers, which are encrypted and not opened, ADR-0042), and the data format identifier (compressed or encrypted transfer); the erase record, pre-check and check routines and what their status bytes mean; maxNumberOfBlockLength and timing (erase and check times, P2*); whether it supports RequestUpload or ReadMemoryByAddress for a backup at all, and which ranges make a complete one; its identity identifiers before and after; how it behaves after an interrupted transfer (recovery). An ELM327 can't send the usual 4-byte address requests | Per module, from a cited source or a capture of the maker's tool: the facts above into docs/vehicles.md and a plan; a key algorithm in `keys.py` with its source and a test; then `fw read` on a bench ECU of that type before any `flash` |
| F38 | Medium | Ram remote start (2026-12-03): owners report enabling the factory remote start in the body computer's configuration (JScan/AlfaOBD), plus a programmed fob and a hood switch; the identifier and bit are not published, the body computer's address on this truck is unconfirmed, and whether it has the hood switch is unknown. 2026-12-04 on the truck (docs/vehicles.md readings log): the plain OBD port answers reads through the gateway, `620/504` answers 56 identifiers (backed up, `0100-014F` and `0200-0207`), and the port passes no bus traffic. Next, with a bypass: record a key start, then back up `620/504` before and after the change and compare (docs/operations.md). The owner's 12+8 cable needs the dash apart; a cable to the connector behind the headlight switch is being looked at |
| F39 | Medium | Q7 engine and transmission (2026-12-04): they answer only OBD-II broadcasts through the OBD port. Physical requests to 7E0 (even `01 00`) and TP2.0 setups at 01 and 02 get nothing, engine running or off, while 03 and 24 other modules answer. Identified by service 09 instead: engine calibration `03H906032DAQ3234` (the 03H906032 family public sources tie to Bosch MED9.1, unconfirmed for DA), transmission `4L0910156E`. Open: whether another tool (VCDS) reaches 01 on this car, and whether these two use the K-line (pin 7), which the tool does not speak (a new ADR) |
| F40 | Medium | The app (ADR-0051, Proposed): installed on the laptop 2026-12-24 (cage, the bundle, `install.sh`: boot entries for its 3 kernels, `obd2tool-serve.service` answers); not yet booted into the kiosk entry or run on a car. `make serve` used to publish the port, so serve saw requests from the Docker bridge and refused them; it uses the host network now. The phone apps do nothing yet. The relay (the phone as the Bluetooth bridge), the invited accounts and whose approvals govern an invited person's car each need an ADR. iOS needs a Mac with Xcode and BLE adapters | On the laptop: boot the "obd2tool kiosk" entry, run `dtc` on a car. Then the relay: ADR-0052 (Proposed), over the tailnet first (the owner, 2026-12-05); accounts when it goes over the internet |
| F41 | Medium | The phone relay (ADR-0052) has run only with a fake phone. The tailnet grant (`~/tailscale` ADR-0004) is committed but not applied (needs a Tailscale API token). Untested: a real ELM327 over Bluetooth through the phone, request timing over the phone and the tailnet (TP2.0 keep-alives, ADR-0038), the phone app in the background (Android may stop it) | Apply the grant; `make app-android`, install, pair, connect; `dtc` and `visit` on a car from the Scan tab; then a TP2.0 module read through the relay |
| F8 | Low | Identity snapshots and module backups (`backup`) hold the VIN and are only under `$OBD2TOOL_DATA_DIR`; there is no redaction for them, so they must never be copied into the repo | Redaction when one is first needed as a fixture |

## VW/Audi KWP2000 research (2026-12-02, updated 2026-12-03)

What public sources say about the KWP2000 requests VW/Audi TP2.0 modules use for changes. Nothing below is
built except the clear and the query; the 2026-12-03 rows are data that `send` names (ADR-0044). "One untested source" is TBK/vag-tool (`src/kwp2000.rs`), whose README says it was
not tested against a car.

| Operation | Found | Good enough to build |
|---|---|---|
| Clear codes | `14 FF 00` -> `54 FF 00` (emulator source, and the untested source) | Yes: built (ADR-0012) |
| Supported functions query | `31 B8 00 00` -> `71 B8` + a list (0101 basic settings, 0102 and 0107 output tests, 0104/0105 coding, ...); emulator source | Built 2026-12-02: `module-functions` (ADR-0016) |
| Short coding, read | Inside the `1A 9B` answer: a coding type byte, then the coding and workshop bytes; two sources disagree on field widths | Read it from the Q7 and compare |
| Coding, write | `3B 9A` + workshop bytes + software version + coding; one untested source, which says the workshop bytes are a guess. 2026-12-03: kw1281test gives `3B 9A` + 6-byte workshop code + software version (4 ASCII) + `03` + 3-byte coding, from the `1A 9B` answer | Recorded, unverified (ADR-0044) |
| Long coding | `1A 9A` exists; layout not found | No |
| Adaptation | `31 BA` open, `31 B9` run, `32 B8` close as constants only; read, test and save layouts not found. 2026-12-03: kw1281test gives the whole sequence with selector `01 03` (enter, select channel, read, test, save with a workshop code, exit) | Recorded, unverified (ADR-0044) |
| Basic settings | `31 BA 00 group`, `31 B9 00 group`, `32 B8 00 group`; one untested source. 2026-12-03: kw1281test starts with `31 B8 00 group`, polls `31 BA 00 group`, stops `32 B8 00 group` | Recorded, unverified (ADR-0044) |
| Output tests | Not found (probably routine `31 B8` + number, not service `30`). 2026-12-03: kw1281test uses selector `01 02`: `31 B8`, `31 B9`, `31 BA`, `32 B8` | Recorded, unverified (ADR-0044) |
| Login | `27 03` seed, `27 04` key; one untested source. 2026-12-03: kw1281test (key = seed + login code, 32-bit) and OpenHaldex-C6 (TP2.0, another key algorithm) | Recorded, unverified (ADR-0044) |
| Service reset | Ross-Tech (ross-tech.com/vag-com/cars/audi_sri.html): module 17, adaptation channel 02 to 0; "for 2009+" a different, guided reset; no Q7 channels found | No: needs adaptation first, and the Q7's channels |
| 2009 Q7: KWP2000 or UDS per module | Not found | Read it from the car (`modules`) |

## Next steps
00. **2026-12-05, first: the owner's 2019 XC90 T5** (check engine light, rough idle or misfire, power loss,
    hard starts). Generic OBD-II first: `dtc`, `obd-tests` (misfire counts per cylinder, catalyst),
    `live` at idle, `ecus --save`. Then Volvo's own: `modules --volvo --save`, `module-dtc --tx 1DD01630`
    (ADR-0050; whether the vLinker takes `ATTP`/`ATCP` is checked then). Results in docs/vehicles.md.
0. **The Q7 comes first for engine computer work** (the owner, 2026-12-04: "I won't be able to get to the
   Jetta for a while we'll get as much as we can from this, first"). Next visit: `git pull` and the local
   Q7 findings (25 TP2.0 modules, engine 7E0) onto the laptop; `visit --vehicle audi-q7-2009 --sweep`;
   which protocol the engine computer speaks (it answered no TP2.0 setup at 01 on 2026-12-03: UDS reads
   at 7E0, TP2.0 01 again: `probe --tx 7E0 --tp20 01 --save`, ADR-0049); its identification (part number,
   software, hardware) for the tuning work, now F39; `dtc` after the catalyst monitor reruns (the since-cleared
   counters).
1. Adapter arrives (2026-12-03): F2, F4.
2. On the Q7 with the owner, parked: engine off, then idling (docs/operations.md):
   `make run ARGS="--record /data/q7-baseline.json baseline --label q7"`, then `--tp20 01-7F`. Record a session,
   commit it VIN-redacted as the first real fixture. Fill in docs/vehicles.md.
3. At each car also run `ecus --save` and `modules --save` (identity
   baseline before any future change). Q7: `modules --tp20 01-7F`.
3b. Q7, first sweep: `module-dtc --tp20 01` before and after `sweep --tp20 01`, with `--record`; note the
    result in docs/vehicles.md.
3a. Q7: `module-functions --tp20 ADDR` on each module found; record the raw answers in docs/vehicles.md.
4. First `clear-codes` on a car (F15).
5. Coding and adaptations, then active tests and service resets (F17). Programming: the runner is built
   (ADR-0043); next the first real module's facts (F37).
6. The app (ADR-0051): the owner picked Flutter for Linux, Android and iOS, the laptop first (2026-12-05).
   Install the kiosk on the laptop (F40); then the relay over the tailnet, then invited accounts and the
   internet, each with its ADR first.
6a. Ram: find the service counters (F31).
6b. Q5 and Ram: the brake procedures' requests (F35).
7. CAN interface or the board's transceiver arrives: F29 (`make can ARGS=info`), then a listen-only
   `bus record` at each car's OBD port (F28: is normal traffic visible there?).
7a. Bronco II, key on (it needn't start): KOEO and memory codes with a jumper and an analog voltmeter
    (`make eec4 ARGS=howto`), decode with `make eec4 ARGS="decode KOEO ..."`; time the gaps once.
7b. TDI swap (ADR-0045, F36): read the bench ECUs' labels; bench harness from the owner's wiring diagram;
    `visit --vehicle vw-jetta-tdi-2013` on the bench; backups; the immobilizer: the ESP32 board replaces the VW one (ADR-0047); turning the VW one off is tried on a spare after its backup.
8. In truck_computer: take the generated header (F6) and write `O` lines; the logger and dashboard read them.
