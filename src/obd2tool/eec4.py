"""Ford EEC-IV self-test codes (ADR-0041): the 1987 Bronco II's engine computer, which has no OBD-II port.

The self-test sends two-digit service codes as pulses on the self-test output (STO): a voltmeter needle
sweeps or a lamp flashes once per pulse; a pause separates the digits, a longer pause the codes. The code
table, the timing and the steps are data (`data/ford_eec4_codes.toml`), each row with its sources. This
module loads and checks the table, splits a code sequence at the separator, and turns a timed pulse
recording (a lamp watched by hand, or a logger on the STO pin) into codes. Offline: nothing is sent.
"""

import csv
import statistics
import sys
import tomllib
from dataclasses import dataclass, field
from importlib import resources

TESTS = ("KOEO", "KOER", "memory")
ROLES = ("code", "pass", "separator")
STATUSES = ("agree", "single", "differ")
MIN_GROUPS = 2                       # "agree" needs this many independent source groups
CODE_KEYS = {"code", "role", "meaning", "tests", "sources", "status", "note", "applies", "ford_steps"}
TIMING_KEYS = ("pulse_s", "digit_gap_s", "code_gap_s", "separator_gap_s")
HOWTO_ORDER = ("connector", "trigger", "reader", "koeo", "koer", "erase")
SEPARATOR = 10


@dataclass(frozen=True)
class Code:
    code: int
    meaning: str
    tests: tuple[str, ...]
    sources: tuple[str, ...]
    status: str
    role: str = "code"
    note: str = ""
    applies: str = ""
    ford_steps: str = ""


@dataclass(frozen=True)
class Table:
    vehicle: dict
    timing: dict
    engine_ids: tuple[dict, ...]
    codes: dict[int, Code]
    howto: tuple[dict, ...]
    sources: dict[str, dict]

    def separator(self) -> int:
        return next(c.code for c in self.codes.values() if c.role == "separator")

    def engine_id_pulses(self) -> set[int]:
        return {e["pulses"] for e in self.engine_ids}


def _check_sources(where: str, given, known: dict) -> None:
    if not given:
        raise ValueError(f"{where}: needs sources")
    unknown = [s for s in given if s not in known]
    if unknown:
        raise ValueError(f"{where}: unknown source {', '.join(unknown)}")


def _code(row: dict, sources: dict) -> Code:
    row = dict(row)
    extra = set(row) - CODE_KEYS
    if extra:
        raise ValueError(f"code {row.get('code')}: unknown keys {', '.join(sorted(extra))}")
    for key in ("code", "meaning", "tests", "sources", "status"):
        if key not in row:
            raise ValueError(f"code row without {key}: {row}")
    row["tests"], row["sources"] = tuple(row["tests"]), tuple(row["sources"])
    c = Code(**row)
    where = f"code {c.code}"
    if not isinstance(c.code, int) or not 10 <= c.code <= 99:
        raise ValueError(f"{where}: a two-digit code, 10-99")
    if c.role not in ROLES:
        raise ValueError(f"{where}: role is one of {', '.join(ROLES)}")
    if c.role == "code" and c.code % 10 == 0:
        raise ValueError(f"{where}: no digit is sent as zero pulses; only the separator may end in 0")
    if not c.tests or any(t not in TESTS for t in c.tests):
        raise ValueError(f"{where}: tests are among {', '.join(TESTS)}")
    if c.status not in STATUSES:
        raise ValueError(f"{where}: status is one of {', '.join(STATUSES)}")
    if not c.meaning.strip():
        raise ValueError(f"{where}: empty meaning")
    _check_sources(where, c.sources, sources)
    groups = {sources[s].get("group", s) for s in c.sources}
    if c.status == "agree" and len(groups) < MIN_GROUPS:
        raise ValueError(f"{where}: 'agree' needs {MIN_GROUPS} independent sources; mark it 'single'")
    if c.status != "agree" and not c.note:
        raise ValueError(f"{where}: a '{c.status}' row says why in `note`")
    return c


