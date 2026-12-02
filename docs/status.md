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
- Plan format (2026-12-02, ADR-0009 proposed): `plan.py` validates a plan, computes its SHA-256 and checks a
  confirmation against plan, target identity, session and age; `plan FILE` shows one. For programming (W2)
  only; no W2 capability is registered and no runner exists.
- The guard (reads and granted changes) with tests; VIN redaction with tests.
- 278 tests pass in the container (`make test`) against a **synthetic** CAN 11-bit session.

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
| F13 | Info | ADR-0009 (plan format, now W2 only) is Proposed; `plan.py` is built and tested offline | Owner accepts or changes it before the W2 runner is designed |
| F15 | Medium | `clear-codes` has only run on the simulator. The KWP2000 form (`14 FF 00`) is from ISO 14230-3, not from a car | First use on the Q7: one module with `--tp20`, then check with `module-dtc` |
| F16 | Low | The run log of an OBD clear holds the codes but not the freeze frame values | Add them to the saved state |
| F17 | Info | Still to build of the owner's list (2026-12-02): service resets, and the VW/Audi KWP side of coding, adaptations and output tests. Each needs an ADR, and requests from the car or a cited source | Find a citable source for the VW KWP requests (coding, adaptation, output tests, service reset) |
| F19 | Medium | `io-control` and `routine` have only run on the simulator; no output or routine identifier is known for any car, and whether a module releases an output by itself when the link drops is unverified | Identifiers from the car or a cited source into docs/vehicles.md; first test on something harmless (a lamp, a fan) |
| F18 | Medium | `write-did` has only run on the simulator, and no identifier's meaning is known for any of the cars | First use: read identifiers with `did`, record their meaning and source in docs/vehicles.md, then write |
| F10 | Low | Decided (ADR-0010): a module that refuses a read gets KWP `10 89` and one retry. Whether the Q7's modules need it is unverified | See on the Q7 |
| F11 | Medium | TP2.0 through an ELM327 depends on the adapter's timing (ATST, 100 ms default here); untested on hardware. Waiting answers are polled with channel tests (A3) | First run on the Q7: `modules --tp20 01-01`, then wider |
| F12 | Low | VW module address names (01 engine, ...) aren't shown: no source was readable on 2026-12-02 | Add from a cited list, or from the car's gateway list (KWP 1A 9F, used by VAG Blocks) |
| F9 | Info | Ram gateway facts (which reads pass it, cable fitment, whether the vLinker works through the cable) are all unverified | First Ram session, reads only (docs/access-methods.md) |
| F8 | Low | Identity snapshots and future backups hold the VIN and are only under `$OBD2TOOL_DATA_DIR`; there is no redaction for them, so they must never be copied into the repo | Redaction when one is first needed as a fixture |

## Next steps
1. Adapter arrives (2026-12-03): F2, F4.
2. On the Q7 with the owner, parked: engine off, then idling (docs/operations.md). Record a session,
   commit it VIN-redacted as the first real fixture. Fill in docs/vehicles.md.
3. At each car also run `ecus --save` and `modules --save` (identity
   baseline before any future change). Q7: `modules --tp20 01-7F`.
4. First `clear-codes` on a car (F15).
5. Coding and adaptations, then active tests and service resets (F17). ADR-0009 (F13) when programming is
   near.
6. Later, asked of the owner: the app's platform (Android phone or laptop).
