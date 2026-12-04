# ADR-0045: The 2013 Jetta's 2.0 TDI into the 1987 Bronco II: the bench engine computer first, findings published
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03); immobilizer question answered by ADR-0047

## Context
RO-9 (engine swap integration, docs/restricted-operations.md) asks for one project ADR per swap, and RO-5
(coding out a removed module) needs a project ADR before any module is coded out. Roadmap phase 10 had not
started. The owner decided on 2026-12-03, in their words:

> "Notes on the tdi for this being our safe bet, it's already on the bench so we can try and start it and
> it's safe I have spare ecus, and we'll want to try and remove modules since it is going to be the bronco
> engine. So we can use that to build confidence and help build in the open source ness and help others
> tune it too"

Asked whether the bench TDI is the Jetta's own engine: "The Jetta's engine". Corrected by the owner the same day: "it's still together just totaled to it has most of the stuff working, we can test it while it's in our together as much as possible". The Jetta is tested as a whole car first, then parted.
Later: "Well it sounds like we'll be the ones to open source this ECU stuff how exciting".

What is known about the engine and its computer, all unverified on the bench (profile `vw-jetta-tdi-2013`,
docs/vehicles.md):

| Fact | Source |
|---|---|
| Engine code CJAA for 2010-2014 Golf and Jetta 2.0 TDI; these engines have "UDS protocol" engine computers (ECMs) | VW bulletin hosted by NHTSA, [MC-10157648-9999.pdf](https://static.nhtsa.gov/odi/tsbs/2012/MC-10157648-9999.pdf) (manufacturer) |
| Service part 03L997030M; supersedes 03L906019EG, HD, HH, KC | [parts.vw.com](https://parts.vw.com/p/Volkswagen_2013_Jetta-20L-TDI-DIESEL-AT-TDI-Sedan/Engine-Control-Module-ECM/68848775/03L997030M.html) (manufacturer) |
| Bosch variant unresolved: sellers tie 03L906019EH/CL to EDC17CP14; Bosch lists EDC17C46 0 281 017 285 as 03L906018GH for the Jetta 2.0 TDI 10/2010-07/2014 | Forum and reseller listings; [bosch-repair-service.com](https://www.bosch-repair-service.com/en/engine-control-unit/bosch/edc17c46-0281017285001/) (tool vendor) |
| Engine module at address 01 over TP2.0, KWP2000 or UDS unconfirmed | Ross-Tech wiki (tool vendor) |

The 1987 Bronco II has an EEC-IV and its original 2.9 L V6 (profile `ford-bronco-ii-1987`); it has no CAN.
No public pinout of the engine computer's connectors was found; the owner has a wiring diagram.

## Decision
- **The swap.** The 2013 Jetta's own 2.0 TDI (CJAA per the VW bulletin; confirm on the bench) and its engine
  computer go into the 1987 Bronco II. This is RO-9's project ADR for this swap.
- **The car first, then the bench.** While the Jetta is together it is tested as a whole car: `visit`,
  the engine computer's identity and protocol, and bus captures of what the engine computer receives from
  the other modules (the swap's CAN map). Then the engine and its computer come out. A spare engine
  computer on the bench is the first target for backup reads (RO-7), flashing (RO-8, with the programming
  runner, or by hand with `send` under the `raw` approval, ADR-0031) and coding out the modules the Bronco
  won't have (RO-5). RO-10 (bench writes) applies: the same plan and approval as on a vehicle; the
  preconditions read the bench supply.
- **RO-5 is authorized for this project's engine computers** (the bench ECU and the spares). Other
  vehicles and projects are unchanged. Each coding change still goes through the guard under the owner's
  session approval (ADR-0011, ADR-0013).
- **The profile.** `vw-jetta-tdi-2013` is the bench engine and its computer from now on (slug kept: the
  tests, the opendbc file and the docs use it). The Bronco II's profile records the planned swap; its
  original engine facts stay.
- **Published in the repo.** Findings about this engine computer (identification, protocol, procedures,
  bus definitions) go into the repo for others, under the vehicle-facts rule (a source and verified or
  not) and the licence rules (ADR-0003, ADR-0005). No proprietary files are committed (no firmware images,
  FRF/ODX/SGO files or dealer data). Facts read from the owner's engine computers are the owner's to
  publish. Logs and captures stay outside the repo (ADR-0029); recordings only VIN-redacted and read.

### Steps

| # | Step | What it settles | State |
|---|---|---|---|
| 1 | Identify each engine computer (bench and spares) from its label: Bosch number (0 281 0xx xxx), VW part number (03L906019xx), hardware and software numbers | The Bosch variant (EDC17CP14 or EDC17C46), whether the spares match | Open |
| 2 | Bench harness: supply, ignition feed, CAN to an OBD socket, from the owner's wiring diagram (no public pinout found) | Talking to it at all | Open |
| 3 | On the bench: `visit --vehicle vw-jetta-tdi-2013`, `modules` and `modules --tp20 01-01`; identification reads (UDS F187 part number, F189 software version, F19E data set, and the rest of F180-F19F) | Protocol (UDS or KWP2000, TP2.0 or plain ISO-TP), identity | Open |
| 4 | Backups of each engine computer: configuration (`backup`) and, once a method is known, full reads (RO-7), stored outside the repo, read twice with matching hashes | A way back before any change | Open |
| 5 | CAN map: the messages the engine computer needs from the modules it will no longer have (cluster, ABS, gateway, transmission) | What the Bronco must send it, or what is coded out (RO-5) | Open; separate work (ADR-0029 tools) |
| 6 | Immobilizer: match to a kept cluster, or another way | Whether it will start outside the Jetta | Decided: the ESP32 board replaces it; the VW immobilizer is turned off in the engine computer (ADR-0047) |
| 7 | First start on the bench | The engine runs from the bench harness | Open |

## Consequences
- RO-5 and RO-9 in docs/restricted-operations.md point here. Roadmap phase 10 has started.
- The Jetta profile and docs/vehicles.md describe the bench engine; the Jetta's in-car facts (DPF rows,
  measuring blocks) stay with their sources, as they describe the same engine computer.
- The open questions (ECU variant, bench pinout, immobilizer approach, minimum CAN messages) are a status
  finding (F36).
- The Bronco II stops being an EEC-IV truck once the swap is done; the EEC-IV self-test (ADR-0041) still
  serves the original engine until then.
- Findings published here can help others with the same engine computer; each needs its source and its
  verified flag like any vehicle fact.
