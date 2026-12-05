# Architecture Decision Records

One file per decision, numbered `NNNN-short-slug.md`. A new decision is a new file; one that changes an
earlier decision says so on the earlier ADR's **Status** line (Superseded by, Amended by). The owner can
have any ADR edited (ADR-0033).

Decisions are talked through with the owner, written as **Proposed**, and marked **Accepted** once the owner
agrees.

Template:

```
# ADR-NNNN: Title
Date: YYYY-MM-DD   Status: Proposed | Accepted (the owner, YYYY-MM-DD) | Superseded by ADR-NNNN

## Context
## Options considered      (optional)
## Decision
## Consequences
```

| ADR | Title | Status |
|---|---|---|
| [0001](0001-python-library-and-cli.md) | A Python library plus a CLI, MIT licensed, run in a container | Accepted |
| [0002](0002-read-only-by-default.md) | Read-only by default, enforced by allowlists | Accepted; amended by ADR-0007, ADR-0011 and ADR-0031 |
| [0003](0003-own-elm327-layer.md) | Our own ELM327 layer; python-OBD as a reference only | Accepted |
| [0004](0004-layers-and-data-definitions.md) | Transport, link and decoding layers; parameter definitions as TOML data | Accepted; amended by ADR-0017, ADR-0023 and ADR-0026 (raw CAN link and C tables are planned work) |
| [0005](0005-open-source-survey.md) | Open-source projects: what we use, with their licenses | Accepted |
| [0006](0006-tests-replay-redacted-transcripts.md) | Tests replay ELM327 transcripts; fixtures are synthetic or VIN-redacted | Accepted |
| [0007](0007-diagnostic-and-programming-architecture.md) | A modular diagnostic and programming architecture; reads by default, each write only with the owner's approval of the exact change | Accepted; amended by ADR-0010, ADR-0011 and ADR-0026 (scope), ADR-0031, ADR-0043 (programming runner) |
| [0008](0008-manufacturer-reads.md) | Manufacturer reads: UDS and VW TP2.0/KWP2000 services and the adapter commands they need | Accepted; amended by ADR-0010 |
| [0009](0009-plan-format.md) | Plan format: canonical JSON, a SHA-256 digest, and a confirmation bound to plan, target and session (W2 only since ADR-0011) | Accepted (the owner, 2026-12-03); amended by ADR-0043 (format 2) |
| [0010](0010-diagnostic-sessions-as-reads.md) | Starting a standard or extended diagnostic session is part of a read | Accepted |
| [0011](0011-session-approval.md) | Everyday changes are approved once per session; hashed plans are for programming only | Accepted; amended by ADR-0013, ADR-0031, ADR-0036 (driving regeneration while moving) and ADR-0043 (security access in programming plans) |
| [0012](0012-clear-codes.md) | Clearing trouble codes (RO-1), the first registered capability | Accepted |
| [0013](0013-relayed-approval.md) | The owner can give a session approval through an agent | Accepted |
| [0014](0014-coding-write-did.md) | Coding, first part: writing one UDS data identifier (RO-4) | Accepted |
| [0015](0015-active-tests.md) | Active tests (RO-2): UDS output control and routines | Accepted |
| [0016](0016-kwp-supported-functions-query.md) | VW/Audi KWP2000 supported-functions query (31 B8 00 00) is a read | Accepted |
| [0017](0017-bit-fields-in-parameter-data.md) | Bit fields in the parameter data format | Accepted; amended by ADR-0023 |
| [0018](0018-provenance-register.md) | The local provenance register | Accepted |
| [0019](0019-vehicle-profiles.md) | Vehicle profiles: one TOML file per vehicle, every row with its source | Accepted; amended by ADR-0022 and ADR-0039 |
| [0020](0020-vag-measuring-block-formulas.md) | VW/Audi measuring block formulas as data, from public sources | Accepted |
| [0021](0021-discovery-sweeps.md) | Discovery sweeps: everything one module answers, in one saved file | Accepted |
| [0022](0022-local-profile-overlay-and-block-field-names.md) | Findings go to a local file first, laid over the profile; names for measuring block fields | Accepted; amends ADR-0019 |
| [0023](0023-supported-field-flags-for-multi-field-pids.md) | Supported-field flags for multi-field PIDs; the diesel and aftertreatment PIDs | Accepted |
| [0024](0024-variable-frame-length-for-tp20.md) | Variable frame length (ATV1) and adapter timing for VW TP2.0 | Accepted |
| [0025](0025-uds-reads-inside-tp20.md) | UDS reads inside a VW TP2.0 channel | Accepted; amended by ADR-0031 |
| [0026](0026-whole-vehicle-scope.md) | The whole vehicle platform is in scope here: everything through the OBD-II port first, data and tests for what the truck_computer board will reach | Accepted; amended by ADR-0029 (bus format decided before the first capture) |
| [0027](0027-c-tables-and-telemetry-lines.md) | Generated C tables for firmware, and OBD readings as `O` lines of the truck_computer log | Accepted |
| [0028](0028-raw-can-link.md) | A raw CAN link next to the ELM327 one | Accepted |
| [0029](0029-bus-captures-messages-and-start-conditions.md) | Bus captures, bus message definitions and start conditions | Accepted; amended by ADR-0037 (DBC import) and ADR-0046 (senders and receivers) |
| [0030](0030-service-intervals.md) | Service intervals: counters named in the vehicle profile, read with `service`, reset the way the row says | Accepted; amended by ADR-0031 (`--value`) |
| [0031](0031-guards-prevent-accidents.md) | The guards prevent accidents, they do not limit the owner: `send` and the `raw` approval | Accepted; amended by ADR-0032 (adapter commands) and ADR-0036 (driving regeneration while moving) |
| [0032](0032-owner-adapter-commands.md) | The owner's own ELM327 adapter commands (`send --at`) under the `raw` approval | Accepted |
| [0033](0033-no-never-list.md) | The project docs carry no "Never" list; accepted ADRs are edited when the owner asks | Accepted |
| [0034](0034-configuration-backup-and-restore.md) | Module configuration backup and restore: `backup`, `backup compare`, `restore` (UDS) through the `write-did` path | Accepted |
| [0035](0035-service-06-test-results.md) | Service 06 test results: names and unit and scaling ids as data, PASS/FAIL against the limits | Accepted |
| [0036](0036-dpf-regeneration.md) | DPF regeneration: `[[regen]]` rows in the vehicle profile, the `regen` command, and one exception to the moving rule (a driving row) | Accepted; amends ADR-0011 and ADR-0031 |
| [0037](0037-bus-definitions-from-opendbc.md) | Bus message definitions imported from opendbc, unverified: `bus import-dbc` | Accepted; amends ADR-0029; amended by ADR-0046 |
| [0038](0038-tp20-recovery.md) | VW TP2.0 recovery: setup retries, retransmission, reopening for reads (never changes), a report of what it took | Accepted |
| [0039](0039-car-visit.md) | One-command car visit: `visit --vehicle NAME` runs the profile's read-only baseline into one dated folder with a summary and what changed | Accepted; amends ADR-0019 (`sweep`, `backup_dids` on `[[module]]`) |
| [0040](0040-maintenance-procedures.md) | Stationary maintenance procedures: `[[procedure]]` rows in the vehicle profile and the `procedure` command | Accepted |
| [0041](0041-ford-eec4-self-test.md) | Ford EEC-IV self-test codes for the Bronco II: a code table as data (a new data file format), `eec4` decode, codes, howto | Accepted |
| [0042](0042-offline-firmware-analysis.md) | Offline firmware and calibration file analysis: `fw info`, `fw compare`, `fw convert` | Accepted |
| [0043](0043-programming-runner.md) | The UDS programming runner (`flash`), the firmware backup store (`fw read`) and plan format 2 | Accepted (the owner, 2026-12-03); amends ADR-0007, ADR-0009 and ADR-0011 |
| [0044](0044-vag-kwp-requests.md) | VW/Audi KWP2000 login, basic settings, adaptation, coding and output test requests as data, unverified (a new data file format); `send` names them | Accepted |
| [0045](0045-tdi-swap-into-bronco-ii.md) | The 2013 Jetta's 2.0 TDI (CJAA per a VW bulletin; confirm on the bench) and its engine computer go into the 1987 Bronco II; engine and ECU on a bench with spare ECUs; the bench ECU is the first target for backup reads, flashing (the programming runner) and coding out modules the Bronco won't have (RO-5 authorized for this project's ECUs); RO-9's project ADR; RO-10 applies; findings about this ECU published in the repo under the vehicle-facts and licence rules | Accepted; immobilizer: ADR-0047 |
| [0046](0046-bus-senders-and-receivers.md) | Senders and receivers in bus definitions (`sender`, `sender_inferred`, `receivers`), `bus deps` (what a module loses when others are gone), a made-up engine ECU on the simulated bus | Accepted; amends ADR-0029 and ADR-0037 |
| [0047](0047-esp32-immobilizer.md) | The Bronco II's immobilizer is the owner's own on the ESP32 board (start relays, unlock, remote lock, tracking); the VW immobilizer is turned off in the swap's engine computer, on a spare first | Accepted |
| [0048](0048-bus-record-through-the-adapter.md) | `bus record --elm`: recording the bus through the ELM327's silent monitor mode (`ATCSM1`, `ATMA` on the adapter read list), restarted after a buffer overflow | Accepted |
| [0049](0049-kwp2000-on-plain-isotp.md) | KWP2000 on plain ISO-TP (`--kwp-tx` on `module-dtc`, `blocks`, `module-functions`) and `probe`: how one module talks, identification reads only | Accepted |
| [0050](0050-volvo-29-bit-addressing.md) | Volvo's 29-bit module addressing through the ELM327 (`ATCP`, 3-byte `ATSH`, `ATTP6`-`9` on the adapter read list) and `modules --volvo` | Accepted |
| [0051](0051-apps-and-local-api.md) | The obd2tool app (Flutter, Linux first), its local API `obd2tool serve` (the tool's own read commands, local only), and a kiosk boot entry on the laptop; phone bridge and invited accounts are later ADRs | Proposed |
| [0052](0052-phone-relay-over-the-tailnet.md) | The phone as the adapter's Bluetooth bridge: `obd2tool relay` on the workstation's tailnet address, the tool on `--port socket://`, the scan API over the tailnet; one tailnet grant (the owner's devices, two ports) | Proposed |
