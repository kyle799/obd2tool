"""Practice mode (`--sim`): any command against the built-in made-up car (sim.practice_car), with its data
kept in the `sim` subfolder of the data directory, apart from real vehicles' data."""

import json
import re

import pytest

from obd2tool import approvals, cli, logfile, sim

VIN = sim.PRACTICE_VIN.decode()


@pytest.fixture
def data(monkeypatch, tmp_path):
    """A data directory that already holds a real car's files, and no adapter anywhere."""
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("OBD2TOOL_PORT", raising=False)
    monkeypatch.setattr(cli, "list_ports", lambda: [])
    monkeypatch.setattr(cli, "open_serial", lambda port, baud: pytest.fail("--sim opened a serial port"))
    approvals.Approvals(tmp_path / "approvals.json").grant("coding", "real-car", 1, "terminal")
    (tmp_path / "provenance.json").write_text('{"real": true}\n')
    (tmp_path / "snapshots").mkdir()
    (tmp_path / "snapshots" / "real-ecus.json").write_text("{}\n")
    return tmp_path


def tree(root, skip="sim"):
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*"))
            if p.is_file() and p.relative_to(root).parts[0] != skip}


def answer(monkeypatch, text):
    asked = []
    monkeypatch.setattr(approvals.Approvals.require, "__defaults__",
                        (lambda prompt: asked.append(prompt) or text, approvals.DEFAULT_HOURS, None))
    return asked


def test_baseline_end_to_end_writes_only_under_sim(data, capsys):
    real = tree(data)
    assert cli.main(["--sim", "baseline", "--label", "practice", "--uds11", "700-7FF", "--tp20", "01-7F"]) == 0
    out = capsys.readouterr()
    assert out.err.startswith("SIMULATOR:") and "Nothing is connected" in out.err and str(data / "sim") in out.err
    for text in ("ELM327", VIN, "P0133", "6 of 7 complete", "7E0/7E8", "710/718", "SIM-GATEWAY-0001",
                 "tp20 01", "tp20 17", "SIM-TP-BODY-17", "engine_rpm"):
        assert text in out.out, text
    assert tree(data) == real                                      # the real car's files: untouched
    written = sorted(str(p.relative_to(data / "sim")) for p in (data / "sim").rglob("*") if p.is_file())
    assert [re.sub(r"^snapshots/.*-", "snapshots/", w) for w in written] == [
        "provenance.json", "snapshots/ecus.json", "snapshots/modules.json"]
    register = (data / "sim" / "provenance.json").read_text()
    assert "practice" in register and VIN not in register
    assert logfile.data_dir() == data                              # practice mode ends with the run


def test_clear_codes_with_a_terminal_approval(data, monkeypatch, capsys):
    real = tree(data)
    asked = answer(monkeypatch, "y")
    assert cli.main(["--sim", "clear-codes"]) == 0
    out = capsys.readouterr()
    assert len(asked) == 1 and "SIMULATOR:" in out.err
    assert out.out.index("P0133") < out.out.index("Confirmed by: ['7E8']") < out.out.index("0 of 7 complete")
    [log] = (data / "sim" / "runs").glob("*-clear-codes.jsonl")
    records = [json.loads(line) for line in log.read_text().splitlines()]
    assert records[0]["before"]["stored"] == {"7E8": ["P0133"]} and records[1]["after"]["stored"] == {"7E8": []}
    # the approval is the practice car's, kept in the sim folder; the real car's grant is as it was
    assert cli.main(["--sim", "approvals"]) == 0
    listed = capsys.readouterr().out
    assert "clear-codes" in listed and "real-car" not in listed
    assert cli.main(["approvals"]) == 0
    listed = capsys.readouterr().out
    assert "real-car" in listed and "clear-codes" not in listed
    assert not (data / "runs").exists() and tree(data) == real
    # the car is new each run: the codes are back, and the approval still holds
    assert cli.main(["--sim", "dtc"]) == 0 and "ECU 7E8: P0133" in capsys.readouterr().out
    assert cli.main(["--sim", "clear-codes", "--tp20", "17"]) == 0 and len(asked) == 1


