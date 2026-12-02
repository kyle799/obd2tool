# Status (2026-12-02)

## Works
- Library and CLI: `info`, `ecus`, `pids`, `live`, `dtc`, `log`, `ports`, with `--replay` and `--record`.
- Manufacturer reads (2026-12-02, ADR-0008): `modules` (UDS discovery on 7E0-7E7, or `--uds11 RANGE`,
  `--uds29 RANGE`, `--tp20 RANGE`; reads the standard identification identifiers), `module-dtc` (UDS 19 02,
  or KWP 18 over TP2.0), `did`. Tested against the simulator (`sim.py`) only.
- `ATM0` before `ATSP0`: the protocol search no longer saves to the adapter's EEPROM.
- `compare OLD NEW` (2026-12-02): offline diff of two snapshots (reflash, module replaced, VIN changed; the
  VIN itself is never printed). `ecus` flags an ECU whose VIN disagrees with the others (provenance).
- `ecus` (2026-12-02): every ECU answering services 01/09, with its name (09 0A), calibration IDs (09 04)
  and CVNs (09 06); `--save` writes a snapshot under `$OBD2TOOL_DATA_DIR/snapshots`.
- Plan format (2026-12-02, ADR-0009 proposed): `plan.py` validates a plan, computes its SHA-256 and checks a
  confirmation against plan, target identity, session and age; `plan FILE` shows one. Offline only; no
  capability is registered, so no plan validates outside the tests. No guard or runner exists.
- Read-only guard with tests; VIN redaction with tests.
- 208 tests pass in the container (`make test`) against a **synthetic** CAN 11-bit session.

## Not done
- Nothing has run on a car or on the real adapter (arrives 2026-12-03).

## Findings

| # | Severity | Finding | Next step |
|---|---|---|---|
| F1 | Medium | Only CAN protocols (ELM327 6-9) are handled. Fine if every OBD-II car here is CAN, which is unverified | Check each car with `info`; add K-line/J1850 only if one needs it |
| F2 | Medium | The adapter's USB chip, device node and baud rate are unknown | First plug-in: `dmesg`, `make ports`, `make run ARGS=info`; record here |
| F3 | Low | Bit-field PIDs (01 monitor status beyond MIL/count, 03 fuel system) show raw hex; service 06 is allowed but not decoded | Extend the data format (new ADR) when needed |
| F4 | Low | `make run` device access from the container (group, SELinux) untested on this host | Test with the adapter |
| F5 | Info | Manufacturer module diagnostics (Audi/VW KWP2000-over-TP2.0, UDS; Ram behind its gateway) not started; needs addressing commands that ADR-0002 doesn't allow yet | Propose an ADR after the generic OBD-II run on the Q7 |
| F6 | Info | No C table generator for the ESP32 yet (ADR-0004) | When truck_computer needs it |
| F7 | Info | ADR-0008 (module read services and adapter commands) is Proposed; the code is in place and tested on the simulator | Owner accepts before `modules`, `module-dtc` or `did` run on a car |
| F13 | Info | ADR-0009 (plan format) is Proposed; `plan.py` is built and tested offline | Owner accepts or changes it before the guard and runner are designed |
| F14 | Low | ADR-0007's file says Proposed (the owner's edit, commit 5a9f525); the ADR index and README say Accepted, CLAUDE.md and security.md say proposed | Owner says which; the docs are then made to agree |
| F10 | Medium | VAG Blocks starts a KWP session (`10 89`) before reading identification; obd2tool doesn't (RO-3). Modules that need it will refuse `1A 9B`, and `modules --tp20` reports that | Try on the Q7; if modules refuse, the owner decides whether `10 89` is allowed |
| F11 | Medium | TP2.0 through an ELM327 depends on the adapter's timing (ATST, 100 ms default here); untested on hardware. Waiting answers are polled with channel tests (A3) | First run on the Q7: `modules --tp20 01-01`, then wider |
| F12 | Low | VW module address names (01 engine, ...) aren't shown: no source was readable on 2026-12-02 | Add from a cited list, or from the car's gateway list (KWP 1A 9F, used by VAG Blocks) |
| F9 | Info | Ram gateway facts (which reads pass it, cable fitment, whether the vLinker works through the cable) are all unverified | First Ram session, reads only (docs/access-methods.md) |
| F8 | Low | Identity snapshots and future backups hold the VIN and are only under `$OBD2TOOL_DATA_DIR`; there is no redaction for them, so they must never be copied into the repo | Redaction when one is first needed as a fixture |

## Next steps
1. Adapter arrives (2026-12-03): F2, F4.
2. On the Q7 with the owner, parked: engine off, then idling (docs/operations.md). Record a session,
   commit it VIN-redacted as the first real fixture. Fill in docs/vehicles.md.
3. At each car also run `ecus --save` and, once ADR-0008 is accepted, `modules --save` (identity
   baseline before any future change). Q7: `modules --tp20 01-7F`.
4. Owner accepts ADR-0008 (F7); F10 after the first TP2.0 run.
5. Owner reads ADR-0009 (F13) and settles ADR-0007's status (F14); then the guard and runner ADR.
6. Later, asked of the owner: the app's platform (Android phone or laptop).
