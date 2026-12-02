# ADR-0010: Starting a standard or extended diagnostic session is part of a read
Date: 2026-12-02   Status: Accepted (the owner, 2026-12-02); amends ADR-0007 section 2 and ADR-0008

## Context
ADR-0007 section 2 puts every session change in class W1, and ADR-0008 kept KWP `10 89` refused. Older
VW/Audi modules often refuse identification (`1A 9B`) and other reads until a session is started; VAG Blocks
starts one before every read (status F10). Some UDS modules answer identifiers only in the extended
session. The owner decided (2026-12-02) that starting such a session is allowed as part of a read.

## Decision
- **Allowed without approval, through `safety.py`:** UDS `10 01` (default session) and `10 03` (extended
  session); KWP2000 `10 89` over TP2.0.
- **Still refused:** every other session, including programming (UDS `10 02`, KWP `10 85`/`10 86`), and
  security access (`27`), which is decided per module (ADR-0011).
- **Use:** `kwp.with_session` runs a read and, if the module refuses, sends `10 89` and tries once more;
  `modules --tp20` and `module-dtc --tp20` use it. UDS: `did --extended` and `module-dtc --extended` send
  `10 03` first. Nothing sends a session change unasked on UDS.
- A session ends by itself: when the TP2.0 channel closes, or when the tester goes quiet on UDS.

## Consequences
- A session can enable services in the module, but `safety.py` still refuses every request that is not a
  read or covered by an approved capability, so nothing more can be sent than before.
- Some modules change behaviour in an extended session (a warning lamp, suspended normal messages).
  Unverified on these cars; note what is seen in docs/vehicles.md.
- `tests/test_safety.py` and `tests/test_writes.py` cover the allowed and refused sessions. F10 is closed
  as a decision; whether the Q7's modules need the session is still to be seen on the car.
