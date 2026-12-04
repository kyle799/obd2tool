"""Module configuration backup and restore (ADR-0034) on the practice car: `backup` (UDS, KWP2000 over
TP2.0, UDS inside TP2.0), `backup compare`, and `restore` (dry run, approval refused and given, identity
mismatch, skipped identifiers, refused writes), also over the raw CAN link. Every value here is made up."""

import json

import pytest

from obd2tool import approvals, backup, cli, safety, sim

VIN = sim.PRACTICE_VIN.decode()
CAR = "audi-q7-2009"          # any packaged profile: the rows are added locally, in the sim data folder
SRC = ["--source", "synthetic: the simulator's practice car"]


@pytest.fixture
def data(monkeypatch, tmp_path):
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("OBD2TOOL_PORT", raising=False)
    monkeypatch.setattr(cli, "list_ports", lambda: [])
    return tmp_path


@pytest.fixture
def car(monkeypatch):
    """One practice car for the whole test, so a test can change it between runs."""
    c = sim.practice_car()
    monkeypatch.setattr(sim, "practice_car", lambda: c)
    return c


def answer(monkeypatch, text):
    asked = []
    monkeypatch.setattr(approvals.Approvals.require, "__defaults__",
                        (lambda prompt: asked.append(prompt) or text, approvals.DEFAULT_HOURS, None))
    return asked


def take(data, capsys, *argv, can=False, code=0):
    """Run one backup; return (the new file's content, its path, stdout, stderr)."""
    folder = data / "sim" / "backups"
    before = set(folder.glob("*.json")) if folder.exists() else set()
    assert cli.main(["--sim", *(["--can", "sim"] if can else []), "backup", "--delay", "0", *argv]) == code
    out = capsys.readouterr()
    new = sorted(set(folder.glob("*.json")) - before)
    assert len(new) == 1
    return json.loads(new[0].read_text()), new[0], out.out, out.err


def restore(capsys, path, *argv, can=False):
    code = cli.main(["--sim", *(["--can", "sim"] if can else []), "restore", str(path), "--delay", "0", *argv])
    out = capsys.readouterr()
    return code, out.out, out.err


def run_log(data):
    [log] = (data / "sim" / "runs").glob("*-coding.jsonl")
    return [json.loads(line) for line in log.read_text().splitlines()]


def ids(doc):
    return {e["did"]: e for e in doc["identifiers"]}


# -- backup -------------------------------------------------------------------------------------------

def test_uds_backup_reads_identification_ranges_and_the_profile(data, car, capsys):
    assert cli.main(["--sim", "profile", "add-module", CAR, "sim-engine", "Engine", "--tx", "7E0", *SRC]) == 0
    assert cli.main(["--sim", "profile", "name-did", CAR, "--tx", "7E0", "0620", "sim_setting", *SRC]) == 0
    capsys.readouterr()
    doc, path, out, err = take(data, capsys, "--tx", "7E0", "--dids", "0600-0601", "--vehicle", CAR)
    assert path.parent == data / "sim" / "backups" and "-backup-7E0-7E8.json" in path.name
    assert doc["kind"] == "module-backup" and doc["protocol"] == "uds" and (doc["tx"], doc["rx"]) == ("7E0", "7E8")
    assert doc["tried"] == "0600-0601,0620,F180-F19F" and doc["vehicle_profile"] == CAR
    found = ids(doc)
    assert set(found) == {"0600", "0601", "0620", "F186", "F187", "F189", "F18A", "F18C", "F190", "F191", "F197"}
    assert found["0600"]["hex"] == "0A 0B 0C" and found["0600"]["from"] == ["range"]
    assert found["0620"]["name"] == "sim_setting" and found["0620"]["from"] == ["profile"]
    assert found["F187"]["text"] == "SIM-ENGINE-0001" and found["F187"]["from"] == ["identification"]
    assert doc["refused"] == [{"did": "F198", "name": "repair_shop_code", "nrc": 0x33,
                               "refused": "0x33 securityAccessDenied", "from": ["identification"]}]
    assert "F180-F185" in doc["not_present"] and doc["no_answer"] == "" and doc["stopped"] is None
    assert backup.identity(doc) == {"spare_part_number": "SIM-ENGINE-0001", "software_version": "SIM-SW-0001",
                                    "hardware_number": "SIM-HW-0001"}
    # the VIN: in the file, never on screen
    assert found["F190"]["vin"] and found["F190"]["text"] == VIN and VIN in path.read_text()
    assert VIN not in out + err and "F190  vin                      (present, not shown)" in out
    assert "may contain the VIN" in err and "refused: 0x33 securityAccessDenied" in out


