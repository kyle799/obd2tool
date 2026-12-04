"""VW Transport Protocol 2.0 over CAN, through an ELM327 in raw mode, carrying KWP2000 reads (ADR-0008).

Sources (reference only, no code copied): Jared Wiltshire's TP 2.0 description, https://jazdw.net/tp20,
and his VAG Blocks (GPL-3.0, jazdw/vag-blocks: tp20.cpp, kwp2000.cpp). Summary:

- Channel setup on CAN id 0x200: [dest, C0, 00, 10, 00, 03, 01] asks the module at `dest` for a channel
  whose answers come to 0x300. The answer comes on 0x200 + dest: [00, D0, rx lo, rx hi, tx lo, tx hi, 01];
  rx is 0x300, tx is the id the module listens on (0x740 in the article). D6-D8: refused.
- Parameters: A0 0F 8A FF 4A FF (block size 15, timings); answer A1 + six bytes. The article: block size is
  "number of packets to send before expecting a ACK response", T1 the "time to wait for ACK", T3 the
  "interval between two packets"; A0 carries what the module uses towards us, A1 what we use towards it.
- Data frames: high nibble 0 = ACK wanted, more follow; 1 = ACK wanted, last; 2 = no ACK, more; 3 = no
  ACK, last. Low nibble: sequence 0-F. The first frame of a message carries its length in two bytes
  (the module may set the top bit; it is masked). ACK: B0 | (sequence + 1); 9x: ACK, not ready.
- Channel test A3 (answer A1 ...), disconnect A8.

Recovery (ADR-0038). The article says nothing about lost frames, missing ACKs or retries; what is done here
follows what the 2009 Q7's modules did on 2026-12-03 (docs/status.md F25) and OVMS3's TP2.0 poller (MIT,
vehicle_poller_vwtp.cpp: an out-of-sequence frame aborts the transfer):

- Channel setup is tried `Timing.setup_tries` times; a refusal (D6-D8) is not tried again.
- A block of ours without its ACK is sent again, same sequence numbers, from the one the ACK names,
  `Timing.ack_retries` times (the Q7's modules repeated their own unacknowledged frame twice, then closed).
  Only for reads: a change is sent once, its answer decides.
- A sequence gap (frames lost), a closed channel, a silent module or a missing ACK end the channel. A read
  is then sent again once on a new channel, after the diagnostic session it had (ADR-0010). A change is
  never sent again: if any of its frames left, the outcome is reported as unknown (UnknownOutcome).
- Every retry and recovery is counted per module in a `Report`, with a time stamp, for the run output and
  the recording.

Unverified on a car: everything here was tested against the simulator only (sim.py).
"""

import math
import time
from dataclasses import asdict, dataclass, field, fields

from obd2tool import safety
from obd2tool.errors import LinkError, UnknownOutcome, WriteBlocked
from obd2tool.isotp import Frame

SETUP_ID = 0x200
TESTER_RX = 0x300
PARAMS = bytes.fromhex("A00F8AFF4AFF")   # what we ask of the module: block size 15, T1 100 ms, T3 10 ms
RX = f"{TESTER_RX:03X}"


@dataclass(frozen=True)
class Timing:
    """Every TP2.0 time and count, in one place (docs/configuration.md). The block size, T1 and T3 the
    module sends in its A1 answer replace the defaults for the channel."""
    # Listen window after the setup request and after A0. The module repeats its setup answer until A0
    # comes; with a 200 ms window the Q7's modules sent it 11 times and the A0 then got no answer.
    setup_ms: int = 40
    setup_tries: int = 2              # channel setups per open; a refusal (D6-D8) is not repeated
    ack_timeout_ms: float = 100.0     # T1 towards the module, until its A1 gives one (the Q7's: 8A = 100 ms)
    module_t1_ms: float = 100.0       # the module's wait for our ACK: the T1 of our A0 (8A)
    window_min_ms: int = 40           # data window: share of the module's T1, within min..max
    window_max_ms: int = 150
    window_share: float = 0.7
    ack_retries: int = 2              # a read's block sent again this often without an ACK
    polls: int = 40                   # channel tests while a module works on an answer
    keepalive_s: float = 0.5          # a channel test after this long without traffic
    keepalive_tries: int = 2          # channel tests without an A1 before the channel counts as lost
    read_resends: int = 1             # a read sent again on a reopened channel after the channel failed


DEFAULT_TIMING = Timing()
# Kept for callers of the earlier names.
SETUP_MS = DEFAULT_TIMING.setup_ms
KEEPALIVE_S = DEFAULT_TIMING.keepalive_s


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


