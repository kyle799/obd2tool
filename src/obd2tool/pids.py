"""Parameter definitions loaded from the TOML data files (ADR-0004) and their decoding."""

import math
import tomllib
from dataclasses import dataclass
from importlib import resources


@dataclass(frozen=True)
class PidDef:
    pid: int
    name: str
    description: str
    bytes: int
    start: int = 0
    scale: float = 1.0
    offset: float = 0.0
    unit: str = ""
    kind: str = "linear"
    decimals: int | None = None

    def decode(self, data: bytes) -> float | str | None:
        """`data` is the answer after the PID byte. None if the answer is too short."""
        chunk = data[self.start : self.start + self.bytes]
        if len(chunk) < self.bytes:
            return None
        if self.kind == "raw":
            return chunk.hex(" ").upper()
        return int.from_bytes(chunk, "big") * self.scale + self.offset

    def digits(self) -> int:
        """Decimals shown: `decimals` from the data file, else enough for one step of `scale`."""
        if self.decimals is not None:
            return self.decimals
        if self.scale >= 1:
            return 0
        return min(3, math.ceil(-math.log10(self.scale)))

    def format(self, value: float | str | None) -> str:
        if value is None:
            return "(short answer)"
        if isinstance(value, str):
            return value
        text = f"{value:.{self.digits()}f}"
        return f"{text} {self.unit}".strip()


@dataclass(frozen=True)
class Catalog:
    by_pid: dict[int, list[PidDef]]
    by_name: dict[str, PidDef]

    def lookup(self, key: str) -> PidDef:
        """By name ('engine_rpm') or hex PID ('0C', '0x0c'); the first entry of that PID."""
        if key in self.by_name:
            return self.by_name[key]
        try:
            pid = int(key, 16)
        except ValueError:
            raise KeyError(f"Unknown PID {key!r}") from None
        if pid in self.by_pid:
            return self.by_pid[pid][0]
        raise KeyError(f"PID 0x{pid:02X} has no definition yet")


def load_catalog(text: str | None = None) -> Catalog:
    if text is None:
        text = resources.files("obd2tool.data").joinpath("sae_j1979_service01.toml").read_text("utf-8")
    by_pid: dict[int, list[PidDef]] = {}
    by_name: dict[str, PidDef] = {}
    for entry in tomllib.loads(text)["pid"]:
        d = PidDef(**entry)
        if d.name in by_name:
            raise ValueError(f"Duplicate PID name {d.name}")
        if d.kind not in ("linear", "raw") or d.bytes not in (1, 2, 3, 4):
            raise ValueError(f"Bad definition for {d.name}")
        by_name[d.name] = d
        by_pid.setdefault(d.pid, []).append(d)
    return Catalog(by_pid, by_name)
