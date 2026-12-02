# ADR-0003: Our own ELM327 layer; python-OBD as a reference only
Date: 2026-12-02   Status: Accepted (the owner, 2026-12-02)

## Context
python-OBD (github.com/brendan-w/python-OBD, latest release v0.7.3, last push 2025-04-07, checked
2026-12-02) is the best-known Python ELM327 library. Its license is **GPL-2.0**. Its command model covers the
standard SAE J1979 services. The Audi/VW work ahead needs raw frames and manufacturer protocols (KWP2000 over
VW TP2.0, UDS over ISO-TP), and the repo is MIT (ADR-0001).

## Options considered
- **Depend on python-OBD:** fastest for standard PIDs, but the repo would have to be GPL-compatible when
  distributed, and its abstractions stop at the standard services.
- **Write our own:** the ELM327 AT protocol is small and documented in the ELM327 datasheet; owning it gives
  raw frames for later protocols.

## Decision
- Our own ELM327 link (`src/obd2tool/elm327.py`) and ISO-TP reassembly (`isotp.py`), MIT.
- python-OBD is used as a reference for behaviour and as a cross-check, never copied or imported.
- Fixes we find in python-OBD are offered upstream.

## Consequences
- We carry the adapter quirks ourselves (clones, timeouts, odd lines); each one met at a car gets a test
  built from a recorded transcript (ADR-0006).
