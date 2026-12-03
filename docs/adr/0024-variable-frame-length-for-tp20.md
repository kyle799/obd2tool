# ADR-0024: Variable frame length (ATV1) and adapter timing for VW TP2.0
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03: "Try once, decide after", then after the try "make the ADR")

## Context
First run on a car, the 2009 Audi Q7, 2026-12-03, with the vLinker FS (reports `ELM327 v2.3`). Generic
OBD-II worked at once. `modules --tp20 01-7F` found nothing: every channel setup request on id 200 got
`NO DATA`.

The adapter pads every CAN frame to 8 data bytes unless told otherwise. A TP2.0 setup request has 7 bytes,
an acknowledgement 1. With `ATV1` (variable data length; ELM327 command set) frames go out at their own
length, and the same scan got setup answers at once. `ATV1` was not on the adapter allowlist of
`safety.py` (ADR-0008), so using it is a list change.

Two timing facts were read from the same session:

- A module repeats its setup answer about every 20 ms and gives up after ten repeats. The adapter was
  waiting its full timeout before returning, so the parameters request left too late.
- A module repeats a data frame when the acknowledgement does not arrive within the time agreed in the
  channel parameters. The same wait made the acknowledgements late.

## Options considered
- **Leave padding on.** No VW/Audi module access with this adapter. Rejected: it is the point of the tool
  on these cars.
- **Allow `ATV1`/`ATV0`.** A setting in the adapter's RAM, back to the default on `ATZ`, `ATD` or unplugging.
  It changes the length of the frames the tool already sends; it adds no request. Chosen.

## Decision
- `V0` and `V1` join `READ_ONLY_AT` in `safety.py`. `elm327.py` sends `ATV1` only before raw frames
  (`_raw_frames`, used by `tp20.py` alone) and `ATV0` when it goes back to OBD-II or ISO-TP requests.
- Raw frames also turn adaptive timing off (`ATAT0`, already allowed) so the wait is the one asked for;
  it goes back to `ATAT1` with the other defaults.
- TP2.0 waits 40 ms per exchange during setup and data (was 100 ms) and polls up to 40 times for a slow
  answer (was 10).
- A data frame that repeats the sequence number just handled is ignored, not an error.

## Consequences
- 27 modules of the Q7 answered a channel setup; 12 gave their identification in the same scan.
- Still open (docs/status.md F25): some modules fail with a sequence error or a closed channel, so the
  timing is not right yet for all of them; several refuse `1A 9B` with `serviceNotSupported`; the engine
  and transmission did not answer on TP2.0 addresses 01 and 02.
- The timing numbers come from one car and one adapter.
- `tests/test_safety.py` covers the two new commands.
