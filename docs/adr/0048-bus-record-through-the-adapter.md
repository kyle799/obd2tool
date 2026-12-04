# ADR-0048: Recording the bus through the ELM327 adapter's monitor mode (`bus record --elm`)
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03)

## Context
`bus record` (ADR-0029) needed a SocketCAN interface. The first question for the TDI swap (ADR-0045) is
whether the Jetta's OBD port carries the engine's own CAN traffic or only diagnostic answers behind the
gateway. Recording the port answers it. The owner has a vLinker FS (ELM327) and no CAN interface, and said
(2026-12-03): "I want to always use the tools I have before we buy extra and make more complexity". To
building this on the adapter they said "Yeah".

An ELM327 prints every frame it sees in monitor mode (`AT MA`) until any character is sent. With silent
monitoring on (`AT CSM1`, the default from v1.4 per the datasheet) it acknowledges nothing, so it sends
nothing on the bus. Its buffer overflows on a busy bus (`BUFFER FULL`), and monitoring stops.

## Decision
- `ATCSM1` and `ATMA` go on the adapter read list in `safety.py`. Both only change the adapter's
  session in RAM or listen. `ATCSM0` and the other monitor variants stay off the list.
- `bus record --elm` uses the adapter as `bus record --can` uses an interface:
  - it opens the adapter as every other command does (`--port`, `--sim`; `--record` keeps the commands but
    not the traffic);
  - it finds the protocol with the usual first OBD request (`01 00`), then raw frames (`ATCAF0`), every id
    (`ATCRA`), silent monitoring (`ATCSM1`; if the adapter refuses it, nothing is monitored), then `ATMA`;
  - after a `BUFFER FULL` it starts `ATMA` again until the time is up, and reports how often that happened;
  - it writes the same candump log, channel `elm`, so `bus summary`, `diff`, `decode`, `deps` and
    `start-check` work on it.
- The transport gains `monitor(cmd, seconds, on_line)` (serial and simulator). A replay can't stream and
  is refused.

## Consequences
- What the vLinker can do is used before any purchase: the gateway question and a first look at the
  engine bus need no new hardware.
- Frames are lost when the buffer overflows; message periods from such a file are not exact. A CAN
  interface (`--can`) stays the tool for complete captures and for flashing (ADR-0043).
- Times are the computer's, taken when each line arrives, not the adapter's.
- Whether a given clone honours `ATCSM1` can't be checked from here; the datasheet is the source. A clone
  that answers OK and acknowledges anyway would still send no data frames.
