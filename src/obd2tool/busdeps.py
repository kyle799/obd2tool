"""Which module sends what and who reads it (ADR-0046), from the `sender` and `receivers` of a bus definitions
file (busmsg, ADR-0029); and a made-up engine ECU for the simulator that notices missing inputs.

For a module M:
  sends      messages whose `sender` is M
  receives   messages from other modules with at least one signal that names M among its `receivers`
             (the source says M reads it)
  possible   messages from other modules (or from no named sender) none of whose signals name any receiver:
             the source does not say who reads them, so M might
Taking modules away (`lost`) keeps the receives and possible messages whose sender is one of them.
Nothing here sends a frame.
"""

from dataclasses import dataclass, field

from obd2tool.busmsg import BusDefs, Message
from obd2tool.isotp import Frame

UNKNOWN = ""       # the sender of a message whose source names none


@dataclass(frozen=True)
class Input:
    message: Message
    signals: tuple = ()     # the signals that name the module as a receiver; () for a possible input


@dataclass
class Deps:
    module: str
    sends: list = field(default_factory=list)          # [Message]
    receives: dict = field(default_factory=dict)       # sender -> [Input]
    possible: dict = field(default_factory=dict)       # sender (UNKNOWN for none) -> [Input]

    def lost(self, missing) -> tuple[dict, dict]:
        """(receives, possible) limited to messages sent by one of the `missing` modules."""
        gone = set(missing)
        return ({s: i for s, i in self.receives.items() if s in gone},
                {s: i for s, i in self.possible.items() if s in gone})


def modules(defs: BusDefs) -> dict[str, dict]:
    """Every module the file names, as a sender or a receiver: {name: {"sends": n, "inferred": n, "reads": n}}."""
    out: dict[str, dict] = {}

    def row(name):
        return out.setdefault(name, {"sends": 0, "inferred": 0, "reads": 0})

    for m in defs.messages:
        if m.sender:
            row(m.sender)["sends"] += 1
            row(m.sender)["inferred"] += m.sender_inferred
        for r in m.receivers():
            if r != m.sender:
                row(r)["reads"] += 1
    return dict(sorted(out.items()))


def deps(defs: BusDefs, module: str) -> Deps:
    d = Deps(module)
    for m in defs.messages:
        if m.sender == module:
            d.sends.append(m)
            continue
        named = tuple(s.name for s in m.signals if module in s.receivers)
        if named:
            d.receives.setdefault(m.sender, []).append(Input(m, named))
        elif not m.receivers():
            d.possible.setdefault(m.sender, []).append(Input(m))
    return d


class SimEngine:
    """A MADE-UP engine ECU for the simulator's bus (canbus.SimBus): it models no real ECU.

    It expects every message that names `module` as a receiver in `defs`, once per cycle. When one has not
    arrived for `limit` cycles in a row its fault is set (stored in `faults`, and active while the input is
    still missing); the module's own messages carry the number of active faults in `count_signal` and
    "input missing" in `fault_signal` while there is one. Also usable as a SimBus node (`on_frame`)."""

    def __init__(self, defs: BusDefs, module: str, limit: int = 3, fault_signal: str = "",
                 count_signal: str = "", state: dict | None = None):
        self.defs, self.module, self.limit = defs, module, limit
        self.fault_signal, self.count_signal = fault_signal, count_signal
        self.expected = {i.message.id: i.message for ins in deps(defs, module).receives.values() for i in ins}
        self.own = [m for m in defs.messages if m.sender == module]
        self.state = {s.name: s.value(0) for m in self.own for s in m.signals}
        self.state.update(state or {})
        self.misses = {can_id: 0 for can_id in self.expected}
        self.seen: set[int] = set()
        self.faults: dict[str, int] = {}     # message name -> the cycle its fault was set
        self.cycles = 0

    def active(self) -> list[str]:
        return sorted(self.expected[i].name for i, n in self.misses.items() if n >= self.limit)

    def on_frame(self, can_id: int, data: bytes) -> list[Frame]:
        if can_id in self.expected:
            self.seen.add(can_id)
        return []

    def cycle(self) -> list[Frame]:
        """End one cycle: count what did not arrive, set faults, and return this module's frames."""
        self.cycles += 1
        for can_id, msg in self.expected.items():
            self.misses[can_id] = 0 if can_id in self.seen else self.misses[can_id] + 1
            if self.misses[can_id] >= self.limit:
                self.faults.setdefault(msg.name, self.cycles)
        self.seen.clear()
        active = self.active()
        if self.count_signal:
            self.state[self.count_signal] = len(active)
        if self.fault_signal:
            self.state[self.fault_signal] = "input missing" if active else "none"
        return [Frame(m.id, m.encode(self.state)) for m in self.own]


# The made-up swap model (`sim-swap` definitions): its engine module and the signals that report a fault.
SWAP_DEFS, SWAP_ENGINE = "sim-swap", "sim_engine"
SWAP_FAULT, SWAP_COUNT = "Sim_Engine_1.fault", "Sim_Engine_1.missing_inputs"


def swap_traffic(defs: BusDefs, module: str, cycles: int, absent=(), limit: int = 3,
                 fault_signal: str = SWAP_FAULT, count_signal: str = SWAP_COUNT) -> tuple[list[Frame], SimEngine]:
    """The frames of `cycles` made-up cycles: each cycle every other module that is not `absent` sends each
    of its messages once (all signals 0), then the engine ends its cycle and sends its own."""
    engine = SimEngine(defs, module, limit, fault_signal, count_signal)
    gone = set(absent)
    others = [m for m in defs.messages if m.sender != module and m.sender not in gone]
    frames: list[Frame] = []
    for _ in range(cycles):
        for m in others:
            f = Frame(m.id, m.encode({}))
            frames.append(f)
            engine.on_frame(f.can_id, f.data)
        frames += engine.cycle()
    return frames, engine
