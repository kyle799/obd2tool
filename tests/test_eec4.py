"""Ford EEC-IV self-test codes (ADR-0041): the code table, splitting a sequence at the separator, and
turning timed pulses into codes.

Every pulse train here is synthetic (made up from the published timing, with made-up jitter); none was
recorded from a truck."""

import io
import random

import pytest

from obd2tool import cli, eec4


@pytest.fixture(scope="module")
def table():
    return eec4.load()


SOURCES = """
[source.a]
what = "a"
where = "x"
group = "one"
[source.b]
what = "b"
where = "y"
group = "two"
[source.a2]
what = "a again"
where = "z"
group = "one"
"""

TIMING = """
[timing]
pulse_s = 0.5
pulse_sources = ["a"]
digit_gap_s = 2.0
digit_gap_sources = ["a"]
code_gap_s = 4.0
code_gap_sources = ["a"]
separator_gap_s = 6.0
separator_gap_sources = ["a"]
"""

VEHICLE = """
[vehicle]
engine_sources = ["a"]
code_format_sources = ["a"]
"""

BASE_CODES = """
[[code]]
code = 10
role = "separator"
meaning = "separator"
tests = ["KOEO"]
sources = ["a", "b"]
status = "agree"
[[code]]
code = 11
role = "pass"
meaning = "pass"
tests = ["KOEO", "KOER", "memory"]
sources = ["a", "b"]
status = "agree"
"""


def load(extra: str = "", timing: str = TIMING, codes: str = BASE_CODES) -> eec4.Table:
    return eec4.load(VEHICLE + timing + codes + extra + SOURCES)


# --- the data file -----------------------------------------------------------------------------------

def test_packaged_table_loads(table):
    assert table.codes[11].role == "pass" and table.separator() == 10
    assert table.vehicle["code_format"] == "two-digit"
    assert table.engine_id_pulses() == {3}
    assert len(table.codes) == 39
    assert all(10 <= n <= 99 for n in table.codes)


def test_every_row_names_known_sources_and_agree_rows_have_two_groups(table):
    for c in table.codes.values():
        assert c.sources and all(s in table.sources for s in c.sources)
        if c.status == "agree":
            assert len({table.sources[s]["group"] for s in c.sources}) >= 2
        else:
            assert c.note


def test_the_ford_chart_sets_which_test_a_code_belongs_to(table):
    # From Ford's 2.9L EFI column: 21 in KOEO and KOER but not in memory; 14 in memory only; 77 in KOER.
    assert table.codes[21].tests == ("KOEO", "KOER")
    assert table.codes[14].tests == ("memory",)
    assert table.codes[77].tests == ("KOER",)
    assert table.codes[89].applies.startswith("automatic")


def test_minimal_table_loads():
    t = load()
    assert set(t.codes) == {10, 11}


@pytest.mark.parametrize("extra, message", [
    ('[[code]]\ncode = 21\nmeaning = "m"\ntests = ["KOEO"]\nsources = ["a", "a2"]\nstatus = "agree"\n',
     "independent"),
    ('[[code]]\ncode = 21\nmeaning = "m"\ntests = ["KOEO"]\nsources = ["a"]\nstatus = "single"\n', "note"),
    ('[[code]]\ncode = 21\nmeaning = "m"\ntests = ["KOEO"]\nsources = ["nope"]\nstatus = "single"\nnote = "n"\n',
     "unknown source"),
    ('[[code]]\ncode = 21\nmeaning = "m"\ntests = ["KOEX"]\nsources = ["a"]\nstatus = "single"\nnote = "n"\n',
     "tests"),
    ('[[code]]\ncode = 20\nmeaning = "m"\ntests = ["KOEO"]\nsources = ["a"]\nstatus = "single"\nnote = "n"\n',
     "zero"),
    ('[[code]]\ncode = 121\nmeaning = "m"\ntests = ["KOEO"]\nsources = ["a"]\nstatus = "single"\nnote = "n"\n',
     "two-digit"),
    ('[[code]]\ncode = 11\nmeaning = "m"\ntests = ["KOEO"]\nsources = ["a"]\nstatus = "single"\nnote = "n"\n',
     "Duplicate"),
    ('[[code]]\ncode = 21\nmeaning = "m"\ntests = ["KOEO"]\nsources = ["a"]\nstatus = "maybe"\nnote = "n"\n',
     "status"),
    ('[[code]]\ncode = 21\nmeaning = "m"\ntests = ["KOEO"]\nsources = ["a", "b"]\nstatus = "agree"\nsource = "x"\n',
     "unknown keys"),
    ('[[code]]\ncode = 12\nrole = "pass"\nmeaning = "m"\ntests = ["KOEO"]\nsources = ["a", "b"]\nstatus = "agree"\n',
     "exactly one pass"),
])
def test_loader_refuses_bad_rows(extra, message):
    with pytest.raises(ValueError, match=message):
        load(extra)


