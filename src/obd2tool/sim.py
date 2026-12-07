"""A simulated ELM327 with simulated modules behind it: UDS modules (physical addressing, ISO-TP) and
VW TP2.0 modules carrying KWP2000. For tests and for developing without a car (ADR-0007 section 1).

Every value here is made up. It answers the AT commands obd2tool uses, keeps the header, receive filter,
flow control and formatting settings like the adapter does, and records every command it was sent.
"""

import hashlib
from dataclasses import dataclass, field

from obd2tool import keys
from obd2tool.obd import SINCE_CLEAR_PIDS


def _frames(can_id: int, payload: bytes) -> list[bytes]:
    if len(payload) <= 7:
        return [bytes([len(payload)]) + payload]
    out = [bytes([0x10 | (len(payload) >> 8), len(payload) & 0xFF]) + payload[:6]]
    rest, seq = payload[6:], 1
    while rest:
        out.append(bytes([0x20 | seq]) + rest[:7])
        rest, seq = rest[7:], (seq + 1) & 0x0F
    return out


@dataclass
class Regen:
    """A made-up DPF regeneration for the practice car (ADR-0036). Starting one of `rids` (UDS 31 01) runs
    it until it is stopped (31 02); each read of PID 8B while it runs lowers the soot load and raises the
    filter temperatures, which PIDs 8B, 7C and 78 report. Every number is invented to make the display
    move: it models no vehicle and no real regeneration."""
    rids: tuple[int, ...]
    soot_pct: float = 90.0
    temp_c: float = 220.0

    def answer(self, pid: int, running: bool) -> bytes | None:
        if pid == 0x8B:
            if running:
                self.soot_pct, self.temp_c = max(0.0, self.soot_pct - 15), min(620.0, self.temp_c + 120)
            else:
                self.temp_c = max(220.0, self.temp_c - 60)
            # A: supported fields (regeneration status, trigger); B bit 0: in progress; C: trigger, 100/255 %.
            return bytes([0x11, 0x01 if running else 0x00, round(self.soot_pct * 2.55)]) + bytes(4)
        t = lambda c: round((c + 40) * 10).to_bytes(2, "big")     # 0.1 °C steps, offset -40
        if pid == 0x7C:                                           # filter inlet and outlet, bank 1
            return b"\x03" + t(self.temp_c) + t(self.temp_c - 30) + bytes(4)
        if pid == 0x78:                                           # exhaust gas temperature, bank 1 sensor 1
            return b"\x01" + t(self.temp_c + 50) + bytes(6)
        return None


@dataclass
class ParkingBrake:
    """A made-up electric parking brake for the practice car (ADR-0040). Routine `open_rid` (UDS 31 01) puts
    the made-up calipers in the service position, `close_rid` closes them again (refused with
    conditionsNotCorrect when they are not open); identifier `state_did` reads 01 open, 00 closed. It models
    no vehicle and no real parking brake."""
    open_rid: int = 0x0B01
    close_rid: int = 0x0B02
    state_did: int = 0x0B00
    open: bool = False

    def handle(self, req: bytes) -> bytes | None:
        if req[:1] == b"\x31" and len(req) >= 4 and req[1] == 0x01:
            rid = int.from_bytes(req[2:4], "big")
            if rid == self.close_rid and not self.open:
                return b"\x7f\x31\x22"
            if rid in (self.open_rid, self.close_rid):
                self.open = rid == self.open_rid
                return b"\x71" + req[1:4]
        if req[:1] == b"\x22" and len(req) == 3 and int.from_bytes(req[1:3], "big") == self.state_did:
            return b"\x62" + req[1:3] + (b"\x01" if self.open else b"\x00")
        return None


