"""DPF regeneration (ADR-0036): `[[regen]]` rows in the vehicle profile, the `regen` command, and the one
exception to the moving rule (a driving row). Everything that sends runs on the made-up practice car and
its made-up profile `sim-practice`."""

import json

import pytest

from obd2tool import approvals, cli, profiles, regen, sim, writes
from obd2tool.errors import WriteBlocked

BASE = """
[vehicle]
slug = "test-car"
name = "Synthetic test car 2000"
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
ROW = ('\n[[regen]]\nname = "r"\nmodule = "engine"\nmode = "parked"\nprocedure = "made up"\n'
       'source = "synthetic"\nverified = false\n')
START = ["1003", "31010A01"]          # the practice car's parked regeneration (made up)
STOP = "31020A01"


# --- the profile rows ---

def test_a_row_parses_with_its_requests_readings_and_conditions():
    p = profiles.parse(BASE + ROW + 'start = "1003  3101ABCD"\nstop = "3102ABCD"\npids = "8B, 7c,78"\n'
                       "coolant_min_c = 60.0\nfuel_min_pct = 25.0\nengine_running = true\n")
    r = p.regen("r")
    assert r.start_requests() == [b"\x10\x03", b"\x31\x01\xab\xcd"] and r.stop_requests() == [b"\x31\x02\xab\xcd"]
    assert r.pid_list() == [0x8B, 0x7C, 0x78] and r.coolant_min_c == 60.0 and r.engine_running
    assert "Regeneration:" in p.show() and "r: parked, module engine, start request known" in p.show()
    unknown = profiles.parse(BASE + ROW.replace('"engine"', '"tp"') + 'blocks = "99, 108"\n').regens[0]
    assert unknown.block_list() == [99, 108] and unknown.start_requests() == [] and "NOT KNOWN" in unknown.summary()
    driving = BASE + ROW.replace('"parked"', '"driving"') + "drive_speed_min_kmh = 60.0\ndrive_rpm_min = 2000.0\n"
    assert profiles.parse(driving).regens[0].drive_speed_min_kmh == 60.0


@pytest.mark.parametrize("extra, why", [
    (ROW, "duplicate"),
    ('start = "31010"\n', "`start` is one or more requests"),
    ('start = "zz"\n', "`start` is one or more requests"),
    ('stop = "3102ABCD"\n', "without a `start`"),
    ('pids = "8B;7C"\n', "`pids` is service 01 PIDs"),
    ('blocks = "99"\n', "needs a kwp-tp20 module"),
    ('protocol = "kwp"\n', "`protocol` must be uds"),
    ("drive_speed_min_kmh = 60.0\n", "`drive_\\*` targets"),
    ("fuel_min_pct = 120.0\n", "0 to 100"),
    ("coolant_min_c = 60\n", "must be float"),
    ('colour = "red"\n', "unknown key"),
])
def test_bad_rows_are_refused(extra, why):
    with pytest.raises(profiles.ProfileError, match=why):
        profiles.parse(BASE + ROW + extra)


def test_bad_rows_on_a_tp20_module_and_a_missing_module():
    tp = BASE + ROW.replace('"engine"', '"tp"')
    with pytest.raises(profiles.ProfileError, match="kwp or uds"):
        profiles.parse(tp + 'protocol = "obd"\n')
    with pytest.raises(profiles.ProfileError, match="groups 1 to 255"):
        profiles.parse(tp + 'blocks = "0, 300"\n')
    with pytest.raises(profiles.ProfileError, match="`mode` must be one of parked, driving"):
        profiles.parse(BASE + ROW.replace('"parked"', '"x"'))
    with pytest.raises(profiles.ProfileError, match="is not a"):
        profiles.parse(BASE + ROW.replace('"engine"', '"ghost"'))
    with pytest.raises(profiles.ProfileError, match="above `drive_rpm_max`"):
        profiles.parse(BASE + ROW.replace('"parked"', '"driving"') + "drive_rpm_min = 3000.0\ndrive_rpm_max = 2000.0\n")


def test_the_real_vehicles_rows_are_sourced_unverified_and_have_no_request():
    """docs/vehicles.md: the procedures are documented, the request bytes are not known for either car."""
    ram, jetta = profiles.load("ram-2500-2022"), profiles.load("vw-jetta-tdi-2013")
    assert [r.name for r in ram.regens] == ["forced-stationary-desoot"]
    assert [(r.name, r.mode) for r in jetta.regens] == [("regeneration-while-standing", "parked"),
                                                        ("regeneration-while-driving", "driving")]
    for r in (*ram.regens, *jetta.regens):
        assert not r.verified and r.source and not r.start and not r.stop
    assert "MC-11025642" in ram.regens[0].source and ram.regens[0].coolant_min_c == 60.0
    assert jetta.regens[0].coolant_min_c == 70.0 and jetta.regens[0].block_list() == [99, 108, 241]
    assert {(f.group, f.field) for f in jetta.block_fields} == {(99, 2), (99, 3), (99, 4), (108, 2), (108, 3)}
    practice = profiles.load(regen.PRACTICE_PROFILE)
    assert all("made up" in r.source and not r.verified for r in practice.regens)


def test_capability_is_the_one_whose_list_covers_the_changes():
    assert regen.capability("uds", [b"\x10\x03", b"\x31\x01\x0a\x01", b"\x31\x02\x0a\x01"]) == "active-test"
    assert regen.capability("uds", [b"\x2e\x06\x00\x01"]) == "coding"
    assert regen.capability("uds", [b"\x31\x01\x0a\x01", b"\x27\x01"]) == "raw"
    assert regen.capability("uds", [b"\x31\x01\xff\x00"]) == "raw"            # programming routine: not active-test
    assert regen.capability("kwp", [b"\x31\xb9\x00\x10"]) == "raw"
    assert regen.capability("uds-tp20", [b"\x31\x01\x0a\x01"]) == "raw"
    assert regen.capability("uds", [b"\x10\x03", b"\x22\xf1\x90"]) is None


# --- the command, on the practice car ---

@pytest.fixture
def car(monkeypatch, tmp_path):
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    c = sim.practice_car()
    monkeypatch.setattr(cli.sim, "practice_car", lambda: c)
    return c


def answer(monkeypatch, text):
    asked = []
    monkeypatch.setattr(approvals.Approvals.require, "__defaults__",
                        (lambda prompt: asked.append(prompt) or text, approvals.DEFAULT_HOURS, None))
    return asked


def run(capsys, *argv, can=False):
    code = cli.main(["--sim", *(["--can", "sim"] if can else []), "regen", "--vehicle", *argv])
    out = capsys.readouterr()
    return code, out.out, out.err


def routines(c) -> list[str]:
    return [h.hex().upper() for h in c.uds[0].history]


def run_log(tmp_path, capability):
    [log] = (tmp_path / "sim" / "runs").glob(f"*-{capability}.jsonl")
    return [json.loads(line) for line in log.read_text().splitlines()]


def test_no_request_known_shows_procedure_readings_and_how_to_find_it_and_sends_nothing(car, monkeypatch, capsys,
                                                                                         tmp_path):
    asked = answer(monkeypatch, "y")
    code, out, _ = run(capsys, "ram-2500-2022")
    assert code == 0 and "forced stationary desoot" in out and "MC-11025642" in out and "UNVERIFIED" in out
    assert "coolant_temp                   85 °C" in out and "dpf1_inlet_temp" in out
    assert "ok    coolant at least 60 °C" in out and "FAIL  engine running (now 0 rpm)" in out
    assert "not known yet: nothing is sent" in out and "bus record" in out and "bypass cable" in out
    code, out, _ = run(capsys, "vw-jetta-tdi-2013", "regeneration-while-driving", "--count", "2", "--interval", "0")
    assert code == 0 and "send --tp20 01" in out and "F17" in out and out.count("block 099") == 3
    assert "target: above 60 km/h, 2000-2500 rpm: not now" in out
    assert asked == [] and routines(car) == [] and not (tmp_path / "sim" / "runs").exists()


def test_several_rows_and_no_name_lists_them(car, capsys):
    code, out, _ = run(capsys, "sim-practice")
    assert code == 0 and "name one" in out and "practice-driving: driving" in out
    code, _, err = run(capsys, "sim-practice", "nope")
    assert code == 2 and "no regeneration 'nope'" in err
    code, _, err = run(capsys, "audi-q7-2009")
    assert code == 2 and "no regeneration rows" in err


def test_dry_run_shows_the_plan_and_sends_nothing(car, monkeypatch, capsys):
    asked = answer(monkeypatch, "y")
    code, out, _ = run(capsys, "sim-practice", "practice-parked", "--dry-run")
    assert code == 0 and asked == [] and routines(car) == []
    assert "31 01 0A 01              CHANGE: runs a routine" in out and "Stop, sent on Ctrl-C" in out
    assert "Approval: active-test" in out and "Vehicle: 0 km/h, engine off." in out and "Dry run" in out


def test_start_asks_once_shows_readings_live_and_stops_after_the_count(car, monkeypatch, capsys, tmp_path):
    asked = answer(monkeypatch, "y")
    code, out, _ = run(capsys, "sim-practice", "practice-parked", "--count", "3", "--interval", "0")
    assert code == 0 and len(asked) == 1
    assert routines(car) == ["31010A01", "31020A01"] and car.uds[0].running == set()
    assert out.index("> 31 01 0A 01") < out.index("Started.") < out.index("> 31 02 0A 01")
    assert "dpf_regen_status               state in progress" in out and "dpf_regen_trigger              45.1 %" in out
    records = run_log(tmp_path, "active-test")
    assert records[0]["regen"] == "practice-parked" and records[0]["forced"] is False
    assert sum("readings" in r for r in records) == 3 and records[-1] == {**records[-1], "stop": True}


def test_approval_refused_sends_nothing(car, monkeypatch, capsys):
    answer(monkeypatch, "n")
    code, _, err = run(capsys, "sim-practice", "practice-parked")
    assert code == 2 and "Not approved" in err and routines(car) == []


def test_a_failed_condition_refuses_unless_forced(car, monkeypatch, capsys, tmp_path):
    asked = answer(monkeypatch, "y")
    car.uds[0].pids[0x05] = bytes([60])                    # 20 °C
    code, _, err = run(capsys, "sim-practice", "practice-parked", "--count", "1")
    assert code == 2 and "coolant at least 60 °C (now 20 °C)" in err and "--force" in err
    assert asked == [] and routines(car) == []
    del car.uds[0].pids[0x2F]                              # fuel level not reported: not met either
    code, out, err = run(capsys, "sim-practice", "practice-parked", "--count", "1", "--interval", "0")
    assert code == 2 and "fuel at least 25 % (not reported)" in err
    code, out, _ = run(capsys, "sim-practice", "practice-parked", "--count", "1", "--interval", "0", "--force")
    assert code == 0 and routines(car) == ["31010A01", "31020A01"] and run_log(tmp_path, "active-test")[0]["forced"]


def test_ctrl_c_sends_the_stop_request(car, monkeypatch, capsys):
    answer(monkeypatch, "y")

    def interrupt(seconds, ch):
        raise KeyboardInterrupt
    monkeypatch.setattr(regen, "_wait", interrupt)
    code, out, _ = run(capsys, "sim-practice", "practice-parked")      # --count 0: until Ctrl-C
    assert code == 0 and "Ctrl-C." in out and routines(car) == ["31010A01", "31020A01"]


def test_a_refused_start_sends_nothing_more(car, monkeypatch, capsys):
    answer(monkeypatch, "y")
    del car.uds[0].routines[0x0A01]
    code, _, err = run(capsys, "sim-practice", "practice-parked", "--count", "1")
    assert code == 2 and "did not accept 31 01 0A 01" in err and routines(car) == ["31010A01"]


def test_practice_profile_only_with_sim(monkeypatch, capsys, tmp_path):
    s = sim.practice_car()
    monkeypatch.setattr(cli, "open_serial", lambda port, baud: s)
    monkeypatch.setenv("OBD2TOOL_PORT", "/dev/sim")
    assert cli.main(["regen", "--vehicle", "sim-practice", "practice-parked"]) == 2
    assert "with --sim only" in capsys.readouterr().err and s.uds[0].history == []


# --- the moving rule and its one exception (ADR-0036) ---

def test_a_parked_row_is_refused_while_moving(car, monkeypatch, capsys):
    asked = answer(monkeypatch, "y")
    car.uds[0].speed, car.uds[0].rpm = 50, 1500
    code, _, err = run(capsys, "sim-practice", "practice-parked", "--force")
    assert code == 2 and "moving (50 km/h)" in err and asked == [] and routines(car) == []


def test_a_driving_row_starts_while_moving(car, monkeypatch, capsys, tmp_path):
    asked = answer(monkeypatch, "y")
    car.uds[0].speed, car.uds[0].rpm = 80, 2200
    code, out, _ = run(capsys, "sim-practice", "practice-driving", "--count", "2", "--interval", "0")
    assert code == 0 and len(asked) == 1 and routines(car) == ["31010A02", "31020A02"]
    assert "Vehicle: 80 km/h, 2200 rpm; a driving regeneration may start while moving (ADR-0036)." in out
    assert "target: above 60 km/h, 2000-2500 rpm: IN BAND" in out
    assert "80 km/h" in run_log(tmp_path, "active-test")[0]["vehicle_state"]


def test_every_other_change_is_still_refused_while_moving(car, monkeypatch, capsys):
    answer(monkeypatch, "y")
    car.uds[0].speed, car.uds[0].rpm = 80, 2200
    for argv in (["routine", "--tx", "7E0", "start", "0A02", "--idle"],
                 ["write-did", "--tx", "7E0", "0600", "010203", "--idle"],
                 ["send", "--tx", "7E0", "31010A02", "--idle"],
                 ["io-control", "--tx", "7E0", "0100", "FF", "--idle"]):
        assert cli.main(["--sim", *argv]) == 2, argv
        assert "moving (80 km/h)" in capsys.readouterr().err
    assert routines(car) == []


def test_the_vehicle_check_is_the_parked_check_for_every_mode_but_driving():
    c = sim.practice_car()
    link = cli.Elm327Link(c)
    c.uds[0].speed = 30
    with pytest.raises(WriteBlocked, match="moving"):
        writes.check_regen_vehicle(link, "parked")
    with pytest.raises(WriteBlocked, match="moving"):
        writes.check_regen_vehicle(link, "anything else")
    assert writes.check_regen_vehicle(link, "driving").startswith("30 km/h")
    c.uds[0].speed, c.uds[0].rpm = 0, 700
    assert writes.check_regen_vehicle(link, "parked") == "0 km/h, idling at 700 rpm"   # idle is allowed


# --- over the raw CAN link ---

def test_regen_over_the_simulated_can_bus(car, monkeypatch, capsys):
    answer(monkeypatch, "y")
    code, out, err = run(capsys, "sim-practice", "practice-parked", "--count", "2", "--interval", "0", can=True)
    assert code == 0, err
    assert routines(car) == ["31010A01", "31020A01"] and "dpf1_inlet_temp" in out and "state in progress" in out


# --- `profile add-regen`: a row in the local findings file ---

TRUCK = "ram-2500-2022"     # a packaged profile with an `engine` module and one [[regen]] row
ADD = ["profile", "add-regen", TRUCK]
SRC = ["--source", "synthetic, for tests"]


def test_add_regen_writes_every_key_and_the_row_loads(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    assert cli.main([*ADD, "test-driving", "--module", "engine", "--mode", "driving", "--procedure", "made up",
                     "--protocol", "uds", "--start", "1003 3101ABCD", "--stop", "3102ABCD", "--duration", "20 min",
                     "--coolant-min-c", "60", "--fuel-min-pct", "25", "--engine-running", "--conditions", "neutral",
                     "--pids", "8B, 7C", "--drive-speed-min-kmh", "60", "--drive-rpm-min", "2000",
                     "--drive-rpm-max", "2500", "--notes", "a note", *SRC]) == 0
    assert "Recorded in" in capsys.readouterr().out
    r = profiles.load(TRUCK).regen("test-driving")
    assert (r.origin, r.module, r.mode, r.procedure, r.protocol, r.duration) == (
        "local", "engine", "driving", "made up", "uds", "20 min")
    assert r.start_requests() == [b"\x10\x03", b"\x31\x01\xab\xcd"] and r.stop_requests() == [b"\x31\x02\xab\xcd"]
    assert (r.coolant_min_c, r.fuel_min_pct, r.engine_running, r.conditions, r.pid_list()) == (
        60.0, 25.0, True, "neutral", [0x8B, 0x7C])
    assert (r.drive_speed_min_kmh, r.drive_rpm_min, r.drive_rpm_max, r.notes) == (60.0, 2000.0, 2500.0, "a note")
    assert r.source == "synthetic, for tests" and not r.verified
    assert profiles.load(TRUCK).regen("forced-stationary-desoot") is not None      # the packaged row stays
    assert profiles.check_all()[str(profiles.local_path(TRUCK))] == []


def test_add_regen_on_a_tp20_module_takes_blocks(monkeypatch, tmp_path):
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    assert cli.main(["profile", "add-regen", "vw-jetta-tdi-2013", "test-blocks", "--module", "engine",
                     "--mode", "parked", "--procedure", "made up", "--protocol", "kwp", "--blocks", "99, 108",
                     *SRC]) == 0
    assert profiles.load("vw-jetta-tdi-2013").regen("test-blocks").block_list() == [99, 108]


def test_add_regen_refuses_a_duplicate_name(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    row = ["--module", "engine", "--mode", "parked", "--procedure", "made up"]
    assert cli.main([*ADD, "forced-stationary-desoot", *row, *SRC]) == 2           # the packaged row's name
    assert "already has a regeneration named" in capsys.readouterr().err
    assert not profiles.local_path(TRUCK).exists()
    assert cli.main([*ADD, "mine", *row, *SRC]) == 0
    before = profiles.local_path(TRUCK).read_text()
    assert cli.main([*ADD, "mine", *row, "--source", "other"]) == 2               # a local row's name
    assert profiles.local_path(TRUCK).read_text() == before


@pytest.mark.parametrize("extra, why", [
    (["--module", "nope", "--mode", "parked"], "is not a [[module]] id"),
    (["--module", "engine", "--mode", "parked", "--stop", "3102ABCD"], "without a `start`"),
    (["--module", "engine", "--mode", "parked", "--start", "31 0"], "requests as hex"),
    (["--module", "engine", "--mode", "parked", "--pids", "8B;7C"], "`pids`"),
    (["--module", "engine", "--mode", "parked", "--blocks", "99"], "needs a kwp-tp20 module"),
    (["--module", "engine", "--mode", "parked", "--drive-rpm-min", "2000"], "for a driving regeneration"),
    (["--module", "engine", "--mode", "parked", "--fuel-min-pct", "120"], "0 to 100"),
    (["--module", "engine", "--mode", "parked", "--protocol", "kwp"], "`protocol` must be"),
    (["--module", "engine", "--mode", "driving", "--drive-rpm-min", "3000", "--drive-rpm-max", "2000"], "above"),
])
def test_add_regen_is_checked_by_the_loader_rules_and_writes_nothing_when_bad(monkeypatch, tmp_path, capsys,
                                                                               extra, why):
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    assert cli.main([*ADD, "bad", "--procedure", "made up", *extra, *SRC]) == 2
    err = capsys.readouterr().err
    assert why in err and "nothing was written" in err and not profiles.local_path(TRUCK).exists()


def test_add_regen_needs_a_source_or_verified(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    assert cli.main([*ADD, "r", "--module", "engine", "--mode", "parked", "--procedure", "x"]) == 2
    assert "--source" in capsys.readouterr().err and not profiles.local_path(TRUCK).exists()
