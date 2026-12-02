# Status (2026-12-02)

## Works
- Library and CLI: `info`, `pids`, `live`, `dtc`, `log`, `ports`, with `--replay` and `--record`.
- Read-only guard with tests; VIN redaction with tests.
- 80 tests pass in the container (`make test`) against a **synthetic** CAN 11-bit session.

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
| F7 | Info | ADRs 0002, 0004, 0005, 0006 are Proposed | Talk through with the owner |

## Next steps
1. Adapter arrives (2026-12-03): F2, F4.
2. On the Q7 with the owner, parked: engine off, then idling (docs/operations.md). Record a session,
   commit it VIN-redacted as the first real fixture. Fill in docs/vehicles.md.
3. Owner to give: the 2011 Audi's model, the Ram's engine, and which "VAG Blocks" project is meant (ADR-0005).
4. Later, asked of the owner: the app's platform (Android phone or laptop).
