"""VW/Audi measuring block values from their formula ids (ADR-0020).

A block is answered as (formula id, a, b) fields (`kwp.read_block`). The formulas are data, in
`data/vag_measuring_blocks.toml`, which also says where each one comes from. Nothing in it is verified
on a car. An id the file does not decode is shown raw.
"""

import tomllib
from dataclasses import dataclass
from importlib import resources

FORMS = ("ab", "word", "linear", "ratio", "compare", "ascii", "bytes", "time", "raw")
TESTS = ("b_eq_0", "b_lt_a")


@dataclass(frozen=True)
class Formula:
    id: int
    form: str
    sources: tuple[str, ...]
    unit: str = ""
    decimals: int = 0
    scale: float = 1.0
    offset: float = 0.0
    center: int = 0
    high: str = "a"              # "word": which byte is the high one
    signed: bool = False         # "word": 16-bit two's complement
    ka: float = 0.0              # "linear"
    kb: float = 0.0
    signed_b: bool = False       # "linear": b as 8-bit two's complement
    test: str = ""               # "compare"
    texts: tuple[str, ...] = ()
    base: int = 16               # "bytes"
    note: str = ""
    disputed: str = ""           # decoded, but the sources do not all agree: what the others say
    reason: str = ""             # "raw": why it is not decoded

    def value(self, a: int, b: int) -> float | str | None:
        """A number, a text, or None for a "raw" entry."""
        f = self.form
        if f == "ab":
            return a * (b - self.center) * self.scale + self.offset
        if f == "word":
            w = 256 * a + b if self.high == "a" else 256 * b + a
            if self.signed and w >= 0x8000:
                w -= 0x10000
            return (w - self.center) * self.scale + self.offset
        if f == "linear":
            return a * self.ka + (b - 256 if self.signed_b and b >= 128 else b) * self.kb + self.offset
        if f == "ratio":
            return (b - self.center) * self.scale / (a or 1)
        if f == "compare":
            return self.texts[0 if (b == 0 if self.test == "b_eq_0" else b < a) else 1]
        if f == "ascii":
            return "".join(chr(c) if 0x20 <= c < 0x7F else "." for c in (a, b))
        if f == "bytes":
            return f"{a:08b} {b:08b}" if self.base == 2 else f"{a:02X} {b:02X}"
        if f == "time":
            return f"{a:02d}:{b:02d}"
        return None


@dataclass(frozen=True)
class Table:
    formulas: dict[int, Formula]
    sources: dict[str, dict]

    def decode(self, formula_id: int, a: int, b: int) -> "Value":
        f = self.formulas.get(formula_id)
        return Value(formula_id, a, b, f, None if f is None else f.value(a, b))

    def decode_block(self, fields: list[tuple[int, int, int]]) -> list["Value"]:
        return [self.decode(*field) for field in fields]

    def credit(self, key: str) -> str:
        """A source as it is named to the user: its key and its license."""
        return f"{key} ({self.sources[key]['license']})"


@dataclass(frozen=True)
class Value:
    formula_id: int
    a: int
    b: int
    formula: Formula | None      # None: the data file has no entry for this id
    value: float | str | None    # None: shown raw

    @property
    def decoded(self) -> bool:
        return self.value is not None

    @property
    def source(self) -> str:
        """The source the tool names for a decoded value; "" when raw."""
        return self.formula.sources[0] if self.decoded else ""

    def text(self) -> str:
        if not self.decoded:
            why = "sources disagree or no form" if self.formula else "no formula known"
            return f"raw a=0x{self.a:02X} b=0x{self.b:02X} ({why})"
        if isinstance(self.value, str):
            return self.value
        return f"{self.value:.{self.formula.decimals}f} {self.formula.unit}".strip()


def load_table(text: str | None = None) -> Table:
    if text is None:
        text = resources.files("obd2tool.data").joinpath("vag_measuring_blocks.toml").read_text("utf-8")
    doc = tomllib.loads(text)
    sources = doc.get("source", {})
    formulas: dict[int, Formula] = {}
    for entry in doc["formula"]:
        entry = {**entry, "sources": tuple(entry.get("sources", ())), "texts": tuple(entry.get("texts", ()))}
        f = Formula(**entry)
        bad = (f.id in formulas or not 1 <= f.id <= 255 or f.form not in FORMS or not f.sources
               or any(s not in sources for s in f.sources) or f.high not in ("a", "b") or f.base not in (2, 16)
               or (f.form == "compare" and (f.test not in TESTS or len(f.texts) != 2))
               or (f.form == "linear" and not (f.ka or f.kb))
               or (f.form == "raw") != bool(f.reason) or (f.form == "raw" and f.disputed))
        if bad:
            raise ValueError(f"Bad measuring block formula {f.id}")
        formulas[f.id] = f
    return Table(formulas, sources)
