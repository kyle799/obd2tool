# Architecture

## Layers (ADR-0004)

| Layer | Files | Knows about |
|---|---|---|
| CLI | `cli.py` | Commands, output, the log file |
| Decoding | `obd.py`, `pids.py`, `data/*.toml` | SAE J1979 services and scaling; nothing about adapters |
| Guard | `safety.py` | Which reads and adapter commands may be sent (ADR-0002), and which requests each write capability may send under a grant (ADR-0011) |
| Approval and changes | `approvals.py`, `writes.py` | The owner's session approvals; parked check, save, change, read back, run log. `writes.check_regen_vehicle`: the one exception to the moving rule, a driving regeneration (ADR-0036) |
| Procedures from the profile | `regen.py`, `procedure.py` | DPF regeneration as a profile's `[[regen]]` row says: readings, conditions, start and stop under the covering capability (ADR-0036). `procedure.py`: maintenance procedures as a profile's `[[procedure]]` row says: ordered steps with waits and Enter pauses, under the covering capability (ADR-0040) |
| Link | `link.py`, `elm327.py`, `canlink.py`, `isotp.py` | How a request becomes frames and frames become one message per ECU. Two links: the ELM327 adapter, and a raw CAN bus with the tool's own ISO-TP (ADR-0028) |
| CAN bus | `canbus.py` | Frames to and from SocketCAN or the simulated bus; nothing about what they mean |
| Bus traffic | `buscap.py`, `busmsg.py`, `busdeps.py`, `data/bus/*.toml` | Captures of normal traffic, and what messages, commands and start conditions mean (ADR-0029); who sends and reads each message and what a module loses without others (ADR-0046). Receives and decodes; never sends |
| Firmware tables and telemetry | `cgen.py`, `telemetry.py` | The PID tables as a C header; OBD readings as lines of the truck_computer log (ADR-0027) |
| Transport | `transport/` | Moving text lines to and from the adapter |

Module reads (ADR-0008): `ObdLink.uds(target, payload)` sends one UDS request to one module (physical
addressing: `ATSH` request id, `ATCRA` answer id, flow control from the request id with `ATFCSH`/`ATFCSD`/
`ATFCSM1`); `uds_scan` accepts any answer matching a pattern, for discovery. VW TP2.0 (`tp20.py`) uses raw
frames (`ATCAF0`) through `Elm327Link._raw_frames`, which only tp20.py calls. Settings are sent only when they
change and put back to the OBD-II defaults before the next broadcast request. A `Tp20` channel recovers by
itself (ADR-0038): setup retries, a read's block sent again without an ACK, a new channel and the read
sent again once after lost frames or a closed channel; never a change. Its `tp20.Report` (on the link)
counts what that took; `cli.Session.close` prints it, logs it and adds it to the recording.

The raw CAN link (ADR-0028): `CanLink` implements the same private methods on a `CanBus`. It pads requests
to 8 bytes, answers a first frame with flow control `30 00 00` on the physical id, waits for the module's
flow control before the rest of a long request, extends the wait on "response pending" (7F xx 78) and
drops frames left over from before a request. `canlink.py` is the only file that sends on a bus
(`tests/test_safety.py`).

`ObdLink.query(service, data)` is the only way decoding reaches a car. It checks the guard, then the link
sends the request and returns `{can_id: message}` for every ECU that answered.

## The ELM327 session

Start-up (in `Elm327Link.__init__`): `ATZ` (reset; the reply carries the version), `ATE0` (no echo), `ATL0`,
`ATS1` (spaces), `ATH1` (headers: show which ECU sent each frame), `ATM0` (memory off: nothing saved to the
adapter), `ATSP0` (find the protocol automatically).

The first OBD request (`0100`) makes the adapter search for the protocol; `ATDPN` then reports it. Protocols
6-9 (ISO 15765-4 CAN) are handled; the others raise `NotSupportedYet` (status F1).

Each answer line is one CAN frame: `7E8 06 41 0C 1A F8 00 00 00` (11-bit id) or
`18 DA F1 10 06 41 ...` (29-bit id). `isotp.reassemble` groups frames by id and rebuilds each message from
the single/first/consecutive frame bytes, dropping padding. `NO DATA` means no ECU answered; other error
lines raise `LinkError`.

## Services used

| Command | Requests | Notes |
|---|---|---|
| `info` | `ATI`/`AT@1`/`ATRV`/`ATDPN`, `09 02` | VIN per ECU |
| `pids` | `01 00/20/40...`, `09 00` | Follows the "next range supported" bit |
| `live`, `log` | `01 xx` per chosen PID | Default PIDs: rpm, speed, coolant, load, module voltage, if supported |
| `dtc` | `01 01`, `03`, `07`, `0A`, `02 00 00`, `02 xx 00` | MIL and count; stored, pending, permanent; freeze frame 0 |
| `ecus` | `01 00/20...`, `09 00`, then `09 02/04/06/0A` if any ECU supports them | Name, calibration IDs (16 bytes each), CVNs (4 bytes each); the count byte after `49 xx` is honoured |

## Planned layers (ADR-0007)

