"""VW Transport Protocol 2.0 over CAN, through an ELM327 in raw mode, carrying KWP2000 reads (ADR-0008).

Sources (reference only, no code copied): Jared Wiltshire's TP 2.0 description, https://jazdw.net/tp20,
and his VAG Blocks (GPL-3.0, jazdw/vag-blocks: tp20.cpp, kwp2000.cpp). Summary:

- Channel setup on CAN id 0x200: [dest, C0, 00, 10, 00, 03, 01] asks the module at `dest` for a channel
  whose answers come to 0x300. The answer comes on 0x200 + dest: [00, D0, rx lo, rx hi, tx lo, tx hi, 01];
  rx is 0x300, tx is the id the module listens on (0x740 in the article). D6-D8: refused.
- Parameters: A0 0F 8A FF 4A FF (block size 15, timings); answer A1 + six bytes.
- Data frames: high nibble 0 = ACK wanted, more follow; 1 = ACK wanted, last; 2 = no ACK, more; 3 = no
  ACK, last. Low nibble: sequence 0-F. The first frame of a message carries its length in two bytes
  (the module may set the top bit; it is masked). ACK: B0 | (sequence + 1).
- Channel test A3 (answer A1 ...), disconnect A8.

Unverified on a car: everything here was tested against the simulator only (sim.py).
"""

import time
from dataclasses import dataclass

from obd2tool import safety
from obd2tool.errors import LinkError, WriteBlocked
from obd2tool.isotp import Frame

SETUP_ID = 0x200
TESTER_RX = 0x300
PARAMS = bytes.fromhex("A00F8AFF4AFF")
KEEPALIVE_S = 0.5


def check_frame(frame: bytes, send_id: int) -> None:
    """The TP2.0 guard: only setup, parameters, channel test, disconnect, ACKs and data frames leave
    through raw mode. Data frames carry messages checked by safety.check_kwp_request first."""
    if not 1 <= len(frame) <= 8:
        raise WriteBlocked(f"Refused a raw frame of {len(frame)} bytes")
    op = frame[0]
    if send_id == SETUP_ID:
        if len(frame) == 7 and frame[1] == 0xC0 and frame[2:] == bytes.fromhex("0010000301"):
            return
        raise WriteBlocked(f"Refused a frame to 0x200 that is not a channel setup: {frame.hex(' ')}")
    if op in (0xA0, 0xA3, 0xA8) or op >> 4 in (0x0, 0x1, 0x2, 0x3, 0xB):
        return
    raise WriteBlocked(f"Refused TP2.0 frame {frame.hex(' ')}")


def split(message: bytes, block_size: int) -> list[bytes]:
    """One KWP message as TP2.0 data frames (without sequence numbers): the length first, an ACK asked
    for at the last frame and after every `block_size` frames."""
    body = len(message).to_bytes(2, "big") + message
    chunks = [body[i : i + 7] for i in range(0, len(body), 7)]
    out = []
    for i, chunk in enumerate(chunks):
        last = i == len(chunks) - 1
        if last:
            op = 0x1
        elif (i + 1) % block_size == 0:
            op = 0x0
        else:
            op = 0x2
        out.append(bytes([op << 4]) + chunk)
    return out


# The wait during channel setup. A module repeats its setup answer about every 20 ms and gives up after
# ten repeats (Q7, 2026-12-03), so the parameters request has to leave well inside 200 ms.
SETUP_MS = 40


def timing_ms(byte: int) -> float:
    """A TP2.0 timing parameter: the top two bits pick the unit (0.1, 1, 10 or 100 ms), the rest count."""
    return (byte & 0x3F) * (0.1, 1.0, 10.0, 100.0)[byte >> 6]


def data_wait_ms(ack_timeout_ms: float) -> int:
    """How long the adapter listens after a frame. The adapter answers only after this much silence, so an
    ACK leaves about this late: stay well inside the module's ACK timeout (T1), but never under 40 ms."""
    return max(40, min(150, int(ack_timeout_ms * 0.7)))


@dataclass
class Channel:
    dest: int
    tx: int           # the id the module listens on
    block_size: int


