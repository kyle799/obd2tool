"""Stationary maintenance procedures (ADR-0040): `[[procedure]]` rows in the vehicle profile and the `procedure`
command. Everything that sends runs on the made-up practice car and its made-up profile `sim-practice`."""

import builtins
import json

import pytest

from obd2tool import approvals, cli, procedure, profiles, regen, sim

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
address = 0x53
source = "synthetic, for tests"
verified = false
"""
ROW = ('\n[[procedure]]\nname = "p"\nmodule = "engine"\nkind = "parking-brake"\nprocedure = "made up"\n'
       'source = "synthetic"\nverified = false\n')
PRACTICE = ["1003", "31010B01", "220B00", "31010B02", "220B00"]     # the practice car's made-up procedure


# --- the profile rows ---

def test_a_row_parses_with_its_steps():
    p = profiles.parse(BASE + ROW + 'steps = [\n  { description = "open", request = "1003  31010B01", wait_s = 2.0 },\n'
                       '  { description = "change the pads", pause = true },\n]\n')
    r = p.procedure("p")
    assert [s.description for s in r.steps] == ["open", "change the pads"]
    assert r.steps[0].requests() == [b"\x10\x03", b"\x31\x01\x0b\x01"] and r.steps[0].wait_s == 2.0
    assert r.steps[1].pause and r.steps[1].requests() == [] and r.requests() == [b"\x10\x03", b"\x31\x01\x0b\x01"]
    assert "Procedures:" in p.show() and "p: parking-brake, module engine, 2 step(s), requests known for 1" in p.show()
    unknown = profiles.parse(BASE + ROW.replace('"engine"', '"tp"') + 'steps = [{ description = "group 007" }]\n')
    assert "requests NOT KNOWN" in unknown.procedures[0].summary()


@pytest.mark.parametrize("extra, why", [
    (ROW, "duplicate procedure name"),
    ('steps = [{ request = "1003" }]\n', "missing `description`"),
    ('steps = [{ description = "x", request = "100" }]\n', "`request` is one or more requests"),
    ('steps = [{ description = "x", wait = 1.0 }]\n', "unknown key `wait`"),
    ('steps = [{ description = "x", wait_s = 1 }]\n', "`wait_s` must be float"),
    ('steps = [{ description = "x", wait_s = 900.0 }]\n', "0 to 600"),
    ('steps = [{ description = "x", pause = "yes" }]\n', "`pause` must be bool"),
    ('steps = ["x"]\n', "a step is a table"),
    ('steps = "x"\n', "`steps` must be list"),
    ('protocol = "kwp"\n', "`protocol` must be uds"),
    ('colour = "red"\n', "unknown key"),
])
def test_bad_rows_are_refused(extra, why):
    with pytest.raises(profiles.ProfileError, match=why):
        profiles.parse(BASE + ROW + extra)


def test_missing_module_and_missing_keys_are_refused():
    with pytest.raises(profiles.ProfileError, match="is not a"):
        profiles.parse(BASE + ROW.replace('"engine"', '"ghost"'))
    with pytest.raises(profiles.ProfileError, match="missing `kind`"):
        profiles.parse(BASE + ROW.replace('kind = "parking-brake"\n', ""))
    assert profiles.parse(BASE + ROW.replace('"engine"', '"tp"') + 'protocol = "uds"\n').procedures[0].protocol == "uds"


def test_a_local_row_with_steps_is_written_back_as_valid_toml():
    row = {"module": "engine", "name": "p", "kind": "k", "procedure": "made up", "source": "s", "verified": False,
           "steps": [{"description": 'say "x"', "request": "1003", "wait_s": 1.5, "pause": True}]}
    text = profiles.row_text("procedure", row)
    assert profiles.parse(BASE + "\n" + text).procedures[0].steps[0] == profiles.Step('say "x"', "1003", 1.5, True)


def test_the_real_vehicles_rows_are_sourced_unverified_and_have_no_request():
    q5, ram, q7 = profiles.load("audi-q5-2011"), profiles.load("ram-2500-2022"), profiles.load("audi-q7-2009")
    assert [r.name for r in q5.procedures] == ["epb-pad-change"]
    assert q5.module("parking-brake").address == 0x53 and "007" in q5.procedures[0].steps[0].description
    assert [r.name for r in ram.procedures] == ["abs-bleed", "abs-initialization"]
    assert all(r.module == "abs" for r in ram.procedures) and "08-222-24" in ram.procedures[1].source
    assert q7.procedures == () and "Foot-operated" in next(f.text for f in q7.facts if f.about == "parking brake")
    for r in (*q5.procedures, *ram.procedures):
        assert not r.verified and r.source and r.requests() == []
    practice = profiles.load(regen.PRACTICE_PROFILE).procedures
    assert all("made up" in r.source and not r.verified for r in practice)


# --- the command, on the practice car ---

@pytest.fixture
def car(monkeypatch, tmp_path):
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    c = sim.practice_car()
    monkeypatch.setattr(cli.sim, "practice_car", lambda: c)
    monkeypatch.setattr(procedure, "_wait", lambda seconds, keepalive: None)
    return c


def answer(monkeypatch, text):
    asked = []
    monkeypatch.setattr(approvals.Approvals.require, "__defaults__",
                        (lambda prompt: asked.append(prompt) or text, approvals.DEFAULT_HOURS, None))
    return asked


@pytest.fixture
def enter(monkeypatch):
    """The owner pressing Enter: each prompt is kept."""
    prompts = []
    monkeypatch.setattr(builtins, "input", lambda prompt="": prompts.append(prompt) or "")
    return prompts


def run(capsys, *argv, can=False):
    code = cli.main(["--sim", *(["--can", "sim"] if can else []), "procedure", "--vehicle", *argv])
    out = capsys.readouterr()
    return code, out.out, out.err


def sent(c) -> list[str]:
    """The routine requests (31) the practice engine received, in order."""
    return [h.hex().upper() for h in c.uds[0].history]


def run_log(tmp_path, capability):
    [log] = (tmp_path / "sim" / "runs").glob(f"*-{capability}.jsonl")
    return [json.loads(line) for line in log.read_text().splitlines()]


def test_no_request_known_shows_the_procedure_and_how_to_find_it_and_sends_nothing(car, monkeypatch, capsys,
                                                                                    tmp_path):
    asked = answer(monkeypatch, "y")
    code, out, _ = run(capsys, "audi-q5-2011")
    assert code == 0 and "Procedure epb-pad-change (parking-brake)" in out and "address 53" in out
    assert "UNVERIFIED" in out and "1. Basic Settings 04, group 007" in out and "2. [Enter first]" in out
    assert "No request is known" in out and "send --tp20 53" in out and "F17" in out
    code, out, _ = run(capsys, "ram-2500-2022", "abs-bleed")
    assert code == 0 and "bypass cable" in out and "bus record" in out and "747" in out
    assert asked == [] and sent(car) == [] and not (tmp_path / "sim" / "runs").exists()


def test_several_rows_and_no_name_lists_them(car, capsys):
    code, out, _ = run(capsys, "ram-2500-2022")
    assert code == 0 and "name one" in out and "abs-initialization: abs-initialization" in out
    code, _, err = run(capsys, "ram-2500-2022", "nope")
    assert code == 2 and "no procedure 'nope'" in err
    code, _, err = run(capsys, "audi-q7-2009")
    assert code == 2 and "no maintenance procedures" in err


def test_dry_run_shows_the_steps_and_sends_nothing(car, monkeypatch, capsys, enter):
    asked = answer(monkeypatch, "y")
    code, out, _ = run(capsys, "sim-practice", "--dry-run")
    assert code == 0 and asked == [] and enter == [] and sent(car) == []
    assert "31 01 0B 01              CHANGE: runs a routine" in out and "4. [Enter first] Pads changed" in out
    assert "Approval: active-test" in out and "Vehicle: 0 km/h, engine off." in out and "Dry run" in out


def test_steps_run_in_order_with_the_owner_pressing_enter(car, monkeypatch, capsys, enter, tmp_path):
    asked = answer(monkeypatch, "y")
    code, out, _ = run(capsys, "sim-practice", "practice-epb-pads")
    assert code == 0 and len(asked) == 1 and len(enter) == 1 and "Step 4: Pads changed" in enter[0]
    assert sent(car) == ["31010B01", "31010B02"] and car.uds[0].parking_brake.open is False
    assert out.index("> 31 01 0B 01") < out.index("< 62 0B 00 01") < out.index("> 31 01 0B 02") \
        < out.index("< 62 0B 00 00") < out.index("Done: 5 step(s).")
    records = run_log(tmp_path, "active-test")
    assert records[0]["procedure"] == "practice-epb-pads" and records[0]["capability"] == "active-test"
    assert [r["sent"] for r in records if "sent" in r] == ["10 03", "31 01 0B 01", "22 0B 00", "31 01 0B 02", "22 0B 00"]
    assert records[-1]["done"] is True


def test_approval_refused_sends_nothing(car, monkeypatch, capsys, enter):
    answer(monkeypatch, "n")
    code, _, err = run(capsys, "sim-practice")
    assert code == 2 and "Not approved" in err and sent(car) == [] and enter == []


def test_a_refused_step_stops_the_procedure(car, monkeypatch, capsys, enter, tmp_path):
    answer(monkeypatch, "y")
    car.uds[0].parking_brake.open_rid = 0x0BFF            # the open routine is not there: the module refuses it
    code, out, err = run(capsys, "sim-practice")
    assert code == 2 and "Step 2: the module did not accept 31 01 0B 01" in err and "not run" in err
    assert sent(car) == ["31010B01"] and enter == [] and "Done" not in out
    assert "error" in run_log(tmp_path, "active-test")[-1]


def test_ctrl_c_at_a_pause_stops_before_the_step(car, monkeypatch, capsys, tmp_path):
    answer(monkeypatch, "y")

    def interrupt(prompt=""):
        raise KeyboardInterrupt
    monkeypatch.setattr(builtins, "input", interrupt)
    code, out, _ = run(capsys, "sim-practice")
    assert code == 0 and "stopped at step 4" in out and sent(car) == ["31010B01"]
    assert car.uds[0].parking_brake.open and run_log(tmp_path, "active-test")[-1]["stopped"] == 4


def test_moving_is_refused(car, monkeypatch, capsys, enter):
    asked = answer(monkeypatch, "y")
    car.uds[0].speed, car.uds[0].rpm = 30, 1200
    code, _, err = run(capsys, "sim-practice", "--idle")
    assert code == 2 and "moving (30 km/h)" in err and asked == [] and sent(car) == []


def test_moving_during_a_pause_is_refused_before_the_next_step(car, monkeypatch, capsys):
    answer(monkeypatch, "y")

    def drive_off(prompt=""):
        car.uds[0].speed = 20
        return ""
    monkeypatch.setattr(builtins, "input", drive_off)
    code, _, err = run(capsys, "sim-practice")
    assert code == 2 and "moving (20 km/h)" in err and sent(car) == ["31010B01"]


def test_engine_running_needs_idle(car, monkeypatch, capsys, enter):
    answer(monkeypatch, "y")
    car.uds[0].rpm = 700
    code, _, err = run(capsys, "sim-practice")
    assert code == 2 and "engine is running" in err and sent(car) == []
    code, _, _ = run(capsys, "sim-practice", "--idle")
    assert code == 0 and sent(car) == ["31010B01", "31010B02"]


def test_capability_is_raw_when_no_list_covers_a_request():
    assert regen.capability("uds", [b"\x10\x03", b"\x31\x01\x0b\x01", b"\x22\x0b\x00"]) == "active-test"
    assert regen.capability("uds", [b"\x31\x01\x0b\x01", b"\x27\x01"]) == "raw"
    assert regen.capability("kwp", [b"\x31\xb8\x00\x07"]) == "raw"


def test_practice_profile_only_with_sim(monkeypatch, capsys):
    s = sim.practice_car()
    monkeypatch.setattr(cli, "open_serial", lambda port, baud: s)
    monkeypatch.setenv("OBD2TOOL_PORT", "/dev/sim")
    assert cli.main(["procedure", "--vehicle", "sim-practice"]) == 2
    assert "with --sim only" in capsys.readouterr().err and s.uds[0].history == []


# --- over the raw CAN link ---

def test_procedure_over_the_simulated_can_bus(car, monkeypatch, capsys, enter):
    answer(monkeypatch, "y")
    code, out, err = run(capsys, "sim-practice", can=True)
    assert code == 0, err
    assert sent(car) == ["31010B01", "31010B02"] and "< 62 0B 00 01" in out and len(enter) == 1
