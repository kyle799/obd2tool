"""The provenance register (ADR-0018). Synthetic data only: the VINs here are made up."""

import json

import pytest

from obd2tool import provenance
from obd2tool.approvals import vehicle_key
from obd2tool.cli import main

VIN = "REDACTED000000000"
OTHER_VIN = "REDACTED999999999"
ECM = {"can_id": "7E8", "name": "ECM-EngineControl", "vin": VIN, "calibration_ids": ["CAL1"],
       "cvns": ["12345678"], "service09": ["02", "04", "06"]}
TCM = {"can_id": "7E9", "name": "TCM-TransmissionCtl", "vin": VIN, "calibration_ids": ["TCAL1"], "cvns": None}
ABS = {"can_id": "7EA", "name": None, "vin": None, "calibration_ids": None, "cvns": None}


def ecus(taken, *entries):
    return {"kind": "ecu-identity", "taken": taken, "adapter": "synthetic", "ecus": list(entries)}


def modules(taken, *entries):
    return {"kind": "module-scan", "taken": taken, "adapter": "synthetic", "modules": list(entries)}


T1, T2, T3 = "2026-01-10T09:00:00+0000", "2026-03-05T09:00:00+0000", "2026-06-20T09:00:00+0000"


@pytest.fixture
def reg(tmp_path):
    return provenance.Register(tmp_path / "provenance.json")


def test_ingest_keys_the_vehicle_by_hash_and_records_each_module(reg):
    r = reg.add(ecus(T1, ECM, TCM, ABS), "q7")
    assert r["vehicle"] == vehicle_key(VIN) and r["new"] == ["7E8", "7E9", "7EA"] and r["mismatch"] == []
    v = reg.vehicles[vehicle_key(VIN)]
    assert v["label"] == "q7"
    ecm = v["modules"]["7E8"]
    assert ecm["first_seen"] == ecm["last_seen"] == T1
    assert ecm["identifiers"] == {"name": "ECM-EngineControl", "calibration_ids": ["CAL1"],
                                  "cvns": ["12345678"], "service09": ["02", "04", "06"]}
    assert (ecm["vin"], ecm["origin"], ecm["history"], ecm["notes"]) == ("match", "unknown", [], [])
    assert v["modules"]["7EA"]["vin"] == "not reported" and v["modules"]["7EA"]["identifiers"] == {}


def test_module_scan_snapshots_are_ingested_too(reg):
    m = {"id": "7E0/7E8", "kind": "uds", "spare_part_number": "PART-1", "software_version": "0010",
         "serial_number": "SN1", "vin": VIN}
    tp = {"id": "tp20 01", "kind": "tp20", "error": "1A 9B: no answer"}
    reg.add(modules(T1, m, tp))
    mods = reg.vehicles[vehicle_key(VIN)]["modules"]
    assert mods["7E0/7E8"]["identifiers"] == {"spare_part_number": "PART-1", "software_version": "0010",
                                              "serial_number": "SN1"}
    assert mods["tp20 01"]["identifiers"] == {} and mods["tp20 01"]["vin"] == "not reported"


def test_same_snapshot_twice_changes_nothing(reg):
    reg.add(ecus(T1, ECM, TCM), "q7")
    reg.save()
    before = reg.path.read_text()
    r = reg.add(ecus(T1, ECM, TCM), "q7")
    reg.save()
    assert r["same"] == ["7E8", "7E9"] and r["new"] == r["added"] == []
    assert reg.path.read_text() == before
    again = provenance.Register(reg.path)
    again.add(ecus(T1, ECM, TCM))
    assert again.vehicles == json.loads(before)["vehicles"]


def test_changes_are_recorded_with_their_date(reg):
    reg.add(ecus(T1, ECM, TCM))
    reg.add(ecus(T2, {**ECM, "calibration_ids": ["CAL2"], "cvns": ["9ABCDEF0"]}, TCM))
    mods = reg.vehicles[vehicle_key(VIN)]["modules"]
    ecm = mods["7E8"]
    assert ecm["history"] == [
        {"date": T2, "field": "calibration_ids", "old": ["CAL1"], "new": ["CAL2"]},
        {"date": T2, "field": "cvns", "old": ["12345678"], "new": ["9ABCDEF0"]}]
    assert ecm["identifiers"]["calibration_ids"] == ["CAL2"]
    assert (ecm["first_seen"], ecm["last_seen"]) == (T1, T2)
    assert mods["7E9"]["history"] == [] and mods["7E9"]["last_seen"] == T2