def load(text: str | None = None) -> Table:
    """Load and check the code table. Refuses unknown keys, tests, roles or sources, duplicates, codes
    outside 10-99, an 'agree' row with one source group, a 'single' or 'differ' row without a note, a
    table without exactly one pass and one separator row, and timing that is not increasing."""
    if text is None:
        text = resources.files("obd2tool.data").joinpath("ford_eec4_codes.toml").read_text("utf-8")
    doc = tomllib.loads(text)
    sources = doc.get("source", {})
    for key, s in sources.items():
        if not s.get("what") or not s.get("where"):
            raise ValueError(f"source {key}: needs what and where")
    codes: dict[int, Code] = {}
    for row in doc.get("code", []):
        c = _code(row, sources)
        if c.code in codes:
            raise ValueError(f"Duplicate code {c.code}")
        codes[c.code] = c
    for role in ("pass", "separator"):
        n = sum(1 for c in codes.values() if c.role == role)
        if n != 1:
            raise ValueError(f"The table needs exactly one {role} row, has {n}")
    timing = dict(doc.get("timing", {}))
    values = []
    for key in TIMING_KEYS:
        v = timing.get(key)
        if not isinstance(v, (int, float)) or v <= 0:
            raise ValueError(f"timing.{key}: a positive number of seconds")
        _check_sources(f"timing.{key}", timing.get(key.removesuffix("_s") + "_sources"), sources)
        values.append(v)
    if values != sorted(values) or len(set(values)) != len(values):
        raise ValueError("timing: pulse < digit gap < code gap < separator gap")
    engine_ids = tuple(doc.get("engine_id", []))
    for e in engine_ids:
        if not isinstance(e.get("pulses"), int) or not 1 <= e["pulses"] <= 9:
            raise ValueError(f"engine_id {e}: pulses 1-9")
        _check_sources("engine_id", e.get("sources"), sources)
    howto = tuple(doc.get("howto", []))
    for h in howto:
        if h.get("topic") not in HOWTO_ORDER or not h.get("text"):
            raise ValueError(f"howto {h.get('topic')}: topic one of {', '.join(HOWTO_ORDER)}, with text")
        _check_sources(f"howto {h['topic']}", h.get("sources"), sources)
    vehicle = dict(doc.get("vehicle", {}))
    for key in ("engine_sources", "code_format_sources"):
        _check_sources(f"vehicle.{key}", vehicle.get(key), sources)
    return Table(vehicle, timing, engine_ids, codes, howto, sources)


# --- code sequences -------------------------------------------------------------------------------

@dataclass
class Decoded:
    test: str
    on_demand: list[int] = field(default_factory=list)   # KOEO hard faults, or the KOER codes
    memory: list[int] = field(default_factory=list)      # after the separator (KOEO), or a memory read
    separator: bool = False
    engine_id: int | None = None                         # KOER: the pulses before the codes
    dynamic_pulse: bool = False                          # KOER: the single "goose" pulse was seen
    notes: list[str] = field(default_factory=list)


def normalize_test(name: str) -> str:
    for t in TESTS:
        if name.lower() == t.lower():
            return t
    raise ValueError(f"Unknown test {name!r}: one of {', '.join(TESTS)}")


def decode_codes(test: str, numbers: list[int], table: Table) -> Decoded:
    """Split a code sequence as the test sends it. KOEO: on-demand codes, the separator (10, or a single
    pulse written 1), then the continuous memory codes. KOER: an optional engine identification (a single
    digit), the optional single goose pulse (1 or 10), then the codes. `memory`: every number is a memory
    code."""
    test = normalize_test(test)
    out = Decoded(test)
    sep = table.separator()
    rest = list(numbers)
    if test == "KOER":
        if rest and 2 <= rest[0] <= 9:
            out.engine_id = rest.pop(0)
            if table.engine_ids and out.engine_id not in table.engine_id_pulses():
                expected = ", ".join(str(p) for p in sorted(table.engine_id_pulses()))
                out.notes.append(f"Engine identification {out.engine_id}: the table expects {expected} "
                                 "for this engine")
        if rest and rest[0] in (1, sep):
            rest.pop(0)
            out.dynamic_pulse = True
    for n in rest:
        if n in (1, sep):
            if test == "KOEO" and not out.separator:
                out.separator = True
                continue
            out.notes.append(f"Unexpected single pulse (separator) in {test}" if test != "KOEO"
                             else "A second separator: ignored")
            continue
        if not 11 <= n <= 99:
            out.notes.append(f"{n} is not a two-digit code: ignored")
            continue
        (out.memory if test == "memory" or out.separator else out.on_demand).append(n)
    if test == "KOEO" and not out.separator and out.on_demand:
        out.notes.append("No separator seen: every code is shown as on-demand (memory codes, if any, "
                         "are among them)")
    return out


# --- pulses ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Pulse:
    start: float     # seconds
    length: float    # seconds the pulse was on

    @property
    def end(self) -> float:
        return self.start + self.length


def pulses_from_durations(durations: list[float]) -> list[Pulse]:
    """On and off durations in turn, starting with on (a lamp timed by hand, say)."""
    pulses, t = [], 0.0
    for i, d in enumerate(durations):
        if d < 0:
            raise ValueError("Durations are not negative")
        if i % 2 == 0:
            pulses.append(Pulse(t, d))
        t += d
    return pulses