def test_loader_refuses_timing_out_of_order_or_unsourced():
    with pytest.raises(ValueError, match="pulse < digit gap"):
        load(timing=TIMING.replace("code_gap_s = 4.0", "code_gap_s = 1.0"))
    with pytest.raises(ValueError, match="timing.pulse_s"):
        load(timing=TIMING.replace('pulse_sources = ["a"]', ""))


def test_loader_refuses_a_table_without_a_separator():
    with pytest.raises(ValueError, match="separator"):
        load(codes=BASE_CODES.split("[[code]]\ncode = 11")[0].replace('role = "separator"', 'role = "pass"'))


# --- code sequences ----------------------------------------------------------------------------------

def test_koeo_splits_at_the_separator(table):
    d = eec4.decode_codes("KOEO", [21, 63, 10, 14, 15], table)
    assert d.on_demand == [21, 63] and d.memory == [14, 15] and d.separator


def test_koeo_single_pulse_is_the_separator_too(table):
    d = eec4.decode_codes("koeo", [11, 1, 11], table)
    assert d.test == "KOEO" and d.on_demand == [11] and d.memory == [11]


def test_koeo_without_a_separator_says_so(table):
    d = eec4.decode_codes("KOEO", [21], table)
    assert d.on_demand == [21] and not d.separator and "No separator" in d.notes[0]


def test_koer_engine_id_and_goose_pulse(table):
    d = eec4.decode_codes("KOER", [3, 1, 12, 77], table)
    assert d.engine_id == 3 and d.dynamic_pulse and d.on_demand == [12, 77] and not d.notes


def test_koer_unexpected_engine_id_is_noted(table):
    d = eec4.decode_codes("KOER", [4, 10, 11], table)
    assert d.engine_id == 4 and d.on_demand == [11] and "expects 3" in d.notes[0]


def test_memory_read_and_bad_numbers(table):
    d = eec4.decode_codes("memory", [14, 5, 123], table)
    assert d.memory == [14] and len(d.notes) == 2


def test_unknown_test_is_refused(table):
    with pytest.raises(ValueError):
        eec4.decode_codes("KOEX", [11], table)


# --- pulses (synthetic) ------------------------------------------------------------------------------

def train(codes, pulse=0.5, inner=0.5, digit_gap=2.0, code_gap=4.0, sep_gap=6.0, jitter=0.0, seed=1,
          separator_after=None):
    """On/off durations for `codes` as the published timing describes them; synthetic."""
    rnd = random.Random(seed)
    j = lambda x: x * (1 + rnd.uniform(-jitter, jitter))
    out: list[float] = []

    def pulses(n, gap_after):
        for i in range(n):
            out.append(j(pulse))
            out.append(j(inner) if i < n - 1 else j(gap_after))

    for k, code in enumerate(codes):
        digits = [int(c) for c in str(code)]
        last = k == len(codes) - 1
        after = sep_gap if separator_after == k else code_gap
        for i, dgt in enumerate(digits):
            pulses(dgt, digit_gap if i < len(digits) - 1 else (0 if last else after))
        if separator_after == k:
            pulses(1, sep_gap)
    return out[:-1]


def decode(test, durations, table, **kw):
    return eec4.decode_pulses(test, eec4.pulses_from_durations(durations), table, **kw)


def test_pulses_exact_timing(table):
    dec, groups, _ = decode("KOEO", train([21, 63, 14], separator_after=1), table)
    assert groups == [[2, 1], [6, 3], [1], [1, 4]]
    assert dec.on_demand == [21, 63] and dec.memory == [14]


@pytest.mark.parametrize("seed", range(5))
def test_pulses_with_25_percent_jitter(table, seed):
    dec, _, _ = decode("KOEO", train([11, 23, 87, 15], separator_after=2, jitter=0.25, seed=seed), table)
    assert dec.on_demand == [11, 23, 87] and dec.memory == [15]


def test_pulses_with_a_one_second_digit_gap(table):
    # The Ranger Station's manual gives 1 s between digits and 6 s between codes.
    dec, _, _ = decode("KOEO", train([22, 31], digit_gap=1.0, code_gap=6.0, separator_after=0), table)
    assert dec.on_demand == [22] and dec.memory == [31]


def test_slow_clock_scales_the_code_gap(table):
    # Everything 60 % longer: pulse 0.8 s, digit gap 3.2 s (above the unscaled 3 s code threshold).
    durations = [x * 1.6 for x in train([12, 21])]
    dec, _, th = decode("KOER", durations, table)
    assert dec.on_demand == [12, 21] and th.code > 3.2