def timing_ms(byte: int) -> float:
    """A TP2.0 timing parameter: the top two bits pick the unit (0.1, 1, 10 or 100 ms), the rest count."""
    return (byte & 0x3F) * (0.1, 1.0, 10.0, 100.0)[byte >> 6]


def data_wait_ms(ack_timeout_ms: float, timing: Timing = DEFAULT_TIMING) -> int:
    """How long the adapter listens after a frame. The adapter answers only after this much silence, so an
    ACK leaves about this late: stay well inside the module's ACK timeout (T1), but never under 40 ms."""
    return max(timing.window_min_ms, min(timing.window_max_ms, int(ack_timeout_ms * timing.window_share)))


# -- the report -------------------------------------------------------------------------------------------

@dataclass
class Stats:
    """What happened on the channels to one module during a run."""
    setup_retries: int = 0      # channel setups that worked only on a later try (the tries before)
    setup_failed: int = 0       # setups the module answered without a channel coming of it
    retransmits: int = 0        # blocks of ours sent again for want of an ACK
    repeats_acked: int = 0      # frames the module repeated (our ACK was late), ACKed again
    lost_frames: int = 0        # sequence gaps: frames that never arrived
    closed_by_module: int = 0   # A8 from the module in the middle of a request
    silent: int = 0             # no answer after all channel tests
    no_ack: int = 0             # no ACK for our frames after all retransmissions
    keepalive_misses: int = 0   # channel tests without an answer
    reopened: int = 0           # channels opened again after one failed
    resent_reads: int = 0       # reads sent again on the new channel
    recovered: int = 0          # reads answered after a recovery
    gave_up: int = 0            # reads that failed after the recovery
    unknown_outcome: int = 0    # changes whose channel failed after they were sent

    def any(self) -> bool:
        return any(getattr(self, f.name) for f in fields(self))

    def text(self) -> str:
        return ", ".join(f"{f.name.replace('_', ' ')} {getattr(self, f.name)}"
                         for f in fields(self) if getattr(self, f.name))


class Report:
    """Retries and recoveries of every TP2.0 channel on one link, per module, with timed events."""

    def __init__(self):
        self.start = time.monotonic()
        self.modules: dict[int, Stats] = {}
        self.events: list[dict] = []

    def module(self, dest: int) -> Stats:
        return self.modules.setdefault(dest, Stats())

    def event(self, dest: int, what: str, detail: str = "") -> None:
        self.events.append({"ms": round((time.monotonic() - self.start) * 1000), "module": f"{dest:02X}",
                            "event": what, **({"detail": detail} if detail else {})})

    def any(self) -> bool:
        return any(s.any() for s in self.modules.values())

    def summary(self) -> list[str]:
        return [f"  tp20 {dest:02X}: {s.text()}" for dest, s in sorted(self.modules.items()) if s.any()]

    def to_dict(self) -> dict:
        return {"modules": {f"{d:02X}": asdict(s) for d, s in sorted(self.modules.items()) if s.any()},
                "events": list(self.events)}


def report_for(link) -> Report:
    """The report every channel on `link` adds to (made on first use)."""
    report = getattr(link, "tp20_report", None)
    if report is None:
        report = Report()
        try:
            link.tp20_report = report
        except AttributeError:
            pass
    return report


# -- the channel ------------------------------------------------------------------------------------------

class _Trouble(LinkError):
    """A channel failure after which a read may be sent again on a new channel."""

    def __init__(self, kind: str, text: str):
        self.kind = kind
        super().__init__(text)


class _Refused(LinkError):
    """The module answered the channel setup with a refusal: not tried again."""


def _is_read(check, payload: bytes) -> bool:
    try:
        check(payload, None)
    except WriteBlocked:
        return False
    return True


@dataclass
class Channel:
    dest: int
    tx: int           # the id the module listens on
    block_size: int