def pulses_from_samples(samples: list[tuple[float, float]], active: str = "low",
                        threshold: float | None = None) -> list[Pulse]:
    """Pulses from (time, level) samples of the STO line: each sample holds until the next one. A pulse
    is the line at its active level ("low": below the threshold; "high": above). The threshold defaults
    to halfway between the lowest and highest level seen, so 0/1 logic levels and volts both work."""
    if active not in ("low", "high"):
        raise ValueError("active is low or high")
    if len(samples) < 2:
        return []
    samples = sorted(samples)
    levels = [v for _, v in samples]
    if threshold is None:
        lo, hi = min(levels), max(levels)
        if lo == hi:
            return []
        threshold = (lo + hi) / 2
    on = [(v < threshold) if active == "low" else (v > threshold) for v in levels]
    pulses, start = [], None
    for (t, _), is_on in zip(samples, on):
        if is_on and start is None:
            start = t
        elif not is_on and start is not None:
            pulses.append(Pulse(start, t - start))
            start = None
    if start is not None:
        pulses.append(Pulse(start, samples[-1][0] - start))
    return pulses


def read_samples(lines) -> list[tuple[float, float]]:
    """A CSV of `timestamp,level` (seconds, and a level in any unit). Blank lines, `#` comments and a
    header line are skipped."""
    out = []
    for n, row in enumerate(csv.reader(lines), 1):
        if not row or not row[0].strip() or row[0].lstrip().startswith("#"):
            continue
        try:
            out.append((float(row[0]), float(row[1])))
        except (ValueError, IndexError):
            if out:
                raise ValueError(f"line {n}: expected timestamp,level, got {','.join(row)}") from None
    return out


@dataclass(frozen=True)
class Thresholds:
    digit: float     # a gap longer than this starts a new digit
    code: float      # a gap longer than this starts a new code


DIGIT_FACTOR = 1.6   # a new digit: a gap over 1.6 pulse lengths (see thresholds)


def thresholds(pulses: list[Pulse], timing: dict, digit: float | None = None,
               code: float | None = None) -> Thresholds:
    """Where a gap starts a new digit and a new code, unless given.

    The pulse length u is this recording's median pulse (or the published one), clamped to half to twice
    the published length. New digit: a gap over 1.6 u. No source gives the gap between pulses of one
    digit; it is taken to be about one pulse long, and the threshold sits below the shortest published
    digit gap (1 s in one source, 2 s in the other). New code: halfway between the published digit and
    code gaps, scaled by u against the published pulse."""
    u = timing["pulse_s"]
    if pulses:
        u = min(2.0 * u, max(0.5 * u, statistics.median(p.length for p in pulses)))
    scale = u / timing["pulse_s"]
    d = digit if digit is not None else DIGIT_FACTOR * u
    c = code if code is not None else (timing["digit_gap_s"] + timing["code_gap_s"]) / 2 * scale
    if not 0 < d < c:
        raise ValueError("The digit gap threshold must be below the code gap threshold")
    return Thresholds(d, c)


def clean(pulses: list[Pulse], min_pulse: float, glitch: float) -> list[Pulse]:
    """Drop spikes shorter than `glitch`, join pulses split by a dropout shorter than `glitch`, then drop
    pulses shorter than `min_pulse` (contact bounce, and the fast codes sent before the slow ones)."""
    joined: list[Pulse] = []
    for p in sorted((p for p in pulses if p.length >= glitch), key=lambda p: p.start):
        if joined and p.start - joined[-1].end < glitch:
            last = joined.pop()
            p = Pulse(last.start, max(last.end, p.end) - last.start)
        joined.append(p)
    return [p for p in joined if p.length >= min_pulse]


def group(pulses: list[Pulse], th: Thresholds) -> list[list[int]]:
    """Codes as lists of digits: pulses closer than the digit threshold count up one digit, a longer gap
    starts the next digit, a gap longer than the code threshold the next code."""
    codes: list[list[int]] = []
    prev = None
    for p in pulses:
        gap = None if prev is None else p.start - prev.end
        if gap is None or gap > th.code:
            codes.append([1])
        elif gap > th.digit:
            codes[-1].append(1)
        else:
            codes[-1][-1] += 1
        prev = p
    return codes


