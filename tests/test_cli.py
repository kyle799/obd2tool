import json
from pathlib import Path

from obd2tool.cli import main

FIXTURE = str(Path(__file__).parent / "fixtures" / "synthetic_can11.json")


def run(capsys, *argv):
    code = main(["--replay", FIXTURE, *argv])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_info(capsys):
    code, out, _ = run(capsys, "info")
    assert code == 0 and "REDACTED000000000" in out and "ISO 15765-4" in out


def test_pids(capsys):
    code, out, _ = run(capsys, "pids")
    assert code == 0 and "0C  engine_rpm" in out and "ECU 7E9" in out


def test_dtc(capsys):
    code, out, _ = run(capsys, "dtc")
    assert code == 0
    assert "MIL ON" in out and "P0133" in out and "stored by P0133" in out


def test_dtc_readiness(capsys):
    code, out, _ = run(capsys, "dtc")
    assert code == 0
    section = out[out.index("Readiness (monitors since codes were cleared):"):].splitlines()
    assert section[1] == "  ECU 7E8: spark ignition, 6 of 7 complete"
    assert [ln.split() for ln in section[2:9]] == [
        ["Misfire", "complete"], ["Fuel", "system", "complete"], ["Components", "complete"],
        ["Catalyst", "complete"], ["Evaporative", "system", "not", "complete"],
        ["Oxygen", "sensor", "complete"], ["Oxygen", "sensor", "heater", "complete"]]
    assert section[9] == "  ECU 7E9: no monitors supported" and len(section) == 10
    assert out.index("Freeze frame 0:") < out.index("Readiness")


def test_live_decodes_bit_fields(capsys):
    code, out, _ = run(capsys, "live", "--count", "1", "--pids", "01,fuel_system_status")
    assert code == 0
    assert "mil on, dtc_count 1, ignition spark, misfire complete" in out
    assert "evaporative_system not complete" in out
    assert "fuel_system_1 closed loop (oxygen sensor feedback)" in out


def test_live_once(capsys):
    code, out, _ = run(capsys, "live", "--count", "1", "--pids", "engine_rpm,0D")
    assert code == 0 and "1726 rpm" in out and "vehicle_speed" in out


def test_unknown_pid_is_an_error(capsys):
    code, _, err = run(capsys, "live", "--count", "1", "--pids", "bogus")
    assert code == 2 and "bogus" in err


def test_log_writes_jsonl(capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    code, _, err = run(capsys, "log", "--count", "2", "--interval", "0")
    assert code == 0
    files = list((tmp_path / "logs").glob("*.jsonl"))
    records = [json.loads(ln) for ln in files[0].read_text().splitlines()]
    assert records[0]["event"] == "start" and records[-1] == {**records[-1], "event": "stop", "polls": 2}
    rpm = [r for r in records if r.get("name") == "engine_rpm"]
    assert [r["value"] for r in rpm] == [1726.0, 800.0] and rpm[0]["raw"] == "1af8"


def test_record_writes_a_replayable_transcript(capsys, tmp_path):
    out = tmp_path / "rec.json"
    assert main(["--replay", FIXTURE, "--record", str(out), "info"]) == 0
    doc = json.loads(out.read_text())
    assert doc["source"] == "recorded, VIN redacted"
    assert main(["--replay", str(out), "info"]) == 0
    assert "REDACTED000000000" in capsys.readouterr().out


def test_ecus(capsys):
    code, out, _ = run(capsys, "ecus")
    assert code == 0
    assert "ECU 7E8: ECM-EngineControl" in out and "SYNTHCAL0002" in out and "9ABCDEF0" in out
    assert "ECU 7E9: TCM-TransmissionCtl" in out


def test_ecus_save_writes_a_snapshot_outside_the_repo(capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    code, _, err = run(capsys, "ecus", "--save")
    assert code == 0 and "keep it out of the repo" in err
    [snap] = (tmp_path / "snapshots").glob("*-ecus.json")
    doc = json.loads(snap.read_text())
    assert doc["kind"] == "ecu-identity" and doc["ecus"][1]["cvns"] == ["0F1E2D3C"]
