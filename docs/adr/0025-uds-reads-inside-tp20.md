# ADR-0025: UDS reads inside a VW TP2.0 channel
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03: "Allow reads only"); amended by ADR-0031 (raw sends)

## Context
On the 2009 Audi Q7 (first car run, 2026-12-03) about ten modules open a TP2.0 channel and then answer
KWP2000 `1A 9B` with `7F 1A 11` (serviceNotSupported), even after the `10 89` session: among them 07, 1F,
22, 23, 24, 25, 50 and 53. A module that refuses the service itself, not one option of it, does not speak
KWP2000 identification; the likely reading is that it carries UDS (ISO 14229) messages inside TP2.0, as
later VW/Audi modules do on the same transport. Not yet confirmed on the car.

Until now a TP2.0 channel carried only requests on the KWP read list (`check_kwp_request`), and UDS reads
went only over ISO-TP (`link.uds`). Sending UDS through a TP2.0 channel is a new path to the modules, so
it needs a decision (CLAUDE.md).

## Options considered
- **Leave these modules unread.** Their part numbers and trouble codes stay unknown.
- **UDS reads only, through the existing UDS read list.** Chosen by the owner.
- **UDS reads and approved changes.** Not asked for; a later ADR if ever wanted.

## Decision
- `Tp20.request_uds(payload)` sends one UDS message through an open channel after
  `safety.check_uds_request(payload, None)`: the UDS read list of ADR-0008 and ADR-0010, never a grant.
- `UdsOverTp20(channel)` gives a channel the shape of `ObdLink.uds`, so `uds.identify`, `uds.read_did`
  and `uds.read_dtcs` work unchanged. It refuses any call that carries a grant.
- Used where a module refuses KWP with serviceNotSupported (0x11): `modules --tp20` then reads the
  ISO 14229-1 identification identifiers and marks the module `tp20-uds`; `module-dtc --tp20` reads
  `19 02 FF`. `did --tp20 ADDR DID...` reads named identifiers.

## Consequences
- Changes (clear codes, coding, tests) on these modules stay unbuilt; `clear-codes --tp20` still sends
  only the KWP clear.
- If the guess is wrong (the modules speak neither), the scan reports "no UDS identifier answered" and
  nothing else changes.
- Tests: the simulator has a UDS-inside-TP2.0 module; a grant is refused on this path.