class Tp20:
    """One TP2.0 channel to one module. Use as a context manager; `request` sends a KWP2000 read."""

    def __init__(self, link, dest: int, timeout_ms: int = 40, polls: int = 40):
        self.link = link
        self.dest = dest
        self.timeout_ms = timeout_ms
        self.polls = polls
        self.channel: Channel | None = None
        self._tx_seq = 0
        self._rx_seq = 0
        self._last = 0.0
        self._backlog: list[Frame] = []  # frames that arrived after the end of the last message

    def _send(self, send_id: int, rx_filter: str, frame: bytes, timeout_ms: int | None = None) -> list[Frame]:
        check_frame(frame, send_id)
        frames = self.link._raw_frames(send_id, rx_filter, frame, timeout_ms or self.timeout_ms)
        self._last = time.monotonic()
        return frames

    def open(self) -> "Tp20":
        setup = bytes([self.dest, 0xC0, 0x00, 0x10, 0x00, 0x03, 0x01])
        answer = [f for f in self._send(SETUP_ID, f"{SETUP_ID + self.dest:03X}", setup, SETUP_MS) if f.data]
        if not answer:
            raise LinkError(f"TP2.0: no module answered at address 0x{self.dest:02X}")
        d = answer[0].data
        if len(d) < 7 or d[1] != 0xD0:
            raise LinkError(f"TP2.0: module 0x{self.dest:02X} refused the channel: {d.hex(' ')}")
        rx = d[2] | ((d[3] & 0x0F) << 8)
        tx = d[4] | ((d[5] & 0x0F) << 8)
        if rx != TESTER_RX or d[3] >> 4 or d[5] >> 4:
            raise LinkError(f"TP2.0: unexpected channel ids from 0x{self.dest:02X}: {d.hex(' ')}")
        params = self._send(tx, f"{TESTER_RX:03X}", PARAMS, SETUP_MS)
        a1 = next((f.data for f in params if f.data[:1] == b"\xa1"), None)
        if a1 is None or len(a1) < 6:
            raise LinkError(f"TP2.0: no parameters answer from 0x{self.dest:02X}")
        self.channel = Channel(self.dest, tx, max(1, min(a1[1], 0x0F)))
        self.timeout_ms = data_wait_ms(timing_ms(a1[2]))
        self._backlog = []
        self._tx_seq = self._rx_seq = 0
        return self

    def close(self) -> None:
        if self.channel:
            try:
                self._send(self.channel.tx, f"{TESTER_RX:03X}", b"\xa8")
            finally:
                self.channel = None

    def __enter__(self) -> "Tp20":
        return self.open()

    def __exit__(self, *exc) -> None:
        self.close()

    def keepalive(self) -> None:
        if self.channel and time.monotonic() - self._last > KEEPALIVE_S:
            self._send(self.channel.tx, f"{TESTER_RX:03X}", b"\xa3")

    def request(self, payload: bytes, grant: safety.Grant | None = None) -> bytes:
        """Send one KWP2000 message; return the module's answer (after any "response pending")."""
        safety.check_kwp_request(payload, grant)
        return self._exchange(payload)

    def request_uds(self, payload: bytes, grant: safety.Grant | None = None) -> bytes:
        """Send one UDS request through the channel, for modules that speak UDS inside TP2.0 (ADR-0025).
        Reads, or the owner's own `send` under the `raw` approval (ADR-0031)."""
        if grant is not None and grant.capability != "raw":
            raise WriteBlocked("Refused: inside TP2.0, UDS changes go only through `send` (ADR-0031).")
        safety.check_uds_request(payload, grant)
        return self._exchange(payload)

    def _exchange(self, payload: bytes) -> bytes:
        if not self.channel:
            raise LinkError("TP2.0 channel is not open")
        self.keepalive()
        rx_filter = f"{TESTER_RX:03X}"
        received: list[Frame] = []
        for frame in split(payload, self.channel.block_size):
            frame = bytes([frame[0] | (self._tx_seq & 0x0F)]) + frame[1:]
            self._tx_seq = (self._tx_seq + 1) & 0x0F
            received += self._send(self.channel.tx, rx_filter, frame)
        message = self._receive(received)
        while len(message) >= 3 and message[0] == 0x7F and message[2] == 0x78:  # response pending
            message = self._receive([])
        return message

    def _receive(self, frames: list[Frame]) -> bytes:
        """Collect one message from the data frames, ACKing where asked; poll with channel tests (A3)
        while the module is still working."""
        data = bytearray()
        length: int | None = None
        polls = 0
        pending = self._backlog + list(frames)
        self._backlog = []
        while True:
            while pending:
                f = pending.pop(0).data
                if not f:
                    continue
                kind = f[0] >> 4
                if f[0] == 0xA8:
                    self.channel = None
                    raise LinkError("TP2.0: the module closed the channel")
                if kind in (0xB, 0x9) or f[0] in (0xA1, 0xA3):
                    continue  # ACKs for our frames, channel test answers
                if kind > 0x3:
                    raise LinkError(f"TP2.0: unexpected frame {f.hex(' ')}")
                seq = f[0] & 0x0F
                if seq == (self._rx_seq - 1) & 0x0F and (data or length is None):
                    # The module repeated a frame because our ACK was late: ACK it again, use it once.
                    if not kind & 0x2:
                        pending += self._send(self.channel.tx, f"{TESTER_RX:03X}", bytes([0xB0 | self._rx_seq]))
                    continue
                if seq != self._rx_seq:
                    raise LinkError(f"TP2.0: sequence {seq}, expected {self._rx_seq}")
                self._rx_seq = (self._rx_seq + 1) & 0x0F
                chunk = f[1:]
                if length is None:
                    length = int.from_bytes(chunk[:2], "big") & 0x7FFF
                    chunk = chunk[2:]
                data += chunk
                ack_wanted = not kind & 0x2
                last = bool(kind & 0x1)
                if ack_wanted:
                    pending += self._send(self.channel.tx, f"{TESTER_RX:03X}", bytes([0xB0 | self._rx_seq]))
                if last:
                    if len(data) < length:
                        raise LinkError(f"TP2.0: message cut short ({len(data)} of {length} bytes)")
                    self._backlog = pending  # the next message may have started in the same answer
                    return bytes(data[:length])
            polls += 1
            if polls > self.polls:
                raise LinkError(f"TP2.0: no answer from module 0x{self.dest:02X}")
            pending += self._send(self.channel.tx, f"{TESTER_RX:03X}", b"\xa3")


class UdsOverTp20:
    """An open TP2.0 channel in the shape of `ObdLink.uds`, so uds.identify, uds.read_did and
    uds.read_dtcs work on a module that answers UDS inside TP2.0 (ADR-0025). Reads only: a grant is
    refused here, whatever it covers."""

    def __init__(self, channel: Tp20):
        self.channel = channel

    def uds(self, target, payload: bytes, timeout_ms: int | None = None,
            grant: safety.Grant | None = None) -> bytes | None:
        if grant is not None:
            raise WriteBlocked("Refused: changes do not go through a TP2.0 channel as UDS (ADR-0025).")
        return self.channel.request_uds(payload)