def test_a_value_missing_once_is_not_a_change(reg):
    reg.add(ecus(T1, ECM, TCM))
    reg.add(ecus(T2, {**ECM, "name": None, "cvns": None}, TCM))
    ecm = reg.vehicles[vehicle_key(VIN)]["modules"]["7E8"]
    assert ecm["history"] == [] and ecm["identifiers"]["name"] == "ECM-EngineControl"


def test_vin_mismatch_is_flagged_and_no_vin_is_stored(reg):
    donor = {"can_id": "7EB", "name": "BCM", "vin": OTHER_VIN, "calibration_ids": None, "cvns": None,
             "note_field": f"built for {OTHER_VIN}"}
    r = reg.add(ecus(T1, ECM, TCM, donor), "q7")
    reg.save()
    assert r["mismatch"] == ["7EB"]
    bcm = reg.vehicles[vehicle_key(VIN)]["modules"]["7EB"]
    assert bcm["vin"] == "mismatch" and bcm["vin_hash"] == vehicle_key(OTHER_VIN)
    assert bcm["identifiers"]["note_field"] == provenance.WITHHELD
    text = reg.path.read_text() + "\n".join(reg.describe())
    assert VIN not in text and OTHER_VIN not in text and "REDACTED" not in text
    assert "not this vehicle's" in "\n".join(reg.describe())


def test_a_module_whose_vin_changes_gets_a_history_line_without_values(reg):
    reg.add(ecus(T1, ECM, TCM, {**ABS, "vin": OTHER_VIN}))
    reg.add(ecus(T2, ECM, TCM, {**ABS, "vin": VIN}))
    m = reg.vehicles[vehicle_key(VIN)]["modules"]["7EA"]
    assert m["vin"] == "match"
    assert m["history"] == [{"date": T2, "field": "vin", "old": "mismatch", "new": "match"}]
    assert "reported VIN changed (mismatch -> match; values not kept)" in "\n".join(reg.describe())


def test_origin_and_notes(reg):
    reg.add(ecus(T1, ECM, TCM), "q7")
    reg.set_origin("q7", "7e9", "replacement", "invoice 2024, dealer fitted", today="2026-12-02")
    reg.note("q7", "7E9", "sticker on the case reads 2024", today="2026-12-03")
    tcm = reg.vehicles[vehicle_key(VIN)]["modules"]["7E9"]
    assert tcm["origin"] == "replacement"
    assert tcm["notes"] == [
        {"date": "2026-12-02", "text": "origin set to replacement: invoice 2024, dealer fitted"},
        {"date": "2026-12-03", "text": "sticker on the case reads 2024"}]
    reg.add(ecus(T2, ECM, TCM))                      # a later snapshot leaves the owner's entries alone
    assert tcm["origin"] == "replacement" and len(tcm["notes"]) == 2
    with pytest.raises(ValueError, match="origin is one of"):
        reg.set_origin("q7", "7E9", "stolen")
    with pytest.raises(ValueError, match="No module"):
        reg.note("q7", "7FF", "x")
    with pytest.raises(ValueError, match="No vehicle labelled"):
        reg.note("ram", "7E8", "x")


def test_out_of_order_snapshots_give_the_same_register(tmp_path):
    snaps = [ecus(T1, ECM, TCM),
             ecus(T2, {**ECM, "calibration_ids": ["CAL2"]}, TCM),
             ecus(T3, {**ECM, "calibration_ids": ["CAL3"]})]
    in_order = provenance.Register(tmp_path / "a.json")
    for s in snaps:
        in_order.add(s)
    for n, order in enumerate(([2, 0, 1], [2, 1, 0], [1, 2, 0, 1])):
        shuffled = provenance.Register(tmp_path / f"b{n}.json")
        for i in order:
            shuffled.add(snaps[i])
        assert shuffled.vehicles == in_order.vehicles
    mods = in_order.vehicles[vehicle_key(VIN)]["modules"]
    assert (mods["7E8"]["first_seen"], mods["7E8"]["last_seen"]) == (T1, T3)
    assert [h["new"] for h in mods["7E8"]["history"]] == [["CAL2"], ["CAL3"]]
    assert mods["7E8"]["identifiers"]["calibration_ids"] == ["CAL3"]
    assert mods["7E9"]["last_seen"] == T2