def test_koer_pulses_engine_id_goose_and_codes(table):
    durations = train([3, 1, 12, 77])
    dec, _, _ = decode("KOER", durations, table)
    assert dec.engine_id == 3 and dec.dynamic_pulse and dec.on_demand == [12, 77]


def test_fast_codes_and_glitches_are_cleaned(table):
    fast = [0.02, 0.02] * 19 + [0.02, 3.0]         # a burst of short pulses, then 3 s before the codes
    durations = fast + train([11])
    # a dropout of 30 ms in the middle of the first pulse of the code
    i = len(fast)
    durations[i:i + 1] = [0.24, 0.03, 0.23]
    dec, groups, _ = decode("KOEO", durations, table)
    assert groups == [[1, 1]] and dec.on_demand == [11]


def test_explicit_thresholds_are_used(table):
    dec, _, th = decode("KOEO", train([11]), table, digit_gap=1.0, code_gap=5.0)
    assert (th.digit, th.code) == (1.0, 5.0) and dec.on_demand == [11]
    with pytest.raises(ValueError):
        decode("KOEO", train([11]), table, digit_gap=5.0, code_gap=1.0)


def samples_from_durations(durations, high=12.0, low=0.3, step=0.05):
    """Periodic samples of the STO line in volts: low during a pulse (pulled to ground)."""
    edges, t = [], 0.0
    for i, d in enumerate(durations):
        edges.append((t, i % 2 == 0))
        t += d
    out, now, k = [], -1.0, 0
    end = t + 1.0
    while now < end:
        while k + 1 < len(edges) and edges[k + 1][0] <= now:
            k += 1
        on = 0 <= now and now < t and edges[k][1]
        out.append((round(now, 3), low if on else high))
        now += step
    return out


def test_csv_samples_active_low(table):
    samples = samples_from_durations(train([21, 14], separator_after=0, jitter=0.1))
    text = "timestamp,level\n# synthetic\n" + "".join(f"{t},{v}\n" for t, v in samples)
    pulses = eec4.pulses_from_samples(eec4.read_samples(io.StringIO(text)), "low")
    dec, _, _ = eec4.decode_pulses("KOEO", pulses, table)
    assert dec.on_demand == [21] and dec.memory == [14]
    # The same file read as active-high is the gaps, not the pulses: no sensible codes.
    inverted = eec4.pulses_from_samples(eec4.read_samples(io.StringIO(text)), "high")
    assert eec4.decode_pulses("KOEO", inverted, table)[0].on_demand != [21]


def test_csv_errors_and_flat_lines():
    with pytest.raises(ValueError, match="line 3"):
        eec4.read_samples(io.StringIO("0,1\n0.1,0\nx,y\n"))
    assert eec4.pulses_from_samples([(0, 5.0), (1, 5.0)]) == []
    assert eec4.pulses_from_samples([(0, 1.0)]) == []


# --- the command -------------------------------------------------------------------------------------

def test_cli_decode_codes_with_unknown(capsys):
    assert cli.main(["eec4", "decode", "KOEO", "11", "10", "21", "44"]) == 0
    out = capsys.readouterr().out
    assert "On-demand" in out and "Separator, then continuous memory" in out
    assert "44  unknown" in out
    assert "21  Engine coolant temperature" in out and "not listed for memory" in out


def test_cli_decode_pulses_file(tmp_path, capsys):
    samples = samples_from_durations(train([11, 11], separator_after=0))
    f = tmp_path / "sto.csv"
    f.write_text("timestamp,level\n" + "".join(f"{t},{v}\n" for t, v in samples))
    assert cli.main(["eec4", "decode", "KOEO", "--pulses", str(f)]) == 0
    out = capsys.readouterr().out
    assert "read: 1-1 1 1-1" in out and out.count("System pass") == 2


def test_cli_decode_durations_and_argument_errors(capsys):
    assert cli.main(["eec4", "decode", "KOER", "--durations",
                     ",".join(str(x) for x in train([3, 1, 77]))]) == 0
    assert "Engine identification: 3" in capsys.readouterr().out
    assert cli.main(["eec4", "decode", "KOEO"]) == 2
    assert cli.main(["eec4", "decode", "KOEO", "11", "--durations", "0.5"]) == 2
    assert cli.main(["eec4", "decode", "KOEX", "11"]) == 2


def test_cli_codes_and_howto(capsys):
    assert cli.main(["eec4", "codes", "--test", "KOER"]) == 0
    out = capsys.readouterr().out
    assert "77  KOER" in out and "\n14  " not in out and "Sources:" in out
    assert cli.main(["eec4", "howto"]) == 0
    out = capsys.readouterr().out
    assert "STI" in out and "SIG RTN" in out and "KOER" in out and "sources:" in out
