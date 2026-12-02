# ADR-0008: Manufacturer reads: UDS and VW TP2.0/KWP2000 services and the adapter commands they need
Date: 2026-12-02   Status: Accepted (the owner, 2026-12-02); amended by ADR-0010

## Context
Roadmap phase 3 (the owner, 2026-12-02: "Proceed with roadmap phase 3") reads individual modules: UDS
(ISO 14229) on 11 and 29-bit CAN ids, and KWP2000 over VW TP2.0 for older Audi/VW modules. ADR-0002 allows
only SAE J1979 services and a short list of adapter commands; a module has to be addressed (header, receive
filter, flow control) and TP2.0 needs raw CAN frames. CLAUDE.md requires an ADR for each list change.

While reading the ELM327 datasheet (ELM327DSK) for these commands: with the adapter's memory function on,
the automatic protocol search saves the protocol it finds to the adapter's EEPROM. The tool sent `ATSP0`
without turning memory off, so ADR-0002's "no command writes the adapter's memory" was not fully true.

## Decision
- **New read services, all through `safety.py`:**
  - UDS: `22` ReadDataByIdentifier; `19` ReadDTCInformation, sub-functions 01, 02, 04, 06, 0A only;
    `3E` TesterPresent (00, 80). Everything else is refused with the reason (10, 11, 14, 27, 28, 2E, 2F, 31,
    34-36, 3D, 85 named).
  - KWP2000 over TP2.0: `1A` readEcuIdentification, `18` readDTCByStatus, `21` readDataByLocalIdentifier,
    `3E` testerPresent. `10` (start a diagnostic session) stays refused: it is RO-3.
- **New adapter commands** (session settings in RAM only, restored by `ATZ`): `M0`; `CAF0`; `SH` with an
  11 or 29-bit id; `CRA`, and `CRA` with an id (X allowed); `FCSH` with an id; `FCSD 30 xx xx` (continue to
  send only); `FCSM0`, `FCSM1`; `ST` with one byte.
- **`ATM0` is sent before `ATSP0`** so nothing is saved to the adapter. If an adapter refuses `ATM0`,
  `info` says so.
- **TP2.0 frames** leave only through `Elm327Link._raw_frames`, called only from `tp20.py`, after
  `tp20.check_frame` (channel setup, parameters, channel test, disconnect, ACKs, data frames) and
  `safety.check_kwp_request` on each message. A test checks no other module calls `_raw_frames`.
- **Discovery scans are opt-in beyond the OBD ids.** `modules` alone sends TesterPresent to 7E0-7E7.
  Wider 11-bit ranges, 29-bit addresses and TP2.0 (which sends on CAN id 0x200) are chosen per car.
- References, no code copied: ELM327 datasheet (Elm Electronics, ELM327DSK); python-udsoncan (MIT,
  v1.26.1) for UDS names and codes; Jared Wiltshire's TP 2.0 article (jazdw.net/tp20) and VAG Blocks
  (GPL-3.0, already in ADR-0005) for TP2.0 and KWP2000 layouts.

## Consequences
- `tests/test_safety.py` covers every new list entry, refused writes on each protocol, and the TP2.0 frame
  guard. A simulator (`sim.py`) stands in for the adapter and modules in tests.
- VAG Blocks starts a KWP session (`10 89`) before reading identification. Modules that require it will
  answer `1A 9B` with a refusal, which `modules` reports. Whether to allow `10 89` is the owner's decision
  (status F10).
- Nothing here has run on a car yet: TP2.0 timing through an ELM327 in particular (status F11).
