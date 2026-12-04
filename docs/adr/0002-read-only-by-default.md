# ADR-0002: Read-only by default, enforced by allowlists
Date: 2026-12-02   Status: Accepted (the owner, 2026-12-02); Amended by ADR-0007, ADR-0011 and ADR-0031 (raw sends); Never list removed by ADR-0033

## Context
The tool talks to the engine and other control modules of road vehicles the owner drives. Some OBD-II and
manufacturer services change the car: clearing codes (service 04) also resets the readiness monitors and
freeze frames; service 08 and UDS routines run active tests; coding, adaptations and flashing change module
configuration or software. The ELM327 also has commands that write its own EEPROM (programmable parameters,
the device identifier, baud rate).

## Decision
- **The tool only reads.** Two allowlists in `src/obd2tool/safety.py` are the single choke point:
  - OBD services allowed: 01, 02, 03, 06, 07, 09, 0A. Everything else is refused before it reaches the
    adapter, with the reason printed (04: clears DTCs, 08: active test).
  - Adapter commands allowed: reset, echo/linefeeds/spaces/headers, automatic protocol, describe protocol,
    version, device description, input voltage, adaptive timing, CAN auto-format on. No command that writes
    the adapter's memory or changes its baud rate.
- `ObdLink.query` and `Elm327Link.at` call the guard; the decoding code has no other way to send.
- **Anything that writes** (clearing codes, coding, adaptations, flashing) needs, every time: a new ADR for
  the capability, an explicit OK from the owner for that run, the engine off, and the exact change printed
  before it is sent. Nothing writes or runs an active test while the vehicle is moving.
- Not built, ever: disabling or removing emissions controls (EGR, DPF, catalyst, NOx/SCR, monitors), and
  circumventing immobilizers, keys or security access.

## Consequences
- Each list change needs a test (`tests/test_safety.py`): refused requests must never reach the adapter.
- Talking to individual Audi/VW modules later needs addressing commands (e.g. `ATSH`), which are on no list
  today; adding them is a new ADR.
