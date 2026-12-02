# Status (2026-12-02)

## Works
- Library and CLI: `info`, `ecus`, `pids`, `live`, `dtc`, `log`, `ports`, with `--replay` and `--record`.
- `compare OLD NEW` (2026-12-02): offline diff of two snapshots (reflash, module replaced, VIN changed; the
  VIN itself is never printed). `ecus` flags an ECU whose VIN disagrees with the others (provenance).
- `ecus` (2026-12-02): every ECU answering services 01/09, with its name (09 0A), calibration IDs (09 04)
  and CVNs (09 06); `--save` writes a snapshot under `$OBD2TOOL_DATA_DIR/snapshots`.
- Read-only guard with tests; VIN redaction with tests.
- 93 tests pass in the container (`make test`) against a **synthetic** CAN 11-bit session.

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
| F7 | Info | ADR-0007 (modular diagnostic and programming architecture) is Proposed, fourth revision 2026-12-02: approval levels (architecture authorizes no physical operation), sources of each restriction (law, project policy, agent restriction), X1 vs regulatory review, authoritative mileage from evidence and provenance, capability states and gates, general-purpose infrastructure apart from vehicle code. The owner asked not to accept it yet | Owner reviews the revised provisions |
| F9 | Info | Ram gateway facts (which reads pass it, cable fitment, whether the vLinker works through the cable) are all unverified | First Ram session, reads only (docs/access-methods.md) |
| F8 | Low | Identity snapshots and future backups hold the VIN and are only under `$OBD2TOOL_DATA_DIR`; there is no redaction for them, so they must never be copied into the repo | Redaction when one is first needed as a fixture |

## Next steps
1. Adapter arrives (2026-12-03): F2, F4.
2. On the Q7 with the owner, parked: engine off, then idling (docs/operations.md). Record a session,
   commit it VIN-redacted as the first real fixture. Fill in docs/vehicles.md.
3. At each car also run `ecus --save` (identity baseline before any future change).
4. Owner decides ADR-0007 (F7); then roadmap phase 3 (manufacturer reads) needs its own ADR.
5. Later, asked of the owner: the app's platform (Android phone or laptop).