@dataclass
class UdsModule:
    tx: int                       # id it listens on
    rx: int                       # id it answers from
    dids: dict[int, bytes] = field(default_factory=dict)
    dtcs: list[tuple[bytes, int]] = field(default_factory=list)   # (3-byte code, status)
    obd: bool = False             # answers OBD-II broadcast requests
    speed: int = 0                # km/h, PID 0D
    rpm: int = 0                  # PID 0C
    vin: bytes = b""              # 09 02
    readiness: bytes = b""        # bytes B, C, D of PID 01 (monitors); empty: no answer to 01 01
    advertise: bool = False       # list what it answers in the 01 00 and 09 00 bitmaps (else all zero, no 09 00)
    needs_extended: bool = False  # refuse 22 until 10 03
    refuse_read: dict[int, int] = field(default_factory=dict)   # identifier -> the code it refuses a read with
    locked: set[int] = field(default_factory=set)   # identifiers that want security access to be written
    refuse_write: dict[int, int] = field(default_factory=dict)  # identifier -> the code it refuses a write with
    outputs: dict[int, bytes] = field(default_factory=dict)    # controllable outputs: id -> the module's own state
    driven: dict[int, bytes] = field(default_factory=dict)     # outputs under tester control right now
    routines: dict[int, bytes] = field(default_factory=dict)   # routine id -> its result
    running: set[int] = field(default_factory=set)
    history: list[bytes] = field(default_factory=list)         # every 2F and 31 request, in order
    extended: bool = False
    # Service 06 (ADR-0035): MID -> its records after the 46, each MID TID UASID VALUE MIN MAX (9 bytes).
    tests06: dict[int, bytes] = field(default_factory=dict)
    pids: dict[int, bytes] = field(default_factory=dict)      # more service 01 answers: PID -> data after it
    regen: Regen | None = None                                 # ADR-0036
    # Service 02, frame 0: PID -> data after `42 PID 00`; PID 02 is the code that stored the frame. Empty:
    # no frame (the bitmaps answer all zero). Service 04 erases it.
    freeze: dict[int, bytes] = field(default_factory=dict)
    parking_brake: ParkingBrake | None = None                  # ADR-0040
    # ADR-0049: a module that speaks KWP2000 on plain ISO-TP: every physical request goes to this KWP
    # logic (a UDS read gets serviceNotSupported), OBD broadcasts are still answered above.
    kwp: "Tp20Module | None" = None

    def _service06(self, mid: int) -> bytes | None:
        if mid % 0x20 == 0:           # the support bitmap: listed MIDs, and bit 0 when more follow
            bits = 0
            for i in range(1, 0x21):
                if mid + i in self.tests06 or (i == 0x20 and any(m > mid + 0x20 for m in self.tests06)):
                    bits |= 1 << (32 - i)
            return b"\x46" + bytes([mid]) + bits.to_bytes(4, "big")
        if mid in self.tests06:
            return b"\x46" + self.tests06[mid]
        return None

    def handle_obd(self, req: bytes) -> bytes | None:
        """SAE J1979 broadcast requests, from the same made-up state."""
        two = lambda bit: b"".join(c[:2] for c, st in self.dtcs if st & bit)
        if len(req) == 2 and req[0] == 0x06 and self.tests06:
            return self._service06(req[1])
        if len(req) == 3 and req[0] == 0x02 and req[2] == 0x00 and self.obd:
            pid = req[1]
            if pid % 0x20 == 0:       # the support bitmap of frame 0, as for service 01
                bits = 0
                for i in range(1, 0x21):
                    if pid + i in self.freeze or (i == 0x20 and any(p > pid + 0x20 for p in self.freeze)):
                        bits |= 1 << (32 - i)
                return b"\x42" + req[1:] + bits.to_bytes(4, "big")
            return b"\x42" + req[1:] + self.freeze[pid] if pid in self.freeze else None
        if req == b"\x01\x00":      # PIDs 0C and 0D, and 01 when there is readiness
            bits = (0x00180000 | (0x80000000 if self.readiness else 0)) if self.advertise else 0
            return b"\x41\x00" + bits.to_bytes(4, "big")
        if req == b"\x09\x00" and self.advertise and self.vin:
            return b"\x49\x00\x40\x00\x00\x00"   # infotype 02
        if req == b"\x01\x01" and self.readiness:
            stored = len(two(0x08)) // 2
            return bytes([0x41, 0x01, (0x80 if stored else 0) | stored]) + self.readiness
        if req == b"\x01\x0c":
            return b"\x41\x0c" + (self.rpm * 4).to_bytes(2, "big")
        if req == b"\x01\x0d":
            return bytes([0x41, 0x0D, self.speed])
        if len(req) == 2 and req[0] == 0x01:
            data = self.regen.answer(req[1], bool(self.running & set(self.regen.rids))) if self.regen else None
            data = data if data is not None else self.pids.get(req[1])
            if data is not None:
                return b"\x41" + req[1:2] + data
        if req in (b"\x03", b"\x07"):
            codes = two(0x08 if req == b"\x03" else 0x04)
            return bytes([req[0] + 0x40, len(codes) // 2]) + codes
        if req == b"\x04":
            self.dtcs.clear()
            self.freeze.clear()
            for pid in SINCE_CLEAR_PIDS:     # the counters a clear restarts
                if pid in self.pids:
                    self.pids[pid] = bytes(len(self.pids[pid]))
            if self.readiness:   # every supported monitor back to "not complete"
                b, c, _ = self.readiness
                self.readiness = bytes([(b & 0x0F) | ((b & 0x07) << 4), c, c])
            return b"\x44"
        if req == b"\x09\x02" and self.vin:
            return b"\x49\x02\x01" + self.vin
        return None

    def handle(self, req: bytes) -> bytes | None:
        if self.kwp is not None:
            return self.kwp.kwp(req)
        sid = req[0]
        if sid == 0x3E:
            return None if len(req) > 1 and req[1] == 0x80 else b"\x7e\x00"
        if sid == 0x10 and req[1:] in (b"\x01", b"\x03"):
            self.extended = req[1] == 0x03
            return b"\x50" + req[1:] + b"\x00\x32\x01\xf4"
        if sid == 0x14 and req[1:] == b"\xff\xff\xff":
            self.dtcs.clear()
            return b"\x54"
        if sid in (0x2F, 0x31):
            self.history.append(req)
        if self.parking_brake:
            answer = self.parking_brake.handle(req)
            if answer is not None:
                return answer
        if sid == 0x2F and len(req) >= 4:
            did, param = int.from_bytes(req[1:3], "big"), req[3]
            if did not in self.outputs:
                return b"\x7f\x2f\x31"
            if param == 0x03 and len(req) == 4:
                return b"\x7f\x2f\x13"
            if param == 0x03:
                self.driven[did] = req[4:]
            else:
                self.driven.pop(did, None)
            return b"\x6f" + req[1:4] + self.driven.get(did, self.outputs[did])
        if sid == 0x31 and len(req) >= 4:
            action, rid = req[1], int.from_bytes(req[2:4], "big")
            if rid not in self.routines:
                return b"\x7f\x31\x31"
            if action == 0x01:
                self.running.add(rid)
            elif action == 0x02:
                self.running.discard(rid)
            return b"\x71" + req[1:4] + (self.routines[rid] if action == 0x03 else b"")
        if sid == 0x2E and len(req) > 3:
            did = int.from_bytes(req[1:3], "big")
            if did not in self.dids:
                return b"\x7f\x2e\x31"
            if did in self.locked:
                return b"\x7f\x2e\x33"
            if did in self.refuse_write:
                return bytes([0x7F, 0x2E, self.refuse_write[did]])
            self.dids[did] = req[3:]
            return b"\x6e" + req[1:3]
        if sid == 0x22 and self.needs_extended and not self.extended:
            return b"\x7f\x22\x7f"
        if sid == 0x22 and len(req) == 3:
            did = int.from_bytes(req[1:3], "big")
            if did in self.refuse_read:
                return bytes([0x7F, 0x22, self.refuse_read[did]])
            if did in self.dids:
                return b"\x62" + req[1:3] + self.dids[did]
            return b"\x7f\x22\x31"
        if sid == 0x19 and len(req) == 3 and req[1] == 0x02:
            body = b"".join(code + bytes([st]) for code, st in self.dtcs if st & req[2])
            return b"\x59\x02\xff" + body
        return bytes([0x7F, sid, 0x11])


@dataclass
class Tp20Module:
    address: int
    listen: int                   # the id it listens on after channel setup
    ident: bytes = b""            # 1A 9B answer data
    dtcs: list[tuple[int, int]] = field(default_factory=list)
    blocks: dict[int, bytes] = field(default_factory=dict)
    needs_session: bool = False   # refuse reads until 10 89
    block_size: int = 0x0F
    t1: int = 0x8A                # its A1 timings: T1 (ACK timeout) and T3 (frame interval), TP2.0 coding
    t3: int = 0x4A
    session: bool = False         # reset when a channel is set up
    functions: bytes | None = None   # answer data to the supported-functions query 31 B8 00 00
    # A module that speaks UDS inside TP2.0 (ADR-0025): its identifiers; KWP reads get serviceNotSupported.
    uds_dids: dict[int, bytes] | None = None
    uds_dtcs: list[tuple[bytes, int]] = field(default_factory=list)
    requests: list[bytes] = field(default_factory=list)   # every complete request received, in order

    def kwp(self, req: bytes) -> bytes:
        sid = req[0]
        if self.uds_dids is not None:
            return self._uds(req)
        if req == b"\x10\x89":
            self.session = True
            return b"\x50\x89"
        if self.needs_session and not self.session and sid != 0x3E:
            return bytes([0x7F, sid, 0x80])
        if req == b"\x31\xb8\x00\x00" and self.functions is not None:
            return b"\x71\xb8" + self.functions
        if req == b"\x14\xff\x00":
            self.dtcs.clear()
            return b"\x54\xff\x00"
        if sid == 0x1A and req[1:] == b"\x9b":
            return b"\x5a\x9b" + self.ident
        if sid == 0x18:
            return b"\x58" + bytes([len(self.dtcs)]) + b"".join(
                c.to_bytes(2, "big") + bytes([s]) for c, s in self.dtcs)
        if sid == 0x21 and len(req) == 2 and req[1] in self.blocks:
            return b"\x61" + req[1:2] + self.blocks[req[1]]
        return bytes([0x7F, sid, 0x11])

    def _uds(self, req: bytes) -> bytes:
        sid = req[0]
        if sid == 0x22 and len(req) == 3:
            did = int.from_bytes(req[1:3], "big")
            if did in self.uds_dids:
                return b"\x62" + req[1:3] + self.uds_dids[did]
            return b"\x7f\x22\x31"
        if req[:2] == b"\x19\x02":
            return b"\x59\x02\xff" + b"".join(code + bytes([st]) for code, st in self.uds_dtcs)
        if req[:1] == b"\x10":
            return b"\x50" + req[1:2]
        return bytes([0x7F, sid, 0x11])


@dataclass
class Faults:
    """TP2.0 trouble on purpose, for tests (ADR-0038): deterministic, the random part from `seed`. Modelled on
    what the 2009 Q7's modules did on 2026-12-03 (docs/status.md F25). Counts are used up as they happen;
    request and frame numbers count from the start of the simulated session."""
    seed: int = 0
    ignore_setups: int = 0        # the next N channel setups get no answer
    ignore_params: int = 0        # the next N parameter requests (A0) get none; the module drops the channel
    drop_rate: float = 0.0        # chance that a data frame the module sends is lost on the way
    drop_frames: tuple = ()       # numbers (from 0) of the module's data frames that are lost, repeats counted
    lose_frames: int = 0          # the next N data frames of the tester never reach the module: no ACK, nothing done
    drop_acks: int = 0            # the module's next N ACKs are lost; the frames were received and handled
    late_acks: int = 0            # the module's next N ACKs come with its answer to the tester's next frame
    slow_polls: int = 0           # each answer message is held until this many channel tests came
    pending: int = 0              # "response pending" (7F xx 78) this many times before each answer
    close_on: tuple = ()          # request numbers (from 1): the module carries it out, then closes (A8)
    silent_tests: int = 0         # the next N channel tests (A3) get no answer
    repeats: int = 2              # an unacknowledged frame is repeated this often, then the module closes (Q7)

    def __post_init__(self):
        import random
        self.rng = random.Random(self.seed)


class SimElm327:
    def __init__(self, uds: list[UdsModule] = (), tp20: list[Tp20Module] = (), faults: Faults | None = None,
                 protocol: str = "6"):
        self.uds = list(uds)
        # ADR-0050: the protocol the search finds, and the one in use (ATTP). A module only hears and answers
        # ids of the protocol's length; the priority bits (ATCP) and a 3-byte ATSH make a 29-bit header.
        self.obd_protocol = protocol
        self.protocol = protocol
        self.cp = 0x18
        self.tp20 = {m.address: m for m in tp20}
        self.faults = faults
        self.sent: list[str] = []
        self.header = 0x18DB33F1 if protocol in ("7", "9") else 0x7DF
        self.cra: str | None = None
        self.caf = True
        # TP2.0 state of the open channel
        self._chan: Tp20Module | None = None
        self._rx_seq = 0
        self._tx_seq = 0
        self._in = bytearray()
        self._out: list[tuple[int, bytes]] = []   # data frames of the current message still to send
        self._msgs: list[bytes] = []              # messages still to send after the current one
        self._hold = 0                            # channel tests until the next message leaves
        self._await: list = []                    # [frame, repeats left] the module wants an ACK for
        self._late: list[bytes] = []              # ACKs held back by `late_acks`
        self._requests = 0                        # complete requests received (Faults.close_on)
        self._data_sent = 0                       # data frames the module sent (Faults.drop_frames)
        # ADR-0048: frames the made-up bus carries, printed by ATMA; `overflow_every` makes the adapter stop
        # with BUFFER FULL after that many lines, as a real one does on a busy bus. All made up.
        self.traffic: list[tuple[int, bytes]] = getattr(self, "traffic", [])
        self.overflow_every: int = getattr(self, "overflow_every", 0)
        self._monitored = getattr(self, "_monitored", 0)
        # ADR-0051: a made-up steering column switch: with `cruise_counter` set, every ATMA filtered on 23A
        # prints five of its button messages (no button), the counter running on; frames sent on 23A land in
        # `bus_sent`.
        self.cruise_counter: int | None = getattr(self, "cruise_counter", None)
        self.bus_sent: list[bytes] = getattr(self, "bus_sent", [])

    def close(self) -> None:
        pass

    def _passes(self, can_id: int) -> bool:
        if self.cra is None:
            return True
        text = f"{can_id:0{len(self.cra)}X}"
        return len(text) == len(self.cra) and all(p in ("X", c) for p, c in zip(self.cra, text))

    def _line(self, can_id: int, data: bytes, pad: bool) -> str | None:
        if not self._passes(can_id):
            return None
        data = data.ljust(8, b"\x00") if pad else data
        head = f"{can_id:03X}" if can_id <= 0x7FF else " ".join(f"{b:02X}" for b in can_id.to_bytes(4, "big"))
        return " ".join([head] + [f"{b:02X}" for b in data])

    def request(self, cmd: str, timeout: float = 5.0) -> list[str]:
        key = cmd.replace(" ", "").upper()
        self.sent.append(key)
        if key.startswith("AT"):
            return self._at(key[2:])
        data = bytes.fromhex(key)
        lines = self._raw(data) if not self.caf else self._isotp(data)
        lines = [ln for ln in lines if ln]
        return lines or ["NO DATA"]

    def _at(self, body: str) -> list[str]:
        if body == "Z":
            self.__init__(self.uds, self.tp20.values(), self.faults, self.obd_protocol)
            self.sent = []
            return ["ELM327 v1.5"]
        if body == "DPN":
            return [f"A{self.protocol}"]
        if body.startswith("TP"):
            self.protocol = body[2:]
        elif body.startswith("CP"):
            self.cp = int(body[2:], 16)
        if body in ("I",):
            return ["ELM327 v1.5"]
        if body == "@1":
            return ["SIMULATED ADAPTER"]
        if body == "RV":
            return ["12.4V"]
        if body.startswith("SH"):
            value = int(body[2:], 16)
            self.header = (self.cp << 24) | value if len(body) == 8 else value
        elif body == "CRA":
            self.cra = None
        elif body.startswith("CRA"):
            self.cra = body[3:]
        elif body in ("CAF0", "CAF1"):
            self.caf = body == "CAF1"
        return ["OK"]

    def monitor(self, cmd: str, seconds: float, on_line) -> bool:
        """ATMA on the made-up bus (ADR-0048): every traffic frame once; True if it stopped by itself."""
        self.sent.append(cmd.replace(" ", "").upper())
        if self.cruise_counter is not None and self.cra == "23A":   # only when listening for it
            from obd2tool.buttons import CRUISE_BUTTONS, frame
            for _ in range(5):
                self.cruise_counter = (self.cruise_counter + 1) & 0xF
                line = self._line(CRUISE_BUTTONS, frame(0, self.cruise_counter), False)
                if line:
                    on_line(line)
        printed = 0
        while self._monitored < len(self.traffic):
            can_id, data = self.traffic[self._monitored]
            self._monitored += 1
            line = self._line(can_id, data, False)
            if line:
                on_line(line)
                printed += 1
            if self.overflow_every and printed >= self.overflow_every and self._monitored < len(self.traffic):
                on_line("BUFFER FULL")
                return True
        return False

    def _isotp(self, req: bytes) -> list[str]:
        out = []
        bits29 = self.protocol in ("7", "9")
        if (self.header > 0x7FF) != bits29:
            return out
        if self.header in (0x7DF, 0x18DB33F1):
            for m in self.uds:
                answer = m.handle_obd(req) if m.obd and (m.rx > 0x7FF) == bits29 else None
                if answer is not None:
                    out += [self._line(m.rx, f, True) for f in _frames(m.rx, answer)]
            return out
        for m in self.uds:
            if m.tx == self.header:
                answer = m.handle(req)
                # A list: several messages in a row ("response pending", then the answer; Bootloader).
                for one in answer if isinstance(answer, list) else [answer] if answer is not None else []:
                    out += [self._line(m.rx, f, True) for f in _frames(m.rx, one)]
        return out

    # --- VW TP2.0 in raw mode ---
    def _reset_channel(self, m: "Tp20Module | None") -> None:
        self._chan, self._rx_seq, self._tx_seq, self._in = m, 0, 0, bytearray()
        self._out, self._msgs, self._hold, self._await, self._late = [], [], 0, [], []

    def _raw(self, frame: bytes) -> list[str]:
        if self.header == 0x23A:
            self.bus_sent.append(frame)
            return []
        fx = self.faults
        if self.header == 0x200:
            m = self.tp20.get(frame[0])
            if m is None or frame[1] != 0xC0:
                return []
            if fx and fx.ignore_setups:
                fx.ignore_setups -= 1
                return []
            self._reset_channel(m)
            m.session = False
            answer = bytes([0x00, 0xD0, 0x00, 0x03, m.listen & 0xFF, m.listen >> 8, 0x01])
            return [self._line(0x200 + m.address, answer, False)]
        m = self._chan
        if m is None or self.header != m.listen:
            return []
        reply = lambda d: self._line(0x300, d, False)
        late, self._late = self._late, []
        op = frame[0]
        if op == 0xA0:
            if fx and fx.ignore_params:
                fx.ignore_params -= 1
                self._chan = None
                return []
            return [reply(bytes([0xA1, m.block_size, m.t1, 0xFF, m.t3, 0xFF]))]
        if op == 0xA8:
            self._reset_channel(None)
            return [reply(b"\xa8")]
        if op == 0xA3:
            if fx and fx.silent_tests:
                fx.silent_tests -= 1
                return [reply(a) for a in late]
            out = [reply(a) for a in late] + [reply(bytes([0xA1, m.block_size, m.t1, 0xFF, m.t3, 0xFF]))]
            if self._await:                       # our frame is still not acknowledged: repeat it, or give up
                f, left = self._await
                if left <= 0:
                    self._reset_channel(None)
                    return out + [reply(b"\xa8")]
                self._await[1] -= 1
                return out + self._emit([f], reply, repeat=True)
            if not self._out and self._msgs:
                if self._hold > 0:
                    self._hold -= 1
                if self._hold == 0:
                    out += self._release(reply)
            return out
        if op >> 4 == 0xB:            # the tester's ACK: the next block, or the next message
            self._await = []
            out = [reply(a) for a in late]
            if self._out:
                return out + self._emit(self._next_block(), reply)
            if self._msgs and self._hold == 0 and (fx is None or not fx.slow_polls):
                out += self._release(reply)
            return out
        kind, seq = op >> 4, op & 0x0F
        if kind > 3:
            return []
        if fx and fx.lose_frames:
            fx.lose_frames -= 1
            return [reply(a) for a in late]
        out = [reply(a) for a in late]
        if seq != self._rx_seq:
            back = (self._rx_seq - seq) & 0x0F
            if 1 <= back <= m.block_size and not kind & 0x2:   # a block sent again: ACK it again, use it once
                out += self._ack(reply)
            return out
        self._rx_seq = (self._rx_seq + 1) & 0x0F
        self._in += frame[1:]
        if not kind & 0x2:
            out += self._ack(reply)
        if kind & 0x1:
            length = int.from_bytes(self._in[:2], "big")
            req = bytes(self._in[2 : 2 + length])
            self._in = bytearray()
            self._requests += 1
            m.requests.append(req)
            answer = m.kwp(req)
            if fx and self._requests in fx.close_on:     # carried out, then the channel is closed
                self._reset_channel(None)
                return out + [reply(b"\xa8")]
            pending = bytes([0x7F, req[0], 0x78])
            self._msgs = [pending] * (fx.pending if fx else 0) + [answer]
            self._hold = fx.slow_polls if fx else 0
            if self._hold == 0:
                out += self._release(reply)
        return out

    def _ack(self, reply) -> list[str]:
        ack = bytes([0xB0 | self._rx_seq])
        fx = self.faults
        if fx and fx.drop_acks:
            fx.drop_acks -= 1
            return []
        if fx and fx.late_acks:
            fx.late_acks -= 1
            self._late.append(ack)
            return []
        return [reply(ack)]

    def _release(self, reply) -> list[str]:
        """The next message leaves: its first block now, the rest after each ACK."""
        message = self._msgs.pop(0)
        bs = self._chan.block_size
        body = len(message).to_bytes(2, "big") + message
        chunks = [body[i : i + 7] for i in range(0, len(body), 7)]
        self._out = []
        for i, c in enumerate(chunks):
            last = i == len(chunks) - 1
            k = 0x1 if last else (0x0 if (i + 1) % bs == 0 else 0x2)
            self._out.append((k, c))
        if self._msgs and self.faults:
            self._hold = self.faults.slow_polls
        return self._emit(self._next_block(), reply)

    def _emit(self, frames: list[bytes], reply, repeat: bool = False) -> list[str]:
        """Data frames onto the bus, some lost on the way (Faults). The last one, if it wants an ACK, is
        remembered so it can be repeated."""
        fx = self.faults
        out = []
        for f in frames:
            if not repeat and not f[0] >> 4 & 0x2:
                self._await = [f, fx.repeats if fx else 2]
            n, self._data_sent = self._data_sent, self._data_sent + 1
            if fx and (n in fx.drop_frames or (fx.drop_rate and fx.rng.random() < fx.drop_rate)):
                continue
            out.append(reply(f))
        return out

    def _next_block(self) -> list[bytes]:
        frames = []
        while self._out:
            k, c = self._out.pop(0)
            frames.append(bytes([(k << 4) | self._tx_seq]) + c)
            self._tx_seq = (self._tx_seq + 1) & 0x0F
            if not k & 0x2:           # this frame wants an ACK: wait for it
                break
        return frames


@dataclass
class FlashFaults:
    """Programming trouble on purpose, for tests (ADR-0043). Each is made up."""
    silent_after_blocks: int | None = None   # transfer interrupted: after this many download 36s, one gets no answer
    bad_counter_at: int | None = None        # the Nth download 36 is refused wrongBlockSequenceCounter (73), once
    fail_check: bool = False                 # check programming dependencies answers 01 (failed)
    pending: int = 1                         # "response pending" (7F 31 78) before each erase and check answer


BOOT_BASE = 0x8000
BOOT_SIZE = 0x1000


def bootloader_image(part: str = "SIM-BOOT-PART-01", software: str = "SIM-BOOT-SW-0001",
                     size: int = BOOT_SIZE) -> bytes:
    """A made-up application image for the simulator's bootloader: 16 bytes of part number and 16 of
    software number (ASCII, space padded) at its start, then bytes that follow from the software number.
    It is no real module's software."""
    head = part.encode().ljust(16)[:16] + software.encode().ljust(16)[:16]
    body = bytearray()
    seed = software.encode()
    while len(head) + len(body) < size:
        seed = hashlib.sha256(seed).digest()
        body += seed
    return bytes(head + body)[:size]


@dataclass
class Bootloader(UdsModule):
    """A made-up UDS module with a bootloader (ADR-0043): everything here is invented for the simulator and
    models no real module. Default, extended (03) and programming (02, only from extended) sessions;
    security access level 1 with the made-up `sim` key algorithm (keys.py), two wrong keys and it locks;
    erase (31 01 FF00 with an address record, or none for all of it), RequestDownload, TransferData with
    block sequence counter checks, RequestTransferExit, check programming dependencies (31 01 FF01: every
    erased byte written again), hard reset (11 01: the identity is taken from the new image after a check
    that passed); RequestUpload and ReadMemoryByAddress for reads once unlocked. Its flash `memory` really
    changes. Part and software numbers (F187, F189) are bytes 0-15 and 16-31 of the image."""
    base: int = BOOT_BASE
    memory: bytearray = field(default_factory=lambda: bytearray(bootloader_image()))
    max_block: int = 0x102                    # maxNumberOfBlockLength: 36, the counter and 256 data bytes
    algorithm: str = "sim"
    level: int = 1
    max_attempts: int = 2
    precheck_rid: int = 0x0203                # made up: "programming preconditions", answers 00
    faults: FlashFaults = field(default_factory=FlashFaults)
    session: int = 1
    unlocked: bool = False
    seed: bytes | None = None
    seeds: int = 0
    attempts: int = 0
    locked_out: bool = False
    written: bytearray = field(default_factory=bytearray)
    erased: list = field(default_factory=list)          # (start, end) offsets erased since the last check
    transfer: dict | None = None
    blocks: int = 0                                     # download TransferData requests received
    check_ok: bool = False
    requests: list = field(default_factory=list)        # every request, in order

    def __post_init__(self):
        self.written = bytearray(len(self.memory))
        self._identity_from_memory()

    def _identity_from_memory(self) -> None:
        self.dids[0xF187] = bytes(self.memory[0:16]).rstrip()
        self.dids[0xF189] = bytes(self.memory[16:32]).rstrip()

    def _range(self, record: bytes) -> tuple[int, int] | None:
        """(offset, size) inside memory from an address-and-length record, None if it is not inside."""
        if not record:
            return None
        a_len, s_len = record[0] & 0x0F, record[0] >> 4
        if len(record) != 1 + a_len + s_len or not a_len or not s_len:
            return None
        address = int.from_bytes(record[1:1 + a_len], "big")
        size = int.from_bytes(record[1 + a_len:], "big")
        offset = address - self.base
        if offset < 0 or size <= 0 or offset + size > len(self.memory):
            return None
        return offset, size

    def _no(self, sid: int, code: int) -> bytes:
        return bytes([0x7F, sid, code])

    def handle(self, req: bytes):
        self.requests.append(req)
        sid = req[0]
        if sid == 0x10 and req[1:] in (b"\x01", b"\x03", b"\x02"):
            if req[1] == 0x02 and self.session not in (2, 3):
                return self._no(0x10, 0x22)
            self.session, self.unlocked, self.seed, self.transfer = req[1], False, None, None
            return b"\x50" + req[1:2] + b"\x00\x32\x01\xf4"
        if sid == 0x27:
            return self._security(req)
        if sid == 0x31 and len(req) >= 4 and req[1] == 0x01:
            rid = int.from_bytes(req[2:4], "big")
            if rid == self.precheck_rid:
                return b"\x71\x01" + req[2:4] + b"\x00"
            if rid in (0xFF00, 0xFF01):
                if self.session != 2:
                    return self._no(0x31, 0x7F)
                if not self.unlocked:
                    return self._no(0x31, 0x33)
                return self._erase(req[4:]) if rid == 0xFF00 else self._check()
        if sid in (0x34, 0x35):
            return self._request_transfer(req)
        if sid == 0x36:
            return self._transfer_data(req)
        if sid == 0x37:
            if self.transfer is None:
                return self._no(0x37, 0x24)
            t, self.transfer = self.transfer, None
            if t["mode"] == "down" and t["pos"] != t["end"]:
                return self._no(0x37, 0x24)
            return b"\x77"
        if sid == 0x23:
            if not self.unlocked:
                return self._no(0x23, 0x33)
            where = self._range(req[1:])
            if where is None:
                return self._no(0x23, 0x31)
            off, size = where
            return b"\x63" + bytes(self.memory[off:off + size])
        if sid == 0x11 and req[1:] == b"\x01":
            self.session, self.unlocked, self.seed, self.transfer = 1, False, None, None
            if self.check_ok:
                self._identity_from_memory()
                self.check_ok = False
            return b"\x51\x01"
        return super().handle(req)

    def _security(self, req: bytes) -> bytes:
        if self.session not in (2, 3):
            return self._no(0x27, 0x7F)
        if len(req) < 2:
            return self._no(0x27, 0x13)
        if req[1] == self.level:
            if self.locked_out:
                return self._no(0x27, 0x37)
            if self.unlocked:
                return b"\x67" + req[1:2] + bytes(4)
            self.seeds += 1
            self.seed = hashlib.sha256(f"sim-seed-{self.seeds}".encode()).digest()[:4]
            return b"\x67" + req[1:2] + self.seed
        if req[1] == self.level + 1:
            if self.seed is None:
                return self._no(0x27, 0x24)
            expected = keys.key(self.algorithm, self.seed, self.level)
            self.seed = None
            if req[2:] == expected:
                self.unlocked, self.attempts = True, 0
                return b"\x67" + req[1:2]
            self.attempts += 1
            if self.attempts >= self.max_attempts:
                self.locked_out = True
                return self._no(0x27, 0x36)
            return self._no(0x27, 0x35)
        return self._no(0x27, 0x12)

    def _pending(self, answer: bytes, sid: int) -> list[bytes]:
        return [self._no(sid, 0x78)] * self.faults.pending + [answer]

    def _erase(self, record: bytes):
        where = (0, len(self.memory)) if not record else self._range(record)
        if where is None:
            return self._no(0x31, 0x31)
        off, size = where
        self.memory[off:off + size] = b"\xff" * size
        self.written[off:off + size] = bytes(size)
        self.erased.append((off, off + size))
        self.check_ok = False
        return self._pending(b"\x71\x01\xff\x00\x00", 0x31)

    def _check(self):
        ok = bool(self.erased) and all(all(self.written[s:e]) for s, e in self.erased) and not self.faults.fail_check
        self.check_ok = ok
        if ok:
            self.erased = []
        return self._pending(b"\x71\x01\xff\x01" + (b"\x00" if ok else b"\x01"), 0x31)

    def _request_transfer(self, req: bytes) -> bytes:
        sid = req[0]
        if sid == 0x34 and self.session != 2:
            return self._no(sid, 0x7F)
        if not self.unlocked:
            return self._no(sid, 0x33)
        if len(req) < 3 or req[1] != 0x00:
            return self._no(sid, 0x31)
        where = self._range(req[2:])
        if where is None:
            return self._no(sid, 0x31)
        off, size = where
        if sid == 0x34 and (any(self.written[off:off + size])
                            or not any(s <= off and off + size <= e for s, e in self.erased)):
            return self._no(sid, 0x70)            # not erased first: uploadDownloadNotAccepted
        self.transfer = {"mode": "down" if sid == 0x34 else "up", "pos": off, "end": off + size, "counter": 1}
        return bytes([sid + 0x40, 0x20]) + self.max_block.to_bytes(2, "big")

    def _transfer_data(self, req: bytes):
        if self.transfer is None or len(req) < 2:
            return self._no(0x36, 0x24)
        fx, t = self.faults, self.transfer
        if t["mode"] == "down":
            if fx.silent_after_blocks is not None and self.blocks == fx.silent_after_blocks:
                fx.silent_after_blocks = None     # the request never arrived: nothing changes
                return None
            self.blocks += 1
            if fx.bad_counter_at is not None and self.blocks == fx.bad_counter_at:
                fx.bad_counter_at = None
                return self._no(0x36, 0x73)
        counter = req[1]
        if counter == (t["counter"] - 1) & 0xFF and t.get("last") is not None:
            return b"\x76" + req[1:2] + (t["last"] if t["mode"] == "up" else b"")   # repeated: answered again
        if counter != t["counter"]:
            return self._no(0x36, 0x73)
        if t["mode"] == "down":
            data = req[2:]
            if len(req) > self.max_block or not data:
                return self._no(0x36, 0x13)
            if t["pos"] + len(data) > t["end"]:
                return self._no(0x36, 0x71)
            self.memory[t["pos"]:t["pos"] + len(data)] = data
            self.written[t["pos"]:t["pos"] + len(data)] = b"\x01" * len(data)
            t["pos"] += len(data)
            t["last"], out = b"", b""
        else:
            if t["pos"] >= t["end"]:
                return self._no(0x36, 0x24)
            n = min(self.max_block - 2, t["end"] - t["pos"])
            out = bytes(self.memory[t["pos"]:t["pos"] + n])
            t["pos"] += n
            t["last"] = out
        t["counter"] = (t["counter"] + 1) & 0xFF
        return b"\x76" + req[1:2] + out


PRACTICE_VIN = b"SIMVIN00000000000"   # not a possible VIN: real ones never contain the letter I


def practice_car() -> SimElm327:
    """The made-up car behind `--sim` (docs/operations.md, "Practice without an adapter"). It models no
    real vehicle: every identification value starts with "SIM", and the addresses, identifiers and codes
    follow the examples in the docs, not any car. A new one is made for every run."""
    engine = UdsModule(
        0x7E0, 0x7E8, obd=True, advertise=True, vin=PRACTICE_VIN,
        readiness=bytes.fromhex("076504"),     # spark ignition, 7 monitors, one not complete
        dtcs=[(bytes.fromhex("013300"), 0x0C), (bytes.fromhex("030100"), 0x04)],   # one stored, both pending
        dids={0xF187: b"SIM-ENGINE-0001", 0xF189: b"SIM-SW-0001", 0xF18C: b"SIM-SERIAL-0001",
              0xF190: PRACTICE_VIN, 0xF197: b"SIM PRACTICE ENGINE",
              0xF186: b"\x01", 0xF18A: b"SIM SUPPLIER", 0xF191: b"SIM-HW-0001",   # more for `sweep` to find
              0x0600: bytes.fromhex("0A0B0C"), 0x0601: b"\x01", 0x0602: b"\x00\x10",
              0x0620: b"\x00\x01"},                # for `backup --dids 0600-062F` to find (ADR-0034)
        refuse_read={0xF198: 0x33},            # refuses a read: wants security access
        locked={0x0601},                       # refuses a write: wants security access
        refuse_write={0x0620: 0x22},           # refuses a write: conditionsNotCorrect
        outputs={0x0100: b"\x00"}, routines={0x0203: b"\x00\x2a", 0x0A01: b"", 0x0A02: b""},
        # ADR-0036: a made-up regeneration (routines 0A01 parked, 0A02 driving; profile sim-practice), coolant
        # 85 °C and fuel 50 % for its conditions.
        regen=Regen((0x0A01, 0x0A02)), pids={0x05: bytes([125]), 0x2F: bytes([128])},
        # Freeze frame 0, made up: stored by P0133 at 1500 rpm, 50 km/h, coolant 88 °C, load 40 %, short-term
        # fuel trim bank 1 +3.1 %.
        freeze={0x02: bytes.fromhex("0133"), 0x04: bytes([102]), 0x05: bytes([128]), 0x06: bytes([132]),
                0x0C: (1500 * 4).to_bytes(2, "big"), 0x0D: bytes([50])},
        # ADR-0040: a made-up parking brake service position (routines 0B01 open, 0B02 close; state in 0B00).
        parking_brake=ParkingBrake(),
        # Service 06 (ADR-0035): made-up test records, not from any car. One FAIL, one signed value, one
        # UASID the data file shows raw.
        tests06={0x01: bytes.fromhex("01 01 0A 0E66 0CCD 1000" "01 05 10 0050 0000 0064"),
                 0x21: bytes.fromhex("21 90 90 FF38 FE0C 01F4" "21 91 24 001E 0000 0014"),
                 0xA2: bytes.fromhex("A2 0B 24 0000 0000 00C8" "A2 0C 87 0003 0000 0005")})
    gateway = UdsModule(
        0x710, 0x718, dtcs=[(bytes.fromhex("C10000"), 0x08)],
        dids={0xF187: b"SIM-GATEWAY-0001", 0xF189: b"SIM-SW-0002", 0xF197: b"SIM PRACTICE GATEWAY",
              0x0600: b"\x01\x02"})
    tp_engine = Tp20Module(
        0x01, 0x740, ident=b"SIM-TP-ENGINE-01" + bytes(10) + b"SIM PRACTICE ENGINE",
        dtcs=[(60001, 0x23), (60002, 0x35)],
        blocks={0x01: bytes.fromhex("01C8640732FF"),
                0x02: bytes.fromhex("01C800050A6E06647C250000"),    # ids 1, 5, 6, and 37 (no formula: raw)
                0x03: bytes.fromhex("115349114D20C80102"),          # two text fields ("SIM "), an unknown id
                0x7D: bytes.fromhex("0A0101")},                     # one far up the range, for `sweep` to find
        functions=bytes.fromhex("010601070118"))
    tp_body = Tp20Module(                      # refuses reads until the 10 89 session
        0x17, 0x741, ident=b"SIM-TP-BODY-17  " + bytes(10) + b"SIM PRACTICE BODY", needs_session=True,
        dtcs=[(60003, 0x23)], blocks={0x01: bytes.fromhex("0100000100FF")},
        functions=bytes.fromhex("01060118"))
    # ADR-0043: a made-up module with a bootloader, for `flash` and `fw read` practice. At 6E0/6E8, outside
    # the 7XX ids the module scans try, so it never shows up in `modules` or `baseline`.
    boot = Bootloader(0x6E0, 0x6E8)
    # ADR-0050: a made-up module on Volvo's 29-bit ids (module 1630: request 1DD01630, answer 1EC60E80), for
    # `modules --volvo` and `did --tx 1DD01630` practice. The car's OBD-II stays on 11-bit ids.
    volvo = UdsModule(0x1DD01630, 0x1EC60E80, dtcs=[(bytes.fromhex("030000"), 0x2F)],
                      dids={0xF187: b"SIM-VOLVO-ENGINE-01", 0xF197: b"SIM PRACTICE VOLVO MODULE"})
    car = SimElm327([engine, gateway, boot, volvo], [tp_engine, tp_body])
    car.cruise_counter = 0                 # ADR-0051: a made-up steering column switch on 23A
    return car
