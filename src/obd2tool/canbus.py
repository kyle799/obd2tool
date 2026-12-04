"""CAN buses for the raw CAN link (ADR-0028): frames in and out, nothing else.

- `SocketCanBus`: a Linux SocketCAN interface (`can0`, a USB CAN adapter, `vcan0`), standard library only.
- `SimBus`: the simulator's modules on a made-up bus, answering frame by frame with their own ISO-TP
  (flow control included), plus any background traffic and bus-message models it is given.

A bus has no guard: the guard is in `ObdLink` (canlink.CanLink) and `tp20.check_frame`, as for the ELM327.
Only canlink.py and buscap.py use a bus; a `listen_only` bus refuses every send.
"""

import socket
import struct
import time
from abc import ABC, abstractmethod
from collections import deque

from obd2tool import isotp
from obd2tool.errors import LinkError
from obd2tool.isotp import Frame

EFF_FLAG = 0x80000000      # linux/can.h: extended (29-bit) frame
RTR_FLAG = 0x40000000
ERR_FLAG = 0x20000000
_FMT = "=IB3x8s"           # struct can_frame


def matches(rx_filter: str, can_id: int) -> bool:
    """`rx_filter` is hex digits with X for any digit (3 digits: an 11-bit id, 8: a 29-bit id)."""
    text = f"{can_id:0{len(rx_filter)}X}"
    return len(text) == len(rx_filter) and all(p in ("X", c) for p, c in zip(rx_filter.upper(), text))


class CanBus(ABC):
    name = "can"
    listen_only = False
    simulated = False      # True: recv() never waits; None means nothing more will come

    def send(self, can_id: int, data: bytes) -> None:
        if self.listen_only:
            raise LinkError(f"{self.name} is open listen-only: nothing is sent")
        if len(data) > 8 or can_id > 0x1FFFFFFF:
            raise LinkError(f"Not a classic CAN frame: {can_id:X}#{data.hex()}")
        self._send(can_id, bytes(data))

    @abstractmethod
    def _send(self, can_id: int, data: bytes) -> None: ...

    @abstractmethod
    def recv(self, timeout: float) -> Frame | None:
        """The next frame, or None when none arrives within `timeout` seconds."""

    def close(self) -> None:
        pass


class SocketCanBus(CanBus):
    """Ids above 0x7FF are sent as 29-bit frames. The bit rate, and a controller-level listen-only mode,
    are set on the interface outside this tool (`ip link set can0 type can bitrate 500000 [listen-only on]`).
    """

    def __init__(self, channel: str, listen_only: bool = False):
        self.name, self.listen_only = channel, listen_only
        if not hasattr(socket, "AF_CAN"):
            raise LinkError("This system has no SocketCAN (Linux only).")
        try:
            self.sock = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)
            self.sock.bind((channel,))
        except OSError as e:
            raise LinkError(f"Can't open CAN interface {channel}: {e}") from None

    def _send(self, can_id: int, data: bytes) -> None:
        flags = EFF_FLAG if can_id > 0x7FF else 0
        try:
            self.sock.send(struct.pack(_FMT, can_id | flags, len(data), data.ljust(8, b"\x00")))
        except OSError as e:
            raise LinkError(f"{self.name}: send failed: {e}") from None

    def recv(self, timeout: float) -> Frame | None:
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            self.sock.settimeout(max(0.0005, deadline - time.monotonic()))
            try:
                raw = self.sock.recv(16)
            except (TimeoutError, BlockingIOError):
                return None
            except OSError as e:
                raise LinkError(f"{self.name}: receive failed: {e}") from None
            can_id, dlc, data = struct.unpack(_FMT, raw)
            if can_id & (RTR_FLAG | ERR_FLAG):
                if time.monotonic() >= deadline:
                    return None
                continue
            return Frame(can_id & 0x1FFFFFFF, data[: min(dlc, 8)])

    def close(self) -> None:
        self.sock.close()


class SimBus(CanBus):
    """The simulator's modules on a bus. Everything is made up (sim.py).

    - `uds`: sim.UdsModule list. Each answers OBD broadcasts (if `obd`) and requests to its `tx`, with
      real ISO-TP: a long answer waits for the tester's flow control, a long request gets one.
    - `elm`: a sim.SimElm327 whose VW TP2.0 modules are reached through its raw-frame model.
    - `nodes`: objects with `on_frame(can_id, data) -> list[Frame]` (bus-message models, busmsg.py).
    - `traffic`: frames that are simply there to be received (a capture played back), before any answer.
    `sent` lists every frame the tester sent.
    """

    name = "sim"
    simulated = True

    def __init__(self, uds=(), elm=None, nodes=(), traffic=(), bits29: bool = False):
        self.uds, self.elm, self.nodes = list(uds), elm, list(nodes)
        self.queue: deque[Frame] = deque(traffic)
        self.sent: list[Frame] = []
        self.broadcast = 0x18DB33F1 if bits29 else 0x7DF
        self._waiting: dict[int, list[bytes]] = {}       # module tx -> consecutive frames held for flow control
        self._incoming: dict[int, tuple[int, bytearray]] = {}   # module tx -> (length, bytes so far)

    def _answer(self, module, payload) -> None:
        if payload is None:
            return
        if isinstance(payload, list):        # several messages: "response pending" first (sim.Bootloader)
            for one in payload[:-1]:
                self.queue.append(Frame(module.rx, isotp.encode(one)[0].ljust(8, b"\x00")))
            payload = payload[-1]
        frames = [f.ljust(8, b"\x00") for f in isotp.encode(payload)]
        self.queue.append(Frame(module.rx, frames[0]))
        if len(frames) > 1:
            self._waiting[module.tx] = frames[1:]

    def _send(self, can_id: int, data: bytes) -> None:
        self.sent.append(Frame(can_id, data))
        for node in self.nodes:
            self.queue.extend(node.on_frame(can_id, data))
        if self.elm is not None and (can_id == 0x200 or self.elm._chan is not None and can_id == self.elm._chan.listen):
            from obd2tool.elm327 import parse_frame
            self.elm.header, self.elm.cra = can_id, None
            self.queue.extend(parse_frame(ln) for ln in self.elm._raw(data) if ln)
            return
        if not data:
            return
        kind = data[0] >> 4
        for m in self.uds:
            if can_id == self.broadcast and m.obd and kind == 0:
                self._answer(m, m.handle_obd(data[1 : 1 + (data[0] & 0x0F)]))
            if can_id != m.tx:
                continue
            if kind == 0:
                self._answer(m, m.handle(data[1 : 1 + (data[0] & 0x0F)]))
            elif kind == 1:                      # first frame of a long request: send flow control
                self._incoming[m.tx] = (((data[0] & 0x0F) << 8) | data[1], bytearray(data[2:]))
                self.queue.append(Frame(m.rx, bytes([0x30, 0x00, 0x00]).ljust(8, b"\x00")))
            elif kind == 2 and m.tx in self._incoming:
                length, got = self._incoming[m.tx]
                got += data[1:]
                if len(got) >= length:
                    del self._incoming[m.tx]
                    self._answer(m, m.handle(bytes(got[:length])))
            elif kind == 3 and data[0] & 0x0F == 0:   # flow control "continue": the rest of the answer
                self.queue.extend(Frame(m.rx, f) for f in self._waiting.pop(m.tx, []))

    def recv(self, timeout: float) -> Frame | None:
        return self.queue.popleft() if self.queue else None
