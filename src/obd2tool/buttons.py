"""Cruise control button presses on the bus (ADR-0051): the 2022 Ram 2500's steering column button message.

Message 23A, 3 bytes (opendbc CRUISE_BUTTONS; checked on the owner's truck 2026-12-07, docs/vehicles.md):
byte 1 the buttons (cruise on/off 40, set/minus 08, plus 04, cancel 01), the high half of byte 2 a counter
0-F, byte 3 a checksum. The switch sends it about every 20 ms. A press is sent as a few frames with the
button's bit, each with the next counter value after the last one seen on the bus, as openpilot does for
its Chrysler button messages. The engine computer then acts on it as on the switch; parked, that sets,
raises, lowers and cancels the high idle.

The checksum is opendbc's `chrysler_checksum` (opendbc/can/common.cc, MIT, Copyright (c) 2020 Comma.ai,
Inc.), rewritten here; it matches all 59 distinct frames recorded on the truck.
"""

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


def last_counter(link: ObdLink) -> int:
    frames = [f for f in link.listen(CRUISE_BUTTONS, LISTEN_S) if check(f.data)]
    if not frames:
        raise LinkError("No cruise button message (23A) on the bus within "
                        f"{LISTEN_S:g} s: is the adapter on the truck's bus (the bypass), the key on?")
    return frames[-1].data[1] >> 4


def press(link: ObdLink, button: str, grant: Grant, times: int = 1, frames: int = 3,
          gap_s: float = 0.3) -> list[str]:
    """Press `button` `times` times: each press is `frames` frames with the next counters after the last
    frame seen on the bus, then `gap_s` of nothing. Returns every frame sent, as hex."""
    bits = BUTTONS[button]
    sent = []
    for n in range(times):
        counter = last_counter(link)
        for _ in range(frames):
            counter = (counter + 1) & 0xF
            data = frame(bits, counter)
            link.send_frame(CRUISE_BUTTONS, data, grant)
            sent.append(data.hex(" ").upper())
        if n + 1 < times:
            time.sleep(gap_s)
    return sent
