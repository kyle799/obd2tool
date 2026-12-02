import json

import pytest

from obd2tool import snapshots
from obd2tool.cli import main


def snap(*ecus):
    return {"kind": "ecu-identity", "ecus": list(ecus)}


ECM = {"can_id": "7E8", "name": "ECM-EngineControl", "vin": "REDACTED000000000",
       "calibration_ids": ["CAL1"], "cvns": ["12345678"]}


def test_no_differences():
    assert snapshots.compare(snap(ECM), snap(ECM)) == []


def test_reflash_replacement_and_vin_change_are_reported_without_the_vin():
    new_ecm = {**ECM, "calibration_ids": ["CAL2"], "cvns": ["9ABCDEF0"], "vin": "OTHERVIN000000000"}
    tcm = {"can_id": "7E9", "name": "TCM-TransmissionCtl"}
    lines = snapshots.compare(snap(ECM), snap(new_ecm, tcm))
    assert "ECU 7E8: calibration IDs ['CAL1'] -> ['CAL2']" in lines
    assert "ECU 7E8: VIN changed (values not shown)" in lines
    assert "ECU 7E9: new (TCM-TransmissionCtl)" in lines
    assert not any("OTHERVIN" in ln for ln in lines)


def test_load_rejects_other_files(tmp_path):
    p = tmp_path / "x.json"
    p.write_text(json.dumps({"kind": "transcript"}))
    with pytest.raises(ValueError, match="not an ECU identity snapshot"):
        snapshots.load(p)


def test_compare_command(tmp_path, capsys):
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text(json.dumps(snap(ECM)))
    b.write_text(json.dumps(snap()))
    assert main(["compare", str(a), str(b)]) == 0
    assert "ECU 7E8: no longer answers (ECM-EngineControl)" in capsys.readouterr().out
    assert main(["compare", str(a), str(tmp_path / "missing.json")]) == 2
