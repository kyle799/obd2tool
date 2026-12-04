"""Service intervals (ADR-0030, RO-13): counters named in a vehicle profile, read with `service`, reset with
`service-reset` the way the row says. Everything runs on the made-up practice car."""

import json

import pytest

from obd2tool import approvals, cli, profiles

CAR = "audi-q7-2009"          # any packaged profile: the rows are added locally, in the sim data folder
SRC = ["--source", "synthetic: the simulator's practice car"]

BASE = """
[vehicle]
slug = "test-car"
name = "Synthetic test car"
make = "None"
model = "Simulator"
year = 2000
source = "synthetic, for tests"
verified = false

[[module]]
id = "engine"
name = "Engine (simulated)"
protocol = "uds"
tx = 0x7E0
source = "synthetic, for tests"
verified = false

[[module]]
id = "tp"
name = "TP2.0 module"
protocol = "kwp-tp20"
address = 0x01
source = "synthetic, for tests"
verified = false
"""
ROW = '\n[[service_interval]]\nmodule = "engine"\ndid = 0x0602\nname = "oil_life"\nsource = "synthetic"\nverified = false\n'


@pytest.fixture
def data(monkeypatch, tmp_path):
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    assert cli.main(["--sim", "profile", "add-module", CAR, "sim-engine", "Engine (simulated)", "--tx", "7E0", *SRC]) == 0
    return tmp_path


def add(*args):
    assert cli.main(["--sim", "profile", "add-service", CAR, "--tx", "7E0", *args, *SRC]) == 0


def answer(monkeypatch, text):
    asked = []
    monkeypatch.setattr(approvals.Approvals.require, "__defaults__",
                        (lambda prompt: asked.append(prompt) or text, approvals.DEFAULT_HOURS, None))
    return asked


def run_log(data, capability):
    [log] = (data / "sim" / "runs").glob(f"*-{capability}.jsonl")
    return [json.loads(line) for line in log.read_text().splitlines()]


def test_row_decodes_and_describes_its_reset():
    p = profiles.parse(BASE + ROW + 'unit = "%"\nscale = 0.5\noffset = 1.0\nreset_write = "00C6"\n')
    row = p.service_interval("oil_life")
    assert row.value(b"\x00\x10") == 9.0 and row.text(b"\x00\x10") == "9 %"
    assert row.reset_bytes() == b"\x00\xc6" and row.reset_text() == "reset: write 00 C6"
    assert "Service intervals:" in p.show() and "oil_life [%], reset: write 00 C6" in p.show()
    assert profiles.parse(BASE + ROW).service_interval("oil_life").reset_text() == "reset: not known"
    assert profiles.parse(BASE + ROW + "reset_routine = 0x0203\n").service_intervals[0].reset_text() == "reset: routine 0203"
    assert p.service_interval("nope") is None


@pytest.mark.parametrize("extra, why", [
    ('reset_write = "64"\nreset_routine = 0x0203\n', "not both"),
    ('reset_write = "6"\n', "as hex"),
    ('reset_write = "zz"\n', "as hex"),
    ("reset_routine = 0x10000\n", "more than FFFF"),
    ("scale = 0.0\n", "`scale` is 0"),
    ("scale = 2\n", "must be float"),
    ('colour = "red"\n', "unknown key"),
    (ROW, "duplicate"),
    (ROW.replace("0x0602", "0x0603"), "duplicate service interval name"),
    (ROW.replace('"engine"', '"tp"').replace("oil_life", "x"), "kwp-tp20"),
    (ROW.replace('"engine"', '"ghost"').replace("oil_life", "x"), "is not a"),
])
def test_bad_rows_are_refused(extra, why):
    with pytest.raises(profiles.ProfileError, match=why):
        profiles.parse(BASE + ROW + extra)


def test_no_packaged_profile_claims_a_service_interval_yet():
    """Nothing is known for any car (docs/vehicles.md): a row appears only with a source. The practice car's
    made-up profile has one, for `visit` (ADR-0039)."""
    assert all(not profiles.load(n, local=False).service_intervals for n in profiles.names() if n != "sim-practice")
    assert all(r.source.startswith("synthetic") for r in profiles.load("sim-practice", local=False).service_intervals)


