# ADR-0012: Clearing trouble codes (RO-1), the first registered capability
Date: 2026-12-02   Status: Accepted (the owner, 2026-12-02: asked to build it). KWP form later found to agree with a TP2.0 module emulator (status F15). Since 2026-12-02 the OBD run log also holds freeze frame 0

## Context
The owner chose clearing codes, coding and adaptations, active tests and service resets to build first
(2026-12-02). Clearing codes is the simplest and exercises the whole approval path of ADR-0011.

## Decision
- Capability `clear-codes` in `safety.WRITE_CAPABILITIES`, exactly three requests:
  OBD `04` (SAE J1979, every emissions ECU); UDS `14 FF FF FF` (ISO 14229-1, all groups, one module);
  KWP2000 `14 FF 00` over TP2.0 (ISO 14230-3, all groups, one module).
- Command `clear-codes` (OBD), `clear-codes --tx ID` (UDS module), `clear-codes --tp20 ADDR` (VW/Audi
  module). It checks the vehicle is parked, prints the codes that will be erased and the lasting effect,
  takes the session approval, saves the codes to the run log, clears, reads the codes again and prints
  what is left.
- The lasting effect is printed every time: freeze frames are erased and readiness monitors reset, so an
  emissions inspection can fail until the drive cycles complete; permanent codes stay until the fault is
  gone.

## Consequences
- Tested on the simulator only. The KWP2000 form (`14 FF 00`) comes from the standard, not from a car or
  from VAG Blocks: unverified until tried on the Q7.
- OBD freeze frame values are not copied into the run log yet, only the codes; run `dtc` first to see them.
- Coding and adaptations, active tests and service resets each get their own ADR and their own entry in
  `WRITE_CAPABILITIES`.