Built: UDS and KWP2000 read clients, the simulator (`sim.py`), discovery. Also built: the provenance register (`provenance.py`, ADR-0018) and
vehicle profiles (`profiles.py`, `data/vehicles/*.toml`, ADR-0019; every row has `source` and `verified`, and
profiles only describe: what may be sent is decided in `safety.py`). Programming (W2, ADR-0043): `flash.py`
runs a confirmed format 2 plan (`plan.py`, ADR-0009) through the link's guard under the `programming`
capability, with key algorithms from `keys.py`, and keeps firmware backups (`fw read`) in
`firmware/backups/`; built on the simulator's made-up bootloader (`sim.Bootloader`). Still to come:
manufacturer modules (`makes/*`). Everyday changes (W1) don't use plans (ADR-0011): `clear-codes` is built; see docs/capabilities.md and docs/roadmap.md.

## Parameter data format

See ADR-0004, ADR-0017 and the header of `data/sae_j1979_service01.toml`. Value = big-endian unsigned
integer of `bytes` bytes from `start`, times `scale`, plus `offset`. `kind = "raw"` shows hex.

`kind = "bits"` (ADR-0017) splits the same integer into fields instead: the entry names `layouts`, each
`[layout.NAME]` lists `fields`, and bit 0 is the least significant bit.

| Field key | Meaning |
|---|---|
| `name`, `description` | Id within the PID; text for people |
| `bit`, `width` | `(raw >> bit) & ((1 << width) - 1)`; `width` defaults to 1 |
| `enum` | Name of an `[enum.NAME]` table, number = text; an unlisted number is shown as the number |
| `present_bit` | The field exists only when this bit is 1 |
| `when_bit`, `when_value` | The field applies only when that bit equals `when_value` (default 1) |

PID 01, 41 (readiness monitors) and 03 (fuel system status) use it. `obd.readiness()` takes the fields with
`enum = "monitor"` as the monitors that `dtc` and `clear-codes` print.

Multi-field PIDs (ADR-0023): the diesel and aftertreatment PIDs answer with a flag byte A and a fixed set
of values. Each value is its own entry with the same `pid` and its own `start`. Three keys on an entry:

| Entry key | Meaning |
|---|---|
| `present_bit` | Bit 0-7 of byte A. 0: the value decodes to `not supported`, its bytes are not looked at |
| `no_data_bit` | Bit 0-7 of byte A. 1: the sensor has no result now, the value decodes to `no data` |
| `signed` | `linear` only: the bytes are a two's complement integer |

`Catalog.select("78")` gives every entry of a hex PID; `lookup` still gives the first.

### Service 06 test results (ADR-0035)

`data/sae_j1979_service06.toml`, loaded by `monitors.py`; not part of the C tables. An answer on CAN is `46`
and then 9-byte records, `MID TID UASID VALUE(2) MIN(2) MAX(2)`, the MID repeated in each. A test passes
when MIN <= VALUE <= MAX, compared as integers (two's complement when the UASID is signed). `06 00`, `06 20`,
... are the supported-MID bitmaps (`obd.supported`).

| Row | Keys |
|---|---|
| `mid` | `id` (not a multiple of 0x20), `name`, `description`, `sources` (at least two) |
| `tid` | The standardized TIDs 01-0C, same keys. Other TIDs are shown by number |
| `uasid` | `id`, `kind`, `description`, `sources`; `linear`: `scale` (> 0), `offset`, `unit`, `signed`, `decimals`, needs two sources; `boolean`: 0 false, 1 true; `raw`: one source or sources that disagree, shown as hex with its `note`, `signed` still used for pass/fail |
| `[source.KEY]` | `what`, `where`, `license`; every row's `sources` names these keys |

A UASID not in the file is shown raw with pass/fail `?`. The loader refuses missing keys, unknown keys,
kinds or sources, duplicates, bitmap MIDs, a decoded row with one source, a raw row without `note` and
scaling keys on a row that is not linear.

### VW/Audi KWP2000 requests (ADR-0044)

`data/vag_kwp2000_requests.toml`, loaded by `vagkwp.py`; not part of the C tables, nothing is sent from it.
`[[request]]` rows (function, step, request and answer templates of hex bytes and `{placeholders}`, does,
sources, rating, verified, note), `[placeholder.*]` (bytes, meaning), `[[kw1281]]` (the older protocol's
block titles, a note) and `[source.*]`. `safety.describe` names a KWP request that fits a row; the guard
does not read the file.

### Ford EEC-IV self-test codes (ADR-0041)

`data/ford_eec4_codes.toml`, loaded by `eec4.py`; not part of the C tables, nothing is sent.

| Row | Keys |
|---|---|
| `[vehicle]` | `name`, `engine`, `code_format`, each fact with `*_sources` and `*_note` |
| `[[code]]` | `code` (10-99), `role` (`code`, `pass`, `separator`; one pass, one separator), `meaning`, `tests` (`KOEO`, `KOER`, `memory`), `sources`, `status` (`agree`: two source groups; `single`, `differ`: with `note`), `applies`, `ford_steps` |
| `[timing]` | `pulse_s` < `digit_gap_s` < `code_gap_s` < `separator_gap_s`, each with `*_sources`, `*_note` |
| `[[engine_id]]` | `cylinders`, `pulses` (KOER), `sources`, `note` |
| `[[howto]]` | `topic` (connector, trigger, reader, koeo, koer, erase), `text`, `sources`, `note` |
| `[source.KEY]` | `what`, `where`, `group` (pages of one site are one group), `license`, `read` |

## Transcripts (ADR-0006)

`{"description", "source", "exchanges": [{"cmd", "lines"}]}`. The fake replays each command's answers in
order, repeating the last. `--record` writes this format with the VIN redacted.
