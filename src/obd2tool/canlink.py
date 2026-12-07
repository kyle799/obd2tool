"""The raw CAN link (ADR-0028): the second `ObdLink`, next to the ELM327 one (ADR-0004).

Requests go out as CAN frames on a `canbus.CanBus` (SocketCAN, or the simulator's bus) and this module
does what the adapter did: ISO-TP in both directions, flow control, "response pending". Everything a
caller can send still passes the guard, because the public methods (`query`, `uds`, `uds_scan`) are
`ObdLink`'s; `_raw_frames` is for tp20.py only, after `tp20.check_frame`, exactly as on the ELM327.
"""

import time

from obd2tool import isotp
from obd2tool.canbus import CanBus, matches
from obd2tool.errors import LinkError
from obd2tool.isotp import Frame
from obd2tool.link import ObdLink

PENDING_MS = 5000      # how long a module may take after "response pending" (ISO 14229-2 P2* default)


class CanLink(ObdLink):
    def __init__(self, bus: CanBus, bits29: bool = False, timeout_ms: int = 200):
        self.bus, self.bits29, self.timeout_ms = bus, bits29, timeout_ms

    def _recv(self, deadline: float) -> Frame | None:
        """The next frame, or None once `deadline` has passed. A simulated bus never has more to give
        than what is queued, so its None ends the wait at once."""
        while True:
            f = self.bus.recv(max(0.0, deadline - time.monotonic()))
            if f is not None or self.bus.simulated or time.monotonic() >= deadline:
                return f

    # --- sending ---
    def _send_message(self, tx: int, payload: bytes, accept, timeout_ms: int, early: list[Frame]) -> None:
        """One ISO-TP message to `tx`, frames padded to 8 bytes (ISO 15765-4). A long message waits for
        the receiver's flow control and honours its block size and separation time. Frames from accepted
        ids that arrive meanwhile are kept in `early`."""
        frames = isotp.encode(payload)
        self.bus.send(tx, frames[0].ljust(8, b"\x00"))
        rest = frames[1:]
        while rest:
            fc = self._flow_control(accept, timeout_ms, early)
            block, st = fc[1], fc[2]
            gap = st / 1000 if st <= 0x7F else (st - 0xF0) / 10000 if 0xF1 <= st <= 0xF9 else 0.127
            n = len(rest) if block == 0 else block
            for f in rest[:n]:
                if gap:
                    time.sleep(gap)
                self.bus.send(tx, f.ljust(8, b"\x00"))
            rest = rest[n:]

    def _flow_control(self, accept, timeout_ms: int, early: list[Frame]) -> bytes:
        deadline = time.monotonic() + max(timeout_ms, 1000) / 1000
        while True:
            f = self._recv(deadline)
            if f is None:
                raise LinkError("No flow control from the module for a long request")
            if not accept(f.can_id) or not f.data:
                continue
            if f.data[0] >> 4 != 3:
                early.append(f)
                continue
            if len(f.data) < 3 or f.data[0] & 0x0F == 2:
                raise LinkError(f"The module refused a long request (flow control {f.data.hex(' ')})")
            if f.data[0] & 0x0F == 1:      # wait
                deadline = time.monotonic() + 1.0
                continue
            return f.data

    # --- receiving ---
    def _collect(self, accept, fc_id, timeout_ms: int, single: bool, frames: list[Frame]) -> dict[int, bytes]:
        """Frames from accepted ids until the bus has been quiet for `timeout_ms` (several ECUs may
        answer a broadcast), or, when `single`, until one sender's message is whole. A first frame gets
        our flow control on `fc_id(sender)`; "response pending" extends the wait."""
        by_id: dict[int, list[Frame]] = {}
        quiet = timeout_ms / 1000
        deadline = time.monotonic() + quiet

        def take(f: Frame) -> bool:
            nonlocal deadline
            if not f.data or f.data[0] >> 4 == 3:
                return False
            by_id.setdefault(f.can_id, []).append(f)
            if f.data[0] >> 4 == 1:
                self.bus.send(fc_id(f.can_id), bytes([0x30, 0x00, 0x00]).ljust(8, b"\x00"))
            wait = PENDING_MS / 1000 if isotp.is_pending(f.data) else quiet
            deadline = max(deadline, time.monotonic() + wait)
            return single and isotp.complete(by_id[f.can_id])

        done = any([take(f) for f in frames])
        while not done:
            f = self._recv(deadline)
            if f is None:
                break
            if accept(f.can_id):
                done = take(f)
        return isotp.reassemble([f for fs in by_id.values() for f in fs])

    def _drain(self) -> None:
        """Drop what is already waiting (other traffic, late answers) before a new request."""
        for _ in range(4096):
            if self.bus.recv(0) is None:
                return

    # --- ObdLink ---
    def _query(self, service: int, data: bytes) -> dict[int, bytes]:
        if self.bits29:
            tx, accept = 0x18DB33F1, lambda i: i & 0x1FFFFF00 == 0x18DAF100
            fc_id = lambda rx: 0x18DA00F1 | ((rx & 0xFF) << 8)
        else:
            tx, accept, fc_id = 0x7DF, lambda i: 0x7E8 <= i <= 0x7EF, lambda rx: rx - 8
        self._drain()
        early: list[Frame] = []
        self._send_message(tx, bytes([service]) + data, accept, self.timeout_ms, early)
        return self._collect(accept, fc_id, self.timeout_ms, False, early)

    def _physical(self, tx: int, rx_filter: str, payload: bytes, timeout_ms: int | None) -> dict[int, bytes]:
        accept = lambda i: matches(rx_filter, i)
        self._drain()
        early: list[Frame] = []
        self._send_message(tx, payload, accept, timeout_ms or self.timeout_ms, early)
        return self._collect(accept, lambda rx: tx, timeout_ms or self.timeout_ms, "X" not in rx_filter.upper(), early)

    def _raw_frames(self, send_id: int, rx_filter: str, frame: bytes, timeout_ms: int) -> list[Frame]:
        """Send one CAN frame exactly as given and return the matching frames that arrive until the bus
        has been quiet for `timeout_ms`. Only tp20.py calls this, after its own guard."""
        self.bus.send(send_id, frame)
        out: list[Frame] = []
        deadline = time.monotonic() + timeout_ms / 1000
        while True:
            f = self._recv(deadline)
            if f is None:
                return out
            if matches(rx_filter, f.can_id):
                out.append(f)
                deadline = time.monotonic() + timeout_ms / 1000

    def _send_frame(self, can_id: int, data: bytes) -> None:
        self.bus.send(can_id, data)

    def listen(self, can_id: int, seconds: float) -> list[tuple[float, Frame]]:
        out: list[tuple[float, Frame]] = []
        deadline = time.monotonic() + seconds
        while (f := self._recv(deadline)) is not None:
            if f.can_id == can_id:
                out.append((time.monotonic(), f))
        return out

    def describe(self) -> dict[str, str]:
        bits = 29 if self.bits29 else 11
        return {"adapter": f"raw CAN ({self.bus.name})", "device": self.bus.name, "voltage": "(not measured)",
                "protocol": f"ISO 15765-4 CAN ({bits} bit ID), bit rate set on the interface",
                "memory": "none (no adapter settings)"}

    def close(self) -> None:
        self.bus.close()
