"""Security access key algorithms (UDS 27, ADR-0043), by name. A programming plan names one (`sequence.security
.algorithm`); the runner turns the module's seed into the key with it. Nothing else here talks to a module.

Only `sim` exists: made up for the simulator's bootloader (sim.Bootloader). It models no real module. A real
algorithm is added per module, with its source, when one is known; the plan that names it is hashed and
confirmed like the rest of the run (ADR-0007 section 3, ADR-0009).
"""

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class KeyAlgorithm:
    name: str
    source: str                                   # where the algorithm comes from; "made up" for `sim`
    compute: Callable[[bytes, int], bytes]        # (seed, level) -> key
    made_up: bool = False


def _sim(seed: bytes, level: int) -> bytes:
    """Made up: each seed byte XOR 0x5A, plus its position times 0x11 plus the level, modulo 256."""
    return bytes(((b ^ 0x5A) + i * 0x11 + level) & 0xFF for i, b in enumerate(seed))


ALGORITHMS: dict[str, KeyAlgorithm] = {
    "sim": KeyAlgorithm("sim", "made up for the simulator's bootloader (sim.py); no module uses it", _sim,
                        made_up=True),
}


def key(name: str, seed: bytes, level: int) -> bytes:
    alg = ALGORITHMS.get(name)
    if alg is None:
        raise KeyError(f"No key algorithm '{name}' (known: {', '.join(sorted(ALGORITHMS))})")
    return alg.compute(seed, level)
