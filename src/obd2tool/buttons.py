"""Cruise control button presses on the bus (ADR-0051): the 2022 Ram 2500's steering column button message.

Message 23A, 3 bytes (opendbc CRUISE_BUTTONS; checked on the owner's truck 2026-12-07, docs/vehicles.md):
byte 1 the buttons (cruise on/off 40, set/minus 08, plus 04, cancel 01), the high half of byte 2 a counter
0-F, byte 3 a checksum. The switch sends it about every 20 ms. A press is sent as one frame per 20 ms slot,
each just after the switch's own frame and with the next counter value, as openpilot does for its Chrysler
button messages; the first try (a burst of frames with counters running ahead) set cruise on but not the
high idle. The engine computer then acts on it as on the switch; parked, that sets,
raises, lowers and cancels the high idle.

The checksum is opendbc's `chrysler_checksum` (opendbc/can/common.cc, MIT, Copyright (c) 2020 Comma.ai,
Inc.), rewritten here; it matches all 59 distinct frames recorded on the truck.
"""

import math
import time

from obd2tool.errors import LinkError
from obd2tool.link import ObdLink
from obd2tool.safety import Grant

CRUISE_BUTTONS = 0x23A
BUTTONS = {"on": 0x40, "set": 0x08, "minus": 0x08, "plus": 0x04, "cancel": 0x01}
LISTEN_S = 0.1          # long enough for several of the switch's frames


def chrysler_checksum(data: bytes) -> int:
    c = 0xFF
    for b in data:
        shift = 0x80
        for _ in range(8):
            top = c & 0x80
            c = (c << 1) & 0xFF
            if b & shift:
                c = (1 if top else 0x1C) ^ (c | 1)
            else:
                c = (0x1D if top else 0) ^ c
            shift >>= 1
    return ~c & 0xFF


def frame(buttons: int, counter: int) -> bytes:
    data = bytes([buttons, (counter & 0xF) << 4])
    return data + bytes([chrysler_checksum(data)])


def check(data: bytes) -> bool:
    """A frame as the switch sends it: three bytes, the low half of byte 2 zero, a matching checksum."""
    return len(data) == 3 and data[1] & 0x0F == 0 and chrysler_checksum(data[:2]) == data[2]


PERIOD_S = 0.02         # the switch sends 23A about every 20 ms (recorded 2026-12-07)
LEAD_S = 0.002          # how long after the switch's frame ours goes out


def switch_timing(link: ObdLink) -> tuple[int, float]:
    """The counter of the last switch frame seen and when it was sent (time.monotonic()). Each frame's
    arrival time, moved forward by whole periods to the last frame, estimates it; the earliest estimate is
    the frame that came through with the least delay."""
    seen = [(t, f) for t, f in link.listen(CRUISE_BUTTONS, LISTEN_S) if check(f.data)]
    if not seen:
        raise LinkError("No cruise button message (23A) on the bus within "
                        f"{LISTEN_S:g} s: is the adapter on the truck's bus (the bypass), the key on?")
    last = seen[-1][1].data[1] >> 4
    when = min(t + ((last - (f.data[1] >> 4)) % 16) * PERIOD_S for t, f in seen)
    return last, when


def press(link: ObdLink, button: str, grant: Grant, times: int = 1, frames: int = 10,
          gap_s: float = 0.3, same_counter: bool = False) -> list[str]:
    """Press `button` `times` times. A press is `frames` of the switch's 20 ms slots: in each, just after the
    switch's own frame, one frame with the button's bit and the next counter, so the engine computer takes
    ours and drops the switch's frame with the same counter (as openpilot does). Then `gap_s` of nothing.
    With `same_counter`, ours repeats the counter of the switch's frame just before it instead, for an
    engine computer that keeps the last frame of a counter. Returns every frame sent, as hex."""
    bits = BUTTONS[button]
    sent = []
    for n in range(times):
        counter, t0 = switch_timing(link)
        k = -1
        for _ in range(frames):
            k = max(k + 1, math.ceil((time.monotonic() - t0 - LEAD_S) / PERIOD_S))
            wait = t0 + k * PERIOD_S + LEAD_S - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            data = frame(bits, counter + k + (0 if same_counter else 1))
            link.send_frame(CRUISE_BUTTONS, data, grant)
            sent.append(data.hex(" ").upper())
        if n + 1 < times:
            time.sleep(gap_s)
    return sent
