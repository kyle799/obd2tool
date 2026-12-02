# ADR-0005: Open-source projects: what we use, with their licenses
Date: 2026-12-02   Status: Accepted (the owner, 2026-12-02)

## Context
Evaluate existing work before writing our own, keep licenses compatible with an MIT Python package and with
firmware that may be linked into the truck_computer ESP32 build (no GPL there unless the owner decides
otherwise). Licenses below were read from each repo on 2026-12-02 via the GitHub API.

| Project | What it is | License | Use here |
|---|---|---|---|
| python-OBD (brendan-w/python-OBD) | Python ELM327 library, v0.7.3 | GPL-2.0 | Reference only (ADR-0003) |
| OVMS3 (openvehicles/Open-Vehicle-Monitoring-System-3) | ESP32 vehicle module with per-vehicle drivers, incl. VW TP2.0 | MIT for most code; files under other licenses are marked | Reference for TP2.0 and VW/Audi drivers; check each file's header before reusing any |
| isotp-c (SimonCahill/isotp-c, a maintained fork of lishen2/isotp-c) | ISO-TP in C | MIT (both) | Candidate for the ESP32 CAN link |
| iso14229 (driftregion/iso14229) | UDS client/server in C | MIT | Candidate for UDS on the ESP32 |
| VAG Blocks (jazdw/vag-blocks) | C++/Qt app reading VW/Audi measuring blocks through an ELM327: VW TP2.0 and KWP2000 over CAN (`tp20.cpp`, `kwp2000.cpp`). Archived; last push 2020-10-19 | GPL-3.0 | Reference only for how it talks to the modules; no code copied |
| Ross-Tech wiki | VW/Audi fault code and module reference | Copyrighted site; VCDS itself is proprietary | Read and cite as a reference; don't copy content |

## Decision
- Nothing is vendored yet: the Python package needs none of these for read-only OBD-II.
- When one is adopted: pin it (tag or commit), keep its LICENSE and copyright notice, record the version
  here or in a follow-up ADR, and send useful fixes upstream.
- GPL code stays out of the firmware path unless the owner decides otherwise.
- Every project we use or learn from is thanked by name, with a link, in the README's **Thanks** section
  (the owner, 2026-12-02).

## Consequences
- The ESP32 CAN link (truck_computer side) will most likely use isotp-c and iso14229; that choice is made in
  that repo, with this table as input.
