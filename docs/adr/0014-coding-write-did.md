# ADR-0014: Coding, first part: writing one UDS data identifier (RO-4)
Date: 2026-12-02   Status: Accepted (the owner, 2026-12-02: asked to build coding and adaptations); Never list removed by ADR-0033

## Context
Coding and adaptation values on UDS modules are data identifiers, written with WriteDataByIdentifier
(`2E`). Which identifier means what is per make and module and is not known here yet (docs/vehicles.md).
The generic mechanism can be built and tested without those facts.

## Decision
- Capability `coding` in `safety.WRITE_CAPABILITIES`: UDS `2E` + identifier + at least one byte, to one
  module. Identifiers F180-F19F are excluded: ISO 14229-1 reserves them for identification (VIN, serial
  and part numbers, software versions), which is RO-6, not coding.
- Command `write-did --tx ID DID VALUE`: parked check; reads the current value; prints now and new;
  refuses a value of a different length; takes the session approval; logs the old value; writes; reads
  back and says whether it matches; prints the command that restores the old value.
- A module that answers securityAccessDenied gets no further request: security access is decided per
  module (ADR-0011).
- The tool does not know what an identifier means. The owner, or a cited source in the vehicle profile,
  supplies that. The Never list (emissions controls, immobilizer, mileage, VIN) applies to what is written
  whatever the tool can or can't detect.

## Consequences
- Tested on the simulator only.
- Not covered: VW/Audi coding and adaptation over KWP2000 (TP2.0), UDS adaptation routines, and named
  coding definitions per make. Each needs requests from a cited source or the car, and an addition to the
  capability by a new ADR.
- The same-length rule may refuse a valid write on a module with variable-length identifiers; change it
  when one is met.