def test_service_reads_every_counter(data, capsys):
    add("0602", "oil_life", "--unit", "%", "--reset-write", "0064")
    add("0600", "filter_life", "--reset-routine", "0203")
    add("0601", "inspection_days", "--unit", "days")
    add("F198", "locked_counter")
    capsys.readouterr()
    assert cli.main(["--sim", "service", "--vehicle", CAR]) == 0
    out = capsys.readouterr().out
    assert "oil_life                 16 %" in out and "raw 00 10" in out and "reset: write 00 64" in out
    assert "filter_life" in out and "reset: routine 0203" in out
    assert "inspection_days          1 days" in out and "reset: not known" in out
    assert "locked_counter           refused:" in out
    assert out.count("UNVERIFIED") == 4


def test_service_needs_a_profile_with_rows(data, capsys):
    assert cli.main(["--sim", "service", "--vehicle", CAR]) == 2
    assert "no service intervals yet" in capsys.readouterr().err


def test_reset_by_write_shows_asks_writes_reads_back_and_logs(data, monkeypatch, capsys):
    add("0602", "oil_life", "--unit", "%", "--reset-write", "0064")
    asked = answer(monkeypatch, "y")
    assert cli.main(["--sim", "service-reset", "--vehicle", CAR, "oil_life"]) == 0
    out = capsys.readouterr().out
    assert len(asked) == 1
    assert out.index("now: 16 %") < out.index("reset writes: 100 %") < out.index("read back: 100 %  OK")
    assert "This row is unverified" in out
    assert "To undo: write-did --tx 7E0 --rx 7E8 0602 0010" in out
    records = run_log(data, "coding")
    assert records[0]["service_interval"] == "oil_life" and records[0]["before"] == "00 10"
    assert records[-1] == {**records[-1], "after": "00 64", "verified": True}


def test_reset_by_routine_runs_under_the_active_test_approval(data, monkeypatch, capsys):
    add("0600", "filter_life", "--reset-routine", "0203")
    asked = answer(monkeypatch, "y")
    assert cli.main(["--sim", "service-reset", "--vehicle", CAR, "filter_life"]) == 0
    out = capsys.readouterr().out
    assert len(asked) == 1 and "start routine 0203" in out and "module answered: (empty)" in out and "now: 658188" in out
    assert run_log(data, "active-test")[0]["routine"] == "0203"


def test_reset_refusals_send_no_change(data, monkeypatch, capsys):
    add("0602", "oil_life", "--reset-write", "0064")
    add("0600", "no_reset_known")
    add("0601", "locked", "--reset-write", "00")
    add("0603", "missing", "--reset-write", "00")
    asked = answer(monkeypatch, "n")
    assert cli.main(["--sim", "service-reset", "--vehicle", CAR, "oil_life"]) == 2          # the owner says no
    assert len(asked) == 1
    assert cli.main(["--sim", "service-reset", "--vehicle", CAR, "no_reset_known"]) == 2
    assert "not known yet" in capsys.readouterr().err
    assert cli.main(["--sim", "service-reset", "--vehicle", CAR, "nope"]) == 2
    assert "no service interval 'nope'" in capsys.readouterr().err
    assert cli.main(["--sim", "service-reset", "--vehicle", CAR, "missing"]) == 2           # the module refuses the read
    capsys.readouterr()
    answer(monkeypatch, "y")
    assert cli.main(["--sim", "service-reset", "--vehicle", CAR, "locked"]) == 2            # wants security access
    assert "security access" in capsys.readouterr().err
    assert not list((data / "sim" / "runs").glob("*-active-test.jsonl"))


def test_reset_already_at_the_value_sends_nothing(data, monkeypatch, capsys):
    add("0602", "oil_life", "--reset-write", "0010")
    asked = answer(monkeypatch, "y")
    assert cli.main(["--sim", "service-reset", "--vehicle", CAR, "oil_life"]) == 0
    assert asked == [] and "Already at the reset value" in capsys.readouterr().out


def test_reset_value_of_the_wrong_length_is_refused(data, monkeypatch, capsys):
    add("0602", "oil_life", "--reset-write", "64")
    answer(monkeypatch, "y")
    assert cli.main(["--sim", "service-reset", "--vehicle", CAR, "oil_life"]) == 2
    assert "Nothing was sent" in capsys.readouterr().err
