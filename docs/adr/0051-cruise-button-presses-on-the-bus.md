# ADR-0051: Cruise control button presses on the bus (`cruise-button`), for the Ram's high idle
Date: 2026-12-07   Status: Accepted (the owner, 2026-12-07)

## Context
On the 2022 Ram 2500 the cruise control buttons set and adjust a high idle while parked: cruise on, set,
then + or − to change it, cancel to end. The owner wants "to be able to adjust with the computer" and, to
building this, answered "Accept, build it".

On 2026-12-07, through the CAN bypass cable, the tool recorded the button message while the owner set and
raised the high idle (docs/vehicles.md, readings log): message `23A`, 3 bytes, the buttons in byte 1
(on/off 40, set/− 08, + 04, cancel 01), a counter 0-F in the high half of byte 2 and a checksum in byte 3,
about every 20 ms. This matches opendbc's `CRUISE_BUTTONS` for Ram HD, and the checksum is opendbc's
`chrysler_checksum`: it matches all 59 distinct frames recorded. openpilot presses buttons on Chrysler cars
the same way: the button message with the counter after the last one seen on the bus.

Until now nothing in the tool sent a normal bus message; every send was a diagnostic request (ADR-0028).

## Decision
- A new capability, `cruise-buttons` (RO-2, like the output tests), with protocol `bus`: a frame is
  checked as its 11-bit id and data. It covers exactly message 23A with one of the five button values or
  none, a counter, and the low half of byte 2 zero. `safety.check_bus_frame` refuses anything else, and
  everything without that grant.
- `ObdLink.send_frame(id, data, grant)` (guarded) and `ObdLink.listen(id, seconds)` (sends nothing). The
  ELM327 sends the frame raw (`ATCAF0`, `ATV1`) with responses off (`ATR0`, added to the adapter list with
  `ATR1`; both only change the session in RAM), and listens with silent monitoring filtered on the id
  (ADR-0048). The raw CAN link sends with its socket.
- `buttons.press`: before each press, listen 0.1 s for the switch's own frames and estimate when its last
  one was sent (the least-delayed arrival). Then, for each 20 ms slot of the press (default 10, about a
  tap), send one frame just after the switch's own, with the button's bit and the next counter, so the
  engine computer takes ours and drops the switch's frame with the same counter. No switch frame seen:
  nothing is sent. (The first try on the truck, 2026-12-07, sent a burst of 3 or 10 frames with counters
  running ahead: cruise came on, the high idle did not set.) The serial monitor reads what is waiting
  rather than 0.1 s batches, so arrival times are close to the bus's.
- `cruise-button on|set|minus|plus|cancel [--times N] [--frames N]` goes through the usual change path:
  parked (0 km/h; `--idle` lets the engine run, which a high idle needs), the session approval, a run log
  with every frame sent.

## Consequences
- High idle can be set and adjusted from the laptop, through the bypass cable, with the vLinker.
- How the engine computer treats injected frames (the counter, frames per press, the switch's own frames in
  between) is learned on the truck; `--frames` is there to tune it. If it ignores them, the press does
  nothing.
- The message, its values and the checksum are this truck's; another vehicle needs its own recording and
  a change to the capability.
- `resume`'s bit was not recorded (opendbc gives bit 3 to both decel and resume), so it is not offered.
- opendbc (MIT) and openpilot (MIT) are credited in the README.