def test_kwp_backup_keeps_the_identification_raw(data, car, capsys):
    doc, path, out, _ = take(data, capsys, "--tp20", "01")
    assert doc["protocol"] == "kwp2000-tp20" and doc["target"] == "tp20 01" and "-backup-tp20-01.json" in path.name
    assert doc["kwp"]["1A 9B"]["hex"].startswith("53 49 4D 2D 54 50")            # "SIM-TP": the answer as it came
    assert doc["kwp"]["1A 9A"]["nrc"] == 0x11 and doc["kwp"]["31 B8 00 00"]["hex"] == "01 06 01 07 01 18"
    assert doc["identification"]["part_number"] == "SIM-TP-ENGINE-01"
    assert backup.identity(doc) == {"part_number": "SIM-TP-ENGINE-01", "component": "SIM PRACTICE ENGINE"}
    doc, _, _, _ = take(data, capsys, "--tp20", "17")                           # refuses until 10 89
    assert doc["identification"]["part_number"] == "SIM-TP-BODY-17" and car.tp20[0x17].session


def test_a_tp20_module_without_kwp_is_read_as_uds_inside_the_channel(data, car, capsys):
    car.tp20[0x22] = sim.Tp20Module(0x22, 0x742, uds_dids={0xF187: b"SIM-UDS-TP-22", 0x0700: b"\x05"})
    doc, path, out, _ = take(data, capsys, "--tp20", "22", "--dids", "0700-0701")
    assert doc["protocol"] == "uds-in-tp20" and set(ids(doc)) == {"F187", "0700"}
    assert "UDS inside TP2.0" in out
    code, _, err = restore(capsys, path)
    assert code == 2 and "inside TP2.0 is not built" in err and "send --tp20 22 --uds" in err


def test_backups_are_reads_only(data, car, capsys):
    seen = []
    for m in car.uds:
        real = m.handle
        m.handle = lambda req, real=real: seen.append(bytes(req)) or real(req)
    take(data, capsys, "--tx", "7E0", "--dids", "0600-06FF", "--extended")
    take(data, capsys, "--tp20", "01")
    assert seen
    for req in seen:
        safety.check_uds_request(req)                 # no grant: a read, or it raises
    assert {r[:1] for r in seen} <= {b"\x22", b"\x10", b"\x3e"}


def test_bad_arguments(data, car, capsys):
    assert cli.main(["--sim", "backup", "--delay", "0"]) == 2
    assert "one of --tx" in capsys.readouterr().err
    assert cli.main(["--sim", "backup", "--tx", "7E0", "--dids", "06ZZ"]) == 2
    assert cli.main(["--sim", "restore", str(data / "missing.json")]) == 2
    assert "not readable as a backup" in capsys.readouterr().err


# -- compare ------------------------------------------------------------------------------------------

def test_compare_two_backups(data, car, capsys):
    old, a, _, _ = take(data, capsys, "--tx", "7E0", "--dids", "0600-0612")
    car.uds[0].dids[0x0600] = bytes.fromhex("010203")
    del car.uds[0].dids[0x0602]
    car.uds[0].dids[0x0610] = b"\x07"
    car.uds[0].dids[0xF190] = b"SIMVIN00000000002"
    _, b, _, _ = take(data, capsys, "--tx", "7E0", "--dids", "0600-0612")
    assert cli.main(["backup", "compare", str(a), str(b)]) == 0
    out = capsys.readouterr().out
    assert "7E0/7E8 0600 -: 0A 0B 0C -> 01 02 03" in out
    assert "7E0/7E8 0602 -: gone (it answers no more)" in out and "7E0/7E8 0610 -: new (answers)" in out
    assert "F190 vin: changed (values not shown)" in out and VIN not in out and "SIMVIN00000000002" not in out
    assert cli.main(["compare", str(a), str(b)]) == 0                       # `compare` takes backups too
    assert capsys.readouterr().out == out
    assert cli.main(["backup", "compare", str(a), str(a)]) == 0
    assert capsys.readouterr().out == "No differences.\n"
    _, c, _, _ = take(data, capsys, "--tp20", "01")
    assert cli.main(["backup", "compare", str(a), str(c)]) == 2
    assert "not the same module" in capsys.readouterr().err


