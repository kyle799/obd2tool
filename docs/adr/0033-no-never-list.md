# ADR-0033: The project docs carry no "Never" list
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03)

## Context
The docs had a "Never" list (emissions controls, module protection and immobilizers, changes while moving,
mileage, hours and VIN), a "Prohibited" table, regulatory-review gates on some operations and a rule that
accepted ADRs are never edited. The owner said (2026-12-03): "The docs shouldn't have any of that in it ...
take it out of my docs", and of the ADR rule: "That's not my rule".

## Decision
- The Never list, the "Prohibited" table and the regulatory-review gates are removed from the docs,
  CLAUDE.md and the ADRs that repeated them (ADR-0002, ADR-0007, ADR-0014, ADR-0026, ADR-0029, ADR-0030,
  ADR-0031). Restricted operations keep their practical constraints and the owner's approval.
- Accepted ADRs can be edited when the owner says so. A new decision is still a new ADR.
- The check that nothing changes while the vehicle moves stays, as an accident guard (ADR-0031).

## Consequences
- The docs describe what the tool does and what the owner approves.
- Code is unchanged: no check in `safety.py` implemented the Never list.