def numbers_from_groups(groups: list[list[int]]) -> tuple[list[int], list[str]]:
    """Each code's digits as a number. A single digit stays a single digit (an engine id, the goose
    pulse, or the separator, which is one pulse)."""
    out, notes = [], []
    for digits in groups:
        if any(d > 9 for d in digits):
            notes.append(f"A digit of {max(digits)} pulses: more than 9, check the timing options")
        if len(digits) > 2:
            notes.append(f"{len(digits)} digits in one code ({'-'.join(map(str, digits))}): this engine "
                         "sends two-digit codes; check the timing options")
        out.append(int("".join(str(d) for d in digits)) if all(d <= 9 for d in digits) else -1)
    return [n for n in out if n >= 0], notes


def decode_pulses(test: str, pulses: list[Pulse], table: Table, min_pulse: float = 0.15,
                  glitch: float = 0.08, digit_gap: float | None = None,
                  code_gap: float | None = None) -> tuple[Decoded, list[list[int]], Thresholds]:
    kept = clean(pulses, min_pulse, glitch)
    th = thresholds(kept, table.timing, digit_gap, code_gap)
    groups = group(kept, th)
    numbers, notes = numbers_from_groups(groups)
    decoded = decode_codes(test, numbers, table)
    decoded.notes[:0] = notes
    return decoded, groups, th


# --- the command ----------------------------------------------------------------------------------

def add_parser(sub) -> None:
    p = sub.add_parser("eec4", help="Ford EEC-IV self-test codes (1987 Bronco II, no OBD-II): decode, list, "
                       "how to run the test (offline)")
    a = p.add_subparsers(dest="action", required=True)
    d = a.add_parser("decode", help="decode codes as read (e.g. KOEO 11 10 21), or a timed pulse recording")
    d.add_argument("test", help="KOEO, KOER or memory")
    d.add_argument("codes", nargs="*", type=int, help="the numbers in the order read; 10 (or 1) is the "
                   "separator; in KOER a leading single digit is the engine id")
    d.add_argument("--pulses", metavar="FILE", help="CSV of timestamp,level from a logger on the STO pin")
    d.add_argument("--durations", metavar="ON,OFF,ON,...", help="pulse and gap lengths in seconds, in turn, "
                   "starting with a pulse")
    d.add_argument("--active", choices=("low", "high"), default="low",
                   help="which level of --pulses is a pulse (default low: STO is pulled to ground)")
    d.add_argument("--threshold", type=float, help="level between off and on (default: halfway between "
                   "the lowest and highest in the file)")
    d.add_argument("--min-pulse", type=float, default=0.15, metavar="S",
                   help="drop pulses shorter than this: bounce and fast codes (default 0.15)")
    d.add_argument("--glitch", type=float, default=0.08, metavar="S",
                   help="join pulses split by a dropout shorter than this (default 0.08)")
    d.add_argument("--digit-gap", type=float, metavar="S", help="a gap longer than this starts a new digit "
                   "(default: from the published timing, scaled to the recording)")
    d.add_argument("--code-gap", type=float, metavar="S", help="a gap longer than this starts a new code")
    c = a.add_parser("codes", help="the code table, each row with its sources")
    c.add_argument("--test", help="only codes of KOEO, KOER or memory")
    a.add_parser("howto", help="the test connector, what to bridge, what a meter or lamp shows, "
                 "KOEO and KOER steps")


def _src(keys) -> str:
    return ", ".join(keys)


def _describe(n: int, test: str, table: Table) -> list[str]:
    c = table.codes.get(n)
    if c is None:
        return [f"  {n}  unknown: not in the table for this engine"]
    lines = [f"  {n}  {c.meaning}"]
    flags = []
    if test not in c.tests:
        flags.append(f"not listed for {test} on this engine (listed: {', '.join(c.tests)})")
    if c.applies:
        flags.append(c.applies)
    if c.status != "agree":
        flags.append({"single": "one source", "differ": "sources differ"}[c.status])
    if flags:
        lines.append(f"      ({'; '.join(flags)})")
    if c.note:
        lines.append(f"      note: {c.note}")
    lines.append(f"      sources: {_src(c.sources)}" + (f"; Ford step {c.ford_steps}" if c.ford_steps else ""))
    return lines