# -- restore ------------------------------------------------------------------------------------------

@pytest.fixture
def changed(data, car, capsys):
    """A backup of the engine, then two identifiers changed in the module: (the backup's path, the car)."""
    _, path, _, _ = take(data, capsys, "--tx", "7E0", "--dids", "0600-062F")
    car.uds[0].dids[0x0600] = bytes.fromhex("010203")
    car.uds[0].dids[0x0602] = bytes.fromhex("0000")
    return path, car


def test_dry_run_shows_the_plan_and_sends_nothing(data, changed, monkeypatch, capsys):
    path, car = changed
    asked = answer(monkeypatch, "y")
    code, out, _ = restore(capsys, path, "--dry-run")
    assert code == 0 and asked == []
    assert "write  0600  -                        now 01 02 03  ->  backup 0A 0B 0C" in out
    assert "write  0602" in out and "Dry run: 2 identifier(s) would be written" in out
    assert car.uds[0].dids[0x0600] == bytes.fromhex("010203") and not (data / "sim" / "runs").exists()


def test_refused_approval_writes_nothing(data, changed, monkeypatch, capsys):
    path, car = changed
    asked = answer(monkeypatch, "n")
    code, out, err = restore(capsys, path)
    assert code == 2 and len(asked) == 1 and "'coding'" in asked[0] and "Not approved" in err
    assert car.uds[0].dids[0x0600] == bytes.fromhex("010203")


def test_restore_writes_the_differences_reads_back_logs_and_prints_the_undo(data, changed, monkeypatch, capsys):
    path, car = changed
    asked = answer(monkeypatch, "y")
    code, out, err = restore(capsys, path)
    assert code == 0, err
    assert len(asked) == 1
    assert car.uds[0].dids[0x0600] == bytes.fromhex("0A0B0C") and car.uds[0].dids[0x0602] == b"\x00\x10"
    assert "0600: written; read back 0A 0B 0C  OK" in out and "0602: written; read back 00 10  OK" in out
    assert "write-did --tx 7E0 --rx 7E8 0600 010203" in out and "write-did --tx 7E0 --rx 7E8 0602 0000" in out
    records = run_log(data)
    assert records[0]["capability"] == "coding" and records[0]["backup"] == path.name
    assert {"did": "0600", "before": "01 02 03", "new": "0A 0B 0C", "after": "0A 0B 0C", "verified": True} \
        .items() <= records[1].items()
    code, out, _ = restore(capsys, path)                                    # again: nothing left to do
    assert code == 0 and "Nothing to write." in out


def test_a_different_module_is_refused_unless_forced(data, changed, monkeypatch, capsys):
    path, car = changed
    car.uds[0].dids[0xF189] = b"SIM-SW-0009"
    asked = answer(monkeypatch, "y")
    code, out, err = restore(capsys, path)
    assert code == 2 and asked == [] and "identity differs" in err and "--force" in err
    assert "F189 software_version: backup 'SIM-SW-0001', now 'SIM-SW-0009'" in out
    assert car.uds[0].dids[0x0600] == bytes.fromhex("010203")
    code, out, _ = restore(capsys, path, "--dry-run")
    assert code == 0 and "would be refused" in out
    code, out, err = restore(capsys, path, "--force")
    assert code == 0, err
    assert car.uds[0].dids[0x0600] == bytes.fromhex("0A0B0C")
    assert run_log(data)[0]["force"] is True