def test_dates_are_ordered_as_times_not_text(reg):
    early, late = "2026-03-05T23:30:00-0700", "2026-03-06T05:00:00+0000"      # `late` is the earlier moment
    reg.add(ecus(early, {**ECM, "calibration_ids": ["CAL2"]}, TCM))
    reg.add(ecus(late, ECM, TCM))
    ecm = reg.vehicles[vehicle_key(VIN)]["modules"]["7E8"]
    assert (ecm["first_seen"], ecm["last_seen"]) == (late, early)
    assert ecm["identifiers"]["calibration_ids"] == ["CAL2"]


def test_a_snapshot_without_a_vin_needs_a_label(reg):
    with pytest.raises(ValueError, match="give --label"):
        reg.add(ecus(T1, ABS))
    with pytest.raises(ValueError, match="give --label"):
        reg.add(ecus(T1, ECM, {**TCM, "vin": OTHER_VIN}))          # a tie: no majority
    reg.add(ecus(T1, ABS), "bench")
    assert list(reg.vehicles) == ["no-vin:bench"]
    reg.add(ecus(T2, ECM, TCM, ABS), "bench")                       # the VIN is known now: same vehicle
    assert list(reg.vehicles) == [vehicle_key(VIN)]
    assert reg.vehicles[vehicle_key(VIN)]["modules"]["7EA"]["first_seen"] == T1
    reg.add(ecus(T3, ABS), "bench")                                 # and a VIN-less scan still finds it
    assert reg.vehicles[vehicle_key(VIN)]["modules"]["7EA"]["last_seen"] == T3


def test_a_label_stays_with_its_vehicle(reg):
    reg.add(ecus(T1, ECM, TCM), "q7")
    with pytest.raises(ValueError, match="already on another vehicle"):
        reg.add(ecus(T1, {**ECM, "vin": OTHER_VIN}), "q7")
    assert list(reg.vehicles) == [vehicle_key(VIN)]


def test_other_files_are_refused(tmp_path):
    p = tmp_path / "provenance.json"
    p.write_text(json.dumps({"kind": "approvals", "grants": []}))
    with pytest.raises(ValueError, match="not a provenance register"):
        provenance.Register(p)
    with pytest.raises(ValueError, match="no `taken` date"):
        provenance.Register(tmp_path / "new.json").add({"kind": "ecu-identity", "ecus": [ECM]})


def test_command_line(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path / "data"))
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text(json.dumps(ecus(T1, ECM, TCM)))
    b.write_text(json.dumps(ecus(T2, {**ECM, "calibration_ids": ["CAL2"]}, TCM, {**ABS, "vin": OTHER_VIN})))
    assert main(["provenance", "show"]) == 0
    assert "The register is empty." in capsys.readouterr().out

    assert main(["provenance", "add", str(b), str(a), "--label", "q7"]) == 0
    out = capsys.readouterr().out
    assert "3 new, 0 seen again, 0 already in the register" in out
    assert "0 new, 2 seen again" in out
    assert "7EA: reports a VIN that is not this vehicle's" in out
    assert main(["provenance", "add", str(a)]) == 0
    assert "0 new, 0 seen again, 2 already in the register" in capsys.readouterr().out

    assert main(["provenance", "set-origin", "--label", "q7", "7EA", "donor", "--note", "from a breaker"]) == 0
    assert main(["provenance", "note", "--label", "q7", "7E8", "reflashed at the dealer"]) == 0
    capsys.readouterr()
    assert main(["provenance", "show", "--label", "q7"]) == 0
    out = capsys.readouterr().out
    assert f"Vehicle q7  [{vehicle_key(VIN)}]  3 module(s)" in out
    assert "7E8: origin unknown; VIN match; first seen 2026-01-10, last seen 2026-03-05" in out
    assert "changed 2026-03-05: calibration IDs ['CAL1'] -> ['CAL2']" in out
    assert "7EA: origin donor; VIN mismatch" in out
    assert "origin set to donor: from a breaker" in out and "reflashed at the dealer" in out
    register = (tmp_path / "data" / "provenance.json").read_text()
    assert "REDACTED" not in out and "REDACTED" not in register

    assert main(["provenance", "show", "--label", "ram"]) == 2
    assert main(["provenance", "add", str(tmp_path / "missing.json")]) == 2
    assert main(["provenance", "set-origin", "--label", "q7", "7FF", "donor"]) == 2
    c = tmp_path / "c.json"
    c.write_text(json.dumps({"kind": "ecu-identity", "taken": T3, "ecus": [{"name": "no id", "vin": VIN}]}))
    assert main(["provenance", "add", str(a), str(c)]) == 2
    assert "not a complete snapshot" in capsys.readouterr().err
    assert (tmp_path / "data" / "provenance.json").read_text() == register      # nothing half-saved
