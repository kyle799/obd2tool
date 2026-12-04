# ADR-0033: The project docs carry no "Never" list
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03)

## Context
docs/restricted-operations.md had a "Never (X)" section (X1 emissions controls, X2 module protection and
immobilizers, X3 changes while moving, X4 mileage, hours and VIN), repeated in CLAUDE.md, docs/security.md,
docs/capabilities.md ("Prohibited"), docs/access-methods.md and docs/operations.md, and regulatory-review
gates on RO-8, RO-9 and RO-12. The owner said (2026-12-03): "The docs shouldn't have any of that in it ...
take it out of my docs". What an agent will or won't do is the agent's own matter and is not a project rule
(the owner's workstation rules say the same).

## Decision
- The Never list, the "Prohibited" capabilities and the regulatory-review gates are removed from the
  project's docs and CLAUDE.md. The restricted operations keep their practical constraints (backups,
  read-back, stable supply, logging) and the gate **Auth**: the owner's approval.
- The check that nothing is changed while the vehicle moves stays, as an accident guard (ADR-0031), not as
  a "never" rule.
- Accepted ADRs keep their text; those that mention the Never list (ADR-0002, ADR-0014, ADR-0026, ADR-0029,
  ADR-0030, ADR-0031) have it superseded by this ADR, noted on their Status lines.

## Consequences
- The docs describe what the tool does and what the owner approves, nothing else.
- Code is unchanged: no check in `safety.py` implemented the Never list; the parked check is in `writes.py`.