class Tp20:
    """One TP2.0 channel to one module. Use as a context manager; `request` sends a KWP2000 read."""

    def __init__(self, link, dest: int, timing: Timing | None = None, report: Report | None = None):
        self.link = link
        self.dest = dest
        self.timing = timing or DEFAULT_TIMING
        self.report = report or report_for(link)
        self.stats = self.report.module(dest)
        self.channel: Channel | None = None
        self.timeout_ms = self.timing.window_min_ms          # the data window, from the parameters
        self.ack_timeout_ms = self.timing.ack_timeout_ms     # T1 from the module's A1
        self.frame_gap_ms = 0.0                              # T3 from the module's A1
        self._tx_seq = 0
        self._rx_seq = 0
        self._last = 0.0
        self._last_data = 0.0
        self._backlog: list[Frame] = []  # frames that arrived after the end of the last message
        self._opened = False
        self._session: tuple[bytes, bool] | None = None   # the session request the module accepted
        self._sent_any = False

    def _event(self, what: str, detail: str = "") -> None:
        self.report.event(self.dest, what, detail)

    def _send(self, send_id: int, rx_filter: str, frame: bytes, timeout_ms: int | None = None) -> list[Frame]:
        check_frame(frame, send_id)
        frames = self.link._raw_frames(send_id, rx_filter, frame, timeout_ms or self.timeout_ms)
        self._last = time.monotonic()
        return frames

    # -- opening and closing --
    def open(self) -> "Tp20":
        self._session = None
        self._open()
        self._opened = True
        return self

    def _open(self) -> None:
        """Channel setup, tried `Timing.setup_tries` times. Counted only where it tells something: a setup
        that worked on a later try, or a module that answered and still gave no channel. An address where
        nothing ever answers (most of a scan) is not counted."""
        errors: list[LinkError] = []
        for attempt in range(max(1, self.timing.setup_tries)):
            try:
                self._setup()
            except _Refused:
                raise
            except LinkError as e:
                errors.append(e)
                continue
            if attempt:
                self.stats.setup_retries += attempt
                self._event("setup answered on a later try", f"try {attempt + 1}: before, {errors[-1]}")
            return
        if any(not str(e).startswith("TP2.0: no module answered") for e in errors):
            self.stats.setup_failed += 1
            self._event("setup failed", "; ".join(dict.fromkeys(str(e) for e in errors)))
        raise errors[-1]

    def _setup(self) -> None:
        setup = bytes([self.dest, 0xC0, 0x00, 0x10, 0x00, 0x03, 0x01])
        wait = self.timing.setup_ms
        answer = [f for f in self._send(SETUP_ID, f"{SETUP_ID + self.dest:03X}", setup, wait) if f.data]
        if not answer:
            raise LinkError(f"TP2.0: no module answered at address 0x{self.dest:02X}")
        d = answer[0].data
        if len(d) < 7 or d[1] != 0xD0:
            raise _Refused(f"TP2.0: module 0x{self.dest:02X} refused the channel: {d.hex(' ')}")
        rx = d[2] | ((d[3] & 0x0F) << 8)
        tx = d[4] | ((d[5] & 0x0F) << 8)
        if rx != TESTER_RX or d[3] >> 4 or d[5] >> 4:
            raise _Refused(f"TP2.0: unexpected channel ids from 0x{self.dest:02X}: {d.hex(' ')}")
        params = self._send(tx, RX, PARAMS, wait)
        a1 = next((f.data for f in params if f.data[:1] == b"\xa1"), None)
        if a1 is None or len(a1) < 6:
            try:                        # tidy: the module may hold a half-open channel
                self._send(tx, RX, b"\xa8", wait)
            except LinkError:
                pass
            raise LinkError(f"TP2.0: no parameters answer from 0x{self.dest:02X}")
        self.channel = Channel(self.dest, tx, max(1, min(a1[1], 0x0F)))
        t1, t3 = timing_ms(a1[2]), timing_ms(a1[4])
        self.ack_timeout_ms = t1 if t1 > 0 else self.timing.ack_timeout_ms
        self.frame_gap_ms = t3 if a1[4] != 0xFF else 0.0
        # The module waits for our ACK as long as our A0 asked (T1 8A); the window stays inside it.
        self.timeout_ms = data_wait_ms(min(self.timing.module_t1_ms, self.ack_timeout_ms), self.timing)
        self._backlog = []
        self._tx_seq = self._rx_seq = 0

    def close(self) -> None:
        if self.channel:
            try:
                self._send(self.channel.tx, RX, b"\xa8")
            finally:
                self.channel = None

    def _drop(self) -> None:
        """End a failed channel: a disconnect if it is still ours, errors ignored."""
        try:
            self.close()
        except LinkError:
            self.channel = None
        self._backlog = []

    def _reopen(self) -> None:
        self.stats.reopened += 1
        self._event("reopen")
        self._open()
        if self._session:
            payload, _ = self._session
            try:
                self._exchange(payload, True)       # the session again (a read, ADR-0010)
            except _Trouble as e:
                self._drop()
                raise LinkError(f"TP2.0: channel to 0x{self.dest:02X} reopened, but the session request failed: {e}")

    def __enter__(self) -> "Tp20":
        return self.open()

    def __exit__(self, *exc) -> None:
        self.close()

    def _lost(self, kind: str, text: str) -> _Trouble:
        if kind == "closed":
            self.stats.closed_by_module += 1
            self.channel = None
        elif kind == "lost":
            self.stats.lost_frames += 1
        elif kind == "silent":
            self.stats.silent += 1
        elif kind == "no-ack":
            self.stats.no_ack += 1
        self._event(kind, text)
        return _Trouble(kind, text)

    def keepalive(self) -> None:
        """A channel test (A3) after `Timing.keepalive_s` without traffic. No answer after
        `keepalive_tries` tests, or a disconnect, ends the channel; the next read opens a new one."""
        if not self.channel or time.monotonic() - self._last <= self.timing.keepalive_s:
            return
        for _ in range(max(1, self.timing.keepalive_tries)):
            got = self._send(self.channel.tx, RX, b"\xa3")
            if any(f.data[:1] == b"\xa8" for f in got):
                self._lost("closed", "the module closed the channel at a channel test")
                return
            self._backlog += [f for f in got if f.data and f.data[0] >> 4 <= 0x3]
            if any(f.data[:1] == b"\xa1" for f in got):
                return
            self.stats.keepalive_misses += 1
            self._event("keepalive miss")
        self._lost("silent", "no answer to channel tests")
        self._drop()

    # -- requests --
    def request(self, payload: bytes, grant: safety.Grant | None = None) -> bytes:
        """Send one KWP2000 message; return the module's answer (after any "response pending")."""
        safety.check_kwp_request(payload, grant)
        return self._request(payload, _is_read(safety.check_kwp_request, payload), False)

    def request_uds(self, payload: bytes, grant: safety.Grant | None = None) -> bytes:
        """Send one UDS request through the channel, for modules that speak UDS inside TP2.0 (ADR-0025).
        Reads, or the owner's own `send` under the `raw` approval (ADR-0031)."""
        if grant is not None and grant.capability != "raw":
            raise WriteBlocked("Refused: inside TP2.0, UDS changes go only through `send` (ADR-0031).")
        safety.check_uds_request(payload, grant)
        return self._request(payload, _is_read(safety.check_uds_request, payload), True)

    def _request(self, payload: bytes, read: bool, uds: bool) -> bytes:
        if not self._opened:
            raise LinkError("TP2.0 channel is not open")
        tries = 1 + (max(0, self.timing.read_resends) if read else 0)
        trouble: _Trouble | None = None
        for attempt in range(tries):
            self.keepalive()
            if self.channel is None:
                if not read:
                    raise LinkError(f"TP2.0: the channel to 0x{self.dest:02X} is closed; the change was not sent")
                try:
                    self._reopen()
                except LinkError:
                    self.stats.gave_up += 1
                    self._event("gave up", "could not reopen the channel")
                    raise
            if attempt:
                self.stats.resent_reads += 1
                self._event("read sent again", payload.hex(" ").upper())
            self._sent_any = False
            try:
                answer = self._exchange(payload, read)
            except _Trouble as e:
                trouble = e
                self._drop()
                if not read:
                    if self._sent_any:
                        self.stats.unknown_outcome += 1
                        self._event("unknown outcome", payload.hex(" ").upper())
                        raise UnknownOutcome(
                            f"TP2.0 module 0x{self.dest:02X}: {e}. The change {payload.hex(' ').upper()} was sent; "
                            "whether the module carried it out is unknown. It was not sent again: read the "
                            "module to see.") from None
                    raise LinkError(f"{e}; the change was not sent") from None
                continue
            if attempt:
                self.stats.recovered += 1
                self._event("recovered")
            if payload[:1] == b"\x10" and answer[:1] == b"\x50":
                self._session = (payload, uds)
            return answer
        self.stats.gave_up += 1
        self._event("gave up", str(trouble))
        raise LinkError(f"{trouble} (the read was sent again on a new channel {tries - 1} time(s))")

    def _exchange(self, payload: bytes, read: bool) -> bytes:
        if not self.channel:
            raise _Trouble("closed", "TP2.0 channel is not open")
        received = self._transmit(payload, read)
        message = self._receive(received)
        while len(message) >= 3 and message[0] == 0x7F and message[2] == 0x78:  # response pending
            message = self._receive([])
        return message

    def _gap(self) -> None:
        """T3 from the module's A1: the least time between two data frames of one message of ours (between
        messages the module's answer has come in between)."""
        if self.frame_gap_ms:
            left = self._last_data + self.frame_gap_ms / 1000 - time.monotonic()
            if left > 0:
                time.sleep(left)
        self._last_data = time.monotonic()

    def _transmit(self, payload: bytes, read: bool) -> list[Frame]:
        """Our message, block by block. Returns the module's data frames that came meanwhile."""
        frames = split(payload, self.channel.block_size)
        received: list[Frame] = []
        self._last_data = 0.0
        i = 0
        while i < len(frames):
            j = i
            while frames[j][0] >> 4 not in (0x0, 0x1):
                j += 1
            block, start, first, retries = frames[i : j + 1], self._tx_seq, 0, 0
            while True:
                got: list[Frame] = []
                for k in range(first, len(block)):
                    self._gap()
                    f = bytes([block[k][0] | ((start + k) & 0x0F)]) + block[k][1:]
                    self._sent_any = True
                    got += self._send(self.channel.tx, RX, f)
                self._tx_seq = (start + len(block)) & 0x0F
                status, data = self._await_ack(got, start, len(block))
                received += data
                if status == "ok" or not read:      # a change is sent once: its answer, or none, decides
                    break
                if retries >= self.timing.ack_retries:
                    raise self._lost("no-ack", f"TP2.0: no ACK from module 0x{self.dest:02X} for our frames "
                                               f"after {retries} retransmission(s)")
                retries += 1
                first = status if isinstance(status, int) else 0
                self.stats.retransmits += 1
                self._event("block sent again", f"from sequence {(start + first) & 0x0F:X}")
            i = j + 1
        return received

    def _await_ack(self, got: list[Frame], start: int, n: int):
        """("ok" | index to send again from | "none", data frames). Waits about the module's T1 for the
        ACK with channel tests. Data frames from the module count as an ACK: our message arrived."""
        data: list[Frame] = []
        polls = 0
        max_polls = max(1, math.ceil(self.ack_timeout_ms / max(1, self.timeout_ms)))
        frames = got
        resend: int | None = None
        while True:
            for fr in frames:
                d = fr.data
                if not d:
                    continue
                if d[0] == 0xA8:
                    raise self._lost("closed", "TP2.0: the module closed the channel")
                if d[0] >> 4 in (0xB, 0x9):
                    k = ((d[0] & 0x0F) - start) & 0x0F
                    if k == n:
                        return "ok", data + [f for f in frames[frames.index(fr) + 1 :] if f.data]
                    if k < n:
                        resend = k
                elif d[0] >> 4 <= 0x3:
                    data.append(fr)
            if data:
                return "ok", data
            if resend is not None:
                return resend, data
            if polls >= max_polls:
                return "none", data
            polls += 1
            frames = self._send(self.channel.tx, RX, b"\xa3")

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
                    raise self._lost("closed", "TP2.0: the module closed the channel")
                if kind in (0xB, 0x9) or f[0] in (0xA1, 0xA3):
                    continue  # ACKs for our frames, channel test answers
                if kind > 0x3:
                    raise self._lost("unexpected", f"TP2.0: unexpected frame {f.hex(' ')}")
                seq = f[0] & 0x0F
                if seq == (self._rx_seq - 1) & 0x0F and (data or length is None):
                    # The module repeated a frame because our ACK was late: ACK it again, use it once.
                    if not kind & 0x2:
                        self.stats.repeats_acked += 1
                        self._event("repeat ACKed again", f"sequence {seq:X}")
                        pending += self._send(self.channel.tx, RX, bytes([0xB0 | self._rx_seq]))
                    continue
                if seq != self._rx_seq:
                    raise self._lost("lost", f"TP2.0: frames lost from module 0x{self.dest:02X}: sequence {seq:X}, "
                                             f"expected {self._rx_seq:X}")
                self._rx_seq = (self._rx_seq + 1) & 0x0F
                chunk = f[1:]
                if length is None:
                    length = int.from_bytes(chunk[:2], "big") & 0x7FFF
                    chunk = chunk[2:]
                data += chunk
                ack_wanted = not kind & 0x2
                last = bool(kind & 0x1)
                if ack_wanted:
                    pending += self._send(self.channel.tx, RX, bytes([0xB0 | self._rx_seq]))
                if last:
                    if len(data) < length:
                        raise self._lost("lost", f"TP2.0: message cut short ({len(data)} of {length} bytes)")
                    self._backlog = pending  # the next message may have started in the same answer
                    return bytes(data[:length])
            polls += 1
            if polls > self.timing.polls:
                raise self._lost("silent", f"TP2.0: no answer from module 0x{self.dest:02X}")
            pending += self._send(self.channel.tx, RX, b"\xa3")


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