def test_relayed_approval_and_refusal_without_one(data, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", open("/dev/null"))
    assert cli.main(["--sim", "write-did", "--tx", "7E0", "0600", "0A0BFF"]) == 2      # no approval, no terminal
    assert cli.main(["--sim", "approve", "coding", "--owner-said", "practice: change 0600"]) == 0
    assert "relayed: practice: change 0600" in capsys.readouterr().out
    assert cli.main(["--sim", "write-did", "--tx", "7E0", "0600", "0A0BFF"]) == 0
    assert "read back: 0A 0B FF  OK" in capsys.readouterr().out
    assert "relayed: practice: change 0600" in next((data / "sim" / "runs").glob("*-coding.jsonl")).read_text()
    assert cli.main(["--sim", "write-did", "--tx", "7E0", "0601", "02"]) == 2          # wants security access
    assert "security access" in capsys.readouterr().err
    assert cli.main(["--sim", "io-control", "--tx", "7E0", "0100", "FF", "--seconds", "0"]) == 2   # another capability
    # a real car's approval does not carry into practice, nor practice's out of it
    grants = json.loads((data / "approvals.json").read_text())["grants"]
    assert [(g["capability"], g["vehicle"]) for g in grants] == [("coding", "real-car")]


def test_active_tests_and_module_reads(data, monkeypatch, capsys):
    answer(monkeypatch, "y")
    assert cli.main(["--sim", "io-control", "--tx", "7E0", "0100", "FF", "--seconds", "0"]) == 0
    assert "while driven: FF" in capsys.readouterr().out
    assert cli.main(["--sim", "routine", "--tx", "7E0", "results", "0203"]) == 0
    assert "module answered: 00 2A" in capsys.readouterr().out
    assert cli.main(["--sim", "module-functions", "--tp20", "17"]) == 0
    assert "tp20 17: 01 06 01 18" in capsys.readouterr().out
    assert cli.main(["--sim", "module-dtc", "--tx", "710"]) == 0 and "U0100-00" in capsys.readouterr().out
    assert cli.main(["--sim", "live", "--count", "1"]) == 0 and "vehicle_speed" in capsys.readouterr().out


def test_modules_tp20(data, capsys):
    assert cli.main(["--sim", "modules", "--tp20", "01-7F"]) == 0
    out = capsys.readouterr().out
    assert out.count("tp20 ") == 2 and "SIM-TP-ENGINE-01" in out and "SIM PRACTICE BODY" in out
    assert "7E0" not in out and not (data / "sim").exists()        # a read without --save writes nothing


@pytest.mark.parametrize("other", [["--replay", "tests/fixtures/synthetic_can11.json"], ["--port", "/dev/ttyUSB0"]])
def test_sim_with_replay_or_a_port_is_refused(data, capsys, other):
    assert cli.main(["--sim", *other, "info"]) == 2
    out = capsys.readouterr()
    assert "can't be combined" in out.err and out.out == "" and not (data / "sim").exists()


def test_without_sim_nothing_changes(data, capsys):
    assert cli.main(["info"]) == 2                                 # no adapter: it does not fall back to the sim
    err = capsys.readouterr().err
    assert "No adapter found" in err and "SIMULATOR" not in err and not (data / "sim").exists()


def test_practice_car_is_obviously_made_up():
    car = sim.practice_car()
    values = [m.vin for m in car.uds] + [v for m in car.uds for v in m.dids.values()]
    values += [m.ident for m in car.tp20.values()]
    # nothing shaped like a VIN (17 letters and digits in a row) except the fake one, which no real VIN
    # can equal: it contains the letter I
    runs = {r for v in values for r in re.findall(rb"[A-Za-z0-9]{17,}", v)}
    assert runs == {sim.PRACTICE_VIN} and b"I" in sim.PRACTICE_VIN and len(sim.PRACTICE_VIN) == 17
    # every piece of identification text says SIM
    for v in values:
        for word in re.findall(rb"[ -~]{4,}", v):
            assert word.startswith(b"SIM"), word
    assert sim.practice_car() is not car and sim.practice_car().uds[0] is not car.uds[0]