def print_decoded(dec: Decoded, table: Table, out=None) -> None:
    out = out or sys.stdout
    print(f"{dec.test} self-test, {table.vehicle.get('name', 'EEC-IV')}. Meanings from public sources, "
          "not checked on the truck.", file=out)
    if dec.test == "KOER":
        if dec.engine_id is not None:
            print(f"Engine identification: {dec.engine_id} pulses", file=out)
        if dec.dynamic_pulse:
            print("Goose pulse seen (dynamic response test)", file=out)
    sections = []
    if dec.test == "memory":
        sections.append(("Continuous memory", dec.memory, "memory"))
    else:
        sections.append(("On-demand" if dec.test == "KOEO" else "Codes", dec.on_demand, dec.test))
        if dec.test == "KOEO" and dec.separator:
            sections.append(("Separator, then continuous memory", dec.memory, "memory"))
    for title, numbers, test in sections:
        print(f"{title}:", file=out)
        if not numbers:
            print("  (none)", file=out)
        for n in numbers:
            for line in _describe(n, test, table):
                print(line, file=out)
    for note in dec.notes:
        print(f"note: {note}", file=out)


def _codes(args, table: Table) -> int:
    only = normalize_test(args.test) if args.test else None
    v = table.vehicle
    print(f"{v.get('name', '')}: {v.get('code_format', '')} codes. Every row is from public sources and "
          "unverified on the truck.")
    for c in sorted(table.codes.values(), key=lambda c: c.code):
        if only and only not in c.tests:
            continue
        mark = {"agree": "", "single": " [one source]", "differ": " [sources differ]"}[c.status]
        extra = f" [{c.applies}]" if c.applies else ""
        print(f"{c.code}  {'/'.join(c.tests):<18} {c.meaning}{mark}{extra}")
        print(f"    sources: {_src(c.sources)}")
    print("\nSources:")
    for key, s in table.sources.items():
        print(f"  {key}: {s['what']}. {s['where']}")
    return 0


def _howto(table: Table) -> int:
    v, t = table.vehicle, table.timing
    print(f"{v.get('name', '')}")
    print(f"Engine: {v.get('engine', '')} ({_src(v.get('engine_sources', []))}). {v.get('engine_note', '')}")
    print(f"Codes: {v.get('code_format', '')} ({_src(v.get('code_format_sources', []))}).")
    print("All of this is from public sources, not checked on the truck.\n")
    by_topic = {h["topic"]: h for h in table.howto}
    for topic in HOWTO_ORDER:
        h = by_topic.get(topic)
        if h is None:
            continue
        print(f"{topic.upper()}: {h['text']}.")
        if h.get("note"):
            print(f"  note: {h['note']}.")
        print(f"  sources: {_src(h['sources'])}")
    print(f"\nTIMING: pulse about {t['pulse_s']} s, digit gap about {t['digit_gap_s']} s, code gap about "
          f"{t['code_gap_s']} s, about {t['separator_gap_s']} s each side of the separator.")
    for key in TIMING_KEYS:
        note = t.get(key.removesuffix("_s") + "_note")
        if note:
            print(f"  {key}: {note}.")
    if t.get("fast_codes_note"):
        print(f"  {t['fast_codes_note']}.")
    for e in table.engine_ids:
        print(f"ENGINE ID (KOER): {e['pulses']} pulses for {e['cylinders']} cylinders. {e.get('note', '')}.")
    passed = next(c for c in table.codes.values() if c.role == "pass")
    print(f"PASS: {passed.code}. SEPARATOR: one pulse, written {table.separator()} here.")
    print("\nDecode what you read: obd2tool eec4 decode KOEO 11 10 11; a logger file: "
          "obd2tool eec4 decode KOEO --pulses FILE.csv")
    return 0


def command(args) -> int:
    try:
        table = load()
        if args.action == "codes":
            return _codes(args, table)
        if args.action == "howto":
            return _howto(table)
        test = normalize_test(args.test)
        given = [bool(args.codes), bool(args.pulses), bool(args.durations)]
        if sum(given) != 1:
            print("obd2tool eec4 decode: give the codes, --pulses FILE or --durations, one of them",
                  file=sys.stderr)
            return 2
        if args.codes:
            print_decoded(decode_codes(test, args.codes, table), table)
            return 0
        if args.pulses:
            with open(args.pulses, encoding="utf-8", newline="") as f:
                pulses = pulses_from_samples(read_samples(f), args.active, args.threshold)
        else:
            pulses = pulses_from_durations([float(x) for x in args.durations.split(",") if x.strip()])
        dec, groups, th = decode_pulses(test, pulses, table, args.min_pulse, args.glitch, args.digit_gap,
                                        args.code_gap)
        print(f"{len(pulses)} pulses; new digit after a gap over {th.digit:.2f} s, new code over "
              f"{th.code:.2f} s; read: {' '.join('-'.join(map(str, g)) for g in groups) or '(nothing)'}")
        print_decoded(dec, table)
        return 0
    except (ValueError, OSError) as e:
        print(f"obd2tool eec4: {e}", file=sys.stderr)
        return 2

