# ADR-0028: A raw CAN link next to the ELM327 one
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03: asked to build the next phases)

## Context
ADR-0004 named a raw CAN link as the second implementation of `ObdLink`; ADR-0026 made it planned work
(roadmap phase 12) because CAN access is coming through the truck_computer board and through plain CAN
interfaces. With an ELM327 the adapter does ISO-TP, flow control and timing; on a raw bus the tool does.
CLAUDE.md asks for an ADR before another path to a vehicle exists.

## Decision
- **`canbus.py`**: a `CanBus` moves frames and nothing else. `SocketCanBus` (Linux SocketCAN, standard
  library only; ids above 0x7FF go out as 29-bit frames) and `SimBus` (the simulator's modules on a bus,
  with their own ISO-TP: a long answer waits for the tester's flow control). A bus marked `listen_only`
  refuses every send.
- **`canlink.py`**: `CanLink(ObdLink)`. It implements only the private methods (`_query`, `_physical`,
  `_raw_frames`), so every request still goes through `ObdLink.query`, `.uds` and `.uds_scan` and their
  guard, and TP2.0 frames through `tp20.check_frame`, exactly as on the ELM327. Nothing in the guard's
  lists changes.
- ISO-TP as the ELM327 does it on these cars: requests padded to 8 bytes with zeros; flow control
  `30 00 00` to the physical id (answer id - 8 for 11-bit broadcasts, the 18DAxxF1 pair for 29-bit);
  long requests wait for the module's flow control and honour its block size and separation time;
  "response pending" extends the wait to 5 s; frames waiting from before a request are dropped.
- **`--can INTERFACE`** selects the link (`--can-29bit` for 29-bit OBD broadcasts). `--sim --can sim` is the
  practice car on a simulated bus. `--replay`, `--port` and `--record` belong to the ELM327 and are refused
  with `--can`. `make can CAN=can0 ARGS=...` runs it with the host's network, which SocketCAN needs.
- `tests/test_safety.py` lists `canlink.py` as the second caller-side home of `_raw_frames`, and asserts
  that `canlink.py` is the only file that sends on a bus.

## Consequences
- Every command works over a CAN interface without change. It has run only against the simulated bus:
  SocketCAN on real hardware, the container's access to the interface, and TP2.0 timing without the
  adapter are untested (status F29).
- The bit rate, and a controller-level listen-only mode, are set on the interface outside the tool.
- With a raw interface plugged in behind a gateway (the Ram's bypass cable) the tool reaches every module;
  the guard and the owner's approval are the only gate, as docs/access-methods.md already says.
- There is no recording of a raw CAN session as a test fixture yet; `bus record` (ADR-0029) records
  traffic, not a request and answer transcript.
- The board itself is not a link here: its firmware does its own ISO-TP in C (ADR-0005 candidates).