def test_identification_and_vin_are_skipped_with_the_send_hint(data, changed, monkeypatch, capsys):
    path, car = changed
    car.uds[0].dids[0xF18C] = b"SIM-SERIAL-0002"                  # a replacement of the same part
    car.uds[0].dids[0xF190] = b"SIMVIN00000000002"
    answer(monkeypatch, "y")
    code, out, err = restore(capsys, path)
    assert code == 0, err
    assert "SKIP   F18C  serial_number" in out and "identification (F180-F19F) is not coding" in out
    assert "SKIP   F190  vin" in out and "the VIN;" in out
    assert VIN not in out + err and "SIMVIN00000000002" not in out + err
    assert "send --tx 7E0 --rx 7E8 2EF18C53494D2D53455249414C2D30303031" in out and "raw" in out
    assert "2EF190<the value in the backup file>" in out
    assert car.uds[0].dids[0xF18C] == b"SIM-SERIAL-0002" and car.uds[0].dids[0x0600] == bytes.fromhex("0A0B0C")


def test_a_value_of_another_length_is_skipped(data, changed, monkeypatch, capsys):
    path, car = changed
    car.uds[0].dids[0x0602] = bytes.fromhex("000000")
    answer(monkeypatch, "y")
    code, out, _ = restore(capsys, path)
    assert code == 0 and "SKIP   0602" in out and "holds 3 bytes now, the backup 2" in out
    assert car.uds[0].dids[0x0602] == bytes.fromhex("000000")


def test_a_refused_write_is_reported_and_the_rest_goes_on(data, changed, monkeypatch, capsys):
    path, car = changed
    car.uds[0].dids[0x0620] = b"\x00\x02"                         # the module refuses: conditionsNotCorrect
    answer(monkeypatch, "y")
    code, out, err = restore(capsys, path)
    assert code == 2 and "0620: not written: 0x22 conditionsNotCorrect" in out
    assert "1 of 3 identifier(s) were not restored: 0620" in err
    assert car.uds[0].dids[0x0600] == bytes.fromhex("0A0B0C") and car.uds[0].dids[0x0620] == b"\x00\x02"
    assert any(r.get("did") == "0620" and "error" in r for r in run_log(data))


def test_security_access_stops_the_restore(data, changed, monkeypatch, capsys):
    path, car = changed
    car.uds[0].dids[0x0601] = b"\x02"                             # wants security access to be written
    answer(monkeypatch, "y")
    code, out, err = restore(capsys, path)
    assert code == 2 and "0601: not written" in out and "security access" in out
    assert "Stopped: 1 more not sent (0602)" in out
    assert car.uds[0].dids[0x0600] == bytes.fromhex("0A0B0C") and car.uds[0].dids[0x0602] == b"\x00\x00"
    assert "2 of 3 identifier(s) were not restored: 0601, 0602" in err


def test_nothing_is_written_while_the_vehicle_moves(data, changed, monkeypatch, capsys):
    path, car = changed
    car.uds[0].speed = 30
    asked = answer(monkeypatch, "y")
    code, _, err = restore(capsys, path)
    assert code == 2 and asked == [] and "moving" in err
    assert car.uds[0].dids[0x0600] == bytes.fromhex("010203")


def test_kwp_restore_is_not_built(data, car, monkeypatch, capsys):
    _, path, _, _ = take(data, capsys, "--tp20", "01")
    asked = answer(monkeypatch, "y")
    code, _, err = restore(capsys, path)
    assert code == 2 and asked == [] and "KWP2000 module is not built" in err and "send --tp20 01" in err


def test_backup_and_restore_over_the_raw_can_link(data, car, monkeypatch, capsys):
    doc, path, _, _ = take(data, capsys, "--tx", "7E0", "--dids", "0600-0602", can=True)
    assert doc["adapter"]["adapter"].startswith("raw CAN") and "0600" in ids(doc)
    car.uds[0].dids[0x0600] = bytes.fromhex("010203")
    answer(monkeypatch, "y")
    code, out, err = restore(capsys, path, can=True)
    assert code == 0, err
    assert "0600: written; read back 0A 0B 0C  OK" in out and car.uds[0].dids[0x0600] == bytes.fromhex("0A0B0C")
