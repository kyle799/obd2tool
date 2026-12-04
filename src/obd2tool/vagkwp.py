"""VW/Audi KWP2000 requests for login, basic settings, adaptation, coding and output tests, from
`data/vag_kwp2000_requests.toml` (ADR-0044). Every row is unverified and says where it comes from. This
module only names requests (for `send` and `safety.describe`); it sends nothing and allows nothing."""

import re
import tomllib
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

FUNCTIONS = ("login", "basic-settings", "adaptation", "coding", "output-test")
REQUEST_KEYS = {"function", "step", "request", "answer", "does", "sources", "rating", "verified", "note"}
REQUIRED = REQUEST_KEYS - {"answer", "note"}
SOURCE_KEYS = {"what", "where", "license", "file", "commit", "note"}
KW1281_KEYS = {"function", "block", "sources", "note"}
TOKEN = re.compile(r"[0-9A-F]{2}|\{([a-z]+)\}")


@dataclass(frozen=True)
class Request:
    function: str
    step: str
    request: str
    does: str
    sources: tuple[str, ...]
    rating: str
    verified: bool
    answer: str = ""
    note: str = ""
    pattern: re.Pattern | None = None     # over the request as upper-case hex, no spaces

    def label(self) -> str:
        return f"{self.function} {self.step}"


@dataclass(frozen=True)
class Table:
    requests: tuple[Request, ...]
    placeholders: dict[str, dict]
    sources: dict[str, dict]
    kw1281: tuple[dict, ...]

    def match(self, payload: bytes) -> list[Request]:
        """Every row whose request template these bytes fit (several when rows share bytes)."""
        text = payload.hex().upper()
        return [r for r in self.requests if r.pattern.fullmatch(text)]

    def name(self, payload: bytes) -> str:
        """The rows these bytes fit, for the screen; "" when none does."""
        rows = self.match(payload)
        if not rows:
            return ""
        names = " or ".join(r.label() for r in rows)
        sources = sorted({s for r in rows for s in r.sources})
        return f"VW/Audi {names} ({', '.join(sources)}; unverified, ADR-0044)"


def _template(where: str, text: str, placeholders: dict, answer: bool, errors: list[str]) -> str:
    """The regex for one template; errors for bad tokens."""
    parts = []
    tokens = text.split(" ")
    for i, token in enumerate(tokens):
        m = TOKEN.fullmatch(token)
        if m is None:
            errors.append(f"{where}: bad token {token!r} (two upper-case hex digits or a {{placeholder}})")
            continue
        name = m.group(1)
        if name is None:
            parts.append(token)
        elif name not in placeholders:
            errors.append(f"{where}: unknown placeholder {{{name}}}")
        elif placeholders[name]["bytes"] == 0:
            if not answer or i != len(tokens) - 1:
                errors.append(f"{where}: {{{name}}} (any length) may only end an answer")
            parts.append("(?:[0-9A-F]{2})*")
        else:
            parts.append(f"[0-9A-F]{{{2 * placeholders[name]['bytes']}}}")
    return "".join(parts)


def load(text: str | None = None) -> Table:
    if text is None:
        text = resources.files("obd2tool.data").joinpath("vag_kwp2000_requests.toml").read_text("utf-8")
    doc = tomllib.loads(text)
    errors: list[str] = []
    for key in doc:
        if key not in ("source", "placeholder", "request", "kw1281"):
            errors.append(f"unknown table `{key}`")
    sources = doc.get("source", {})
    for key, s in sources.items():
        if set(s) - SOURCE_KEYS or not all(isinstance(s.get(k), str) and s[k] for k in ("what", "where", "license")):
            errors.append(f"[source.{key}]: needs what, where, license (strings); may have file, commit, note")
    placeholders = doc.get("placeholder", {})
    for key, p in placeholders.items():
        if set(p) != {"bytes", "meaning"} or type(p["bytes"]) is not int or p["bytes"] < 0 or not p["meaning"]:
            errors.append(f"[placeholder.{key}]: needs bytes (0 or more) and meaning")
    requests = []
    seen: set[tuple[str, str]] = set()
    for i, row in enumerate(doc.get("request", []), 1):
        where = f"[[request]] #{i}"
        if set(row) - REQUEST_KEYS or REQUIRED - set(row):
            errors.append(f"{where}: keys must be {', '.join(sorted(REQUIRED))} and optionally answer, note")
            continue
        if row["function"] not in FUNCTIONS:
            errors.append(f"{where}: `function` must be one of {', '.join(FUNCTIONS)}")
        if (row["function"], row["step"]) in seen:
            errors.append(f"{where}: duplicate {row['function']} {row['step']}")
        seen.add((row["function"], row["step"]))
        if type(row["verified"]) is not bool:
            errors.append(f"{where}: `verified` must be true or false (true only once seen working on a car)")
        if not row["sources"] or any(s not in sources for s in row["sources"]):
            errors.append(f"{where}: every source must be a [source.*] key")
        if not str(row["rating"]).strip():
            errors.append(f"{where}: `rating` is empty")
        pattern = _template(where, row["request"], placeholders, False, errors)
        if "answer" in row:
            _template(where + " answer", row["answer"], placeholders, True, errors)
        requests.append(Request(**{**row, "sources": tuple(row["sources"])}, pattern=re.compile(pattern)))
    kw1281 = tuple(doc.get("kw1281", []))
    for i, row in enumerate(kw1281, 1):
        if (set(row) - KW1281_KEYS or row.get("function") not in FUNCTIONS or type(row.get("block")) is not int
                or not 0 <= row["block"] <= 0xFF or any(s not in sources for s in row.get("sources", ()))
                or not row.get("sources")):
            errors.append(f"[[kw1281]] #{i}: needs function, block (0-255), sources; may have note")
    if errors:
        raise ValueError("vag_kwp2000_requests.toml is not valid:\n  " + "\n  ".join(errors))
    return Table(tuple(requests), placeholders, sources, kw1281)


@lru_cache(maxsize=1)
def table() -> Table:
    return load()


def login_key(seed: bytes, code: int) -> bytes:
    """kw1281test's key for 27 04: seed + login code, a 32-bit big-endian addition (unverified, ADR-0044)."""
    if len(seed) != 4 or not 0 <= code <= 0xFFFFFFFF:
        raise ValueError("a 4-byte seed and a login code of 0 to 4294967295")
    return ((int.from_bytes(seed, "big") + code) & 0xFFFFFFFF).to_bytes(4, "big")
