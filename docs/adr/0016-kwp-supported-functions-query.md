# ADR-0016: VW/Audi KWP2000 supported-functions query (31 B8 00 00) is a read
Date: 2026-12-02   Status: Accepted (the owner, 2026-12-02)

## Context
Public sources don't give the KWP2000 requests VW/Audi modules use for coding, adaptation, basic settings
or output tests well enough to build them (docs/status.md, "VW/Audi KWP2000 research"). One request was
found that asks a module which of those it supports: `31 B8 00 00`, answered `71 B8` plus a list. It uses
the routine service (`31`), which `safety.py` refuses, so allowing it is a list change.

## Decision
- `safety.KWP_READ_REQUESTS` allows exactly `31 B8 00 00` over TP2.0. Every other `31` request stays
  refused.
- `module-functions --tp20 ADDR` sends it (after `10 89` if the module refuses, ADR-0010) and prints the
  raw answer, and, when it is a list of 2-byte entries, the names the source gives them.
- Source, reference only, no code copied: domnulvlad/KWP1281-VWTP2.0_converter_ESP32 (GPL-3.0),
  `responses.h`: a TP2.0 module emulator written against real diagnostic software.

## Consequences
- The source is an emulator, not a car. That the request changes nothing in a real module, and the layout
  of the answer, are unverified until it is run on the Q7; the command says so each time.
- It is sent only when asked for, to one module; `modules` does not send it.
- `tests/test_writes.py` checks that only the exact four bytes pass.
