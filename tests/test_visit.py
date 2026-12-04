"""`visit --vehicle NAME` (ADR-0039): the whole read-only baseline of one vehicle from its profile, in one
dated folder, on the simulator's practice car and its made-up profile `sim-practice`."""

import inspect
import json
import re

import pytest

from obd2tool import approvals, cli, monitors, profiles, safety, sim
from obd2tool.errors import LinkError

VIN = sim.PRACTICE_VIN.decode()
FILES = {"summary.json", "ecus.json", "modules.json", "dtc.json", "module-dtc.json", "obd-tests.json",
         "identifiers.json", "blocks.json", "service.json", "sweep-tp20-01.json", "backup-7E0-7E8.json",
         "backup-710-718.json", "backup-tp20-01.json", "backup-tp20-17.json"}


@pytest.fixture
def data(monkeypatch, tmp_path):
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("OBD2TOOL_PORT", raising=False)
    monkeypatch.setattr(cli, "list_ports", lambda: [])
    monkeypatch.setattr(cli, "open_serial", lambda port, baud: pytest.fail("--sim opened a serial port"))
    return tmp_path


def visit(*extra, link=()):
    return cli.main(["--sim", *link, "visit", "--vehicle", "sim-practice", "--delay", "0", *extra])


def folders(data):
    return sorted((data / "sim" / "visits").iterdir()) if (data / "sim" / "visits").exists() else []


def summary(folder):
    return json.loads((folder / "summary.json").read_text())


def statuses(doc):
    return {st["step"] + (f" {st['module']}" if st["module"] else ""): st["status"] for st in doc["steps"]}


@pytest.mark.parametrize("link", [(), ("--can", "sim")], ids=["elm327", "can"])
def test_full_visit_saves_every_step_in_one_folder(data, capsys, link):
    assert visit(link=link) == 0
    out = capsys.readouterr().out
    [folder] = folders(data)
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d{6}-sim-practice", folder.name)
    names = {p.name for p in folder.iterdir()}
    assert FILES <= names and (names == FILES or "freeze-frame" in cli.COMMANDS)   # its own file, once built
    assert sorted(p.name for p in (data / "sim").iterdir()) == ["visits"]     # nothing left in snapshots/, backups/
    doc = summary(folder)
    expected_skip = set() if "freeze-frame" in cli.COMMANDS else {"freeze-frame"}
    assert {k for k, v in statuses(doc).items() if v != "ok"} == expected_skip
    assert doc["modules_answering"] == ["engine (7E0/7E8)", "gateway (710/718)", "tp-engine (tp20 01)",
                                        "tp-body (tp20 17)"]
    assert doc["codes"]["obd"]["stored"] == {"7E8": ["P0133"]}
    assert doc["codes"]["modules"] == {"engine": ["P0133-00", "P0301-00"], "gateway": ["U0100-00"],
                                       "tp-engine": ["60001", "60002"], "tp-body": ["60003"]}
    assert doc["previous"] is None and doc["finished"] and not doc["interrupted"]
    # each command's own format, so `compare`, `backup compare` and the register take them
    kinds = {name: json.loads((folder / name).read_text())["kind"] for name in FILES - {"summary.json"}}
    assert kinds["ecus.json"] == "ecu-identity" and kinds["modules.json"] == "module-scan"
    assert kinds["sweep-tp20-01.json"] == "module-sweep" and kinds["obd-tests.json"] == "obd-tests"
    assert {kinds[n] for n in FILES if n.startswith("backup-")} == {"module-backup"}
    assert json.loads((folder / "service.json").read_text())["counters"][0]["value"] == 16
    blocks = json.loads((folder / "blocks.json").read_text())["modules"]["tp-engine"]["groups"]
    assert blocks[0]["fields"][0]["name"] == "Practice value one (UNVERIFIED)"
    # the VIN is in the ECU snapshot (as `ecus --save` keeps it), never on screen or in the summary
    assert VIN in (folder / "ecus.json").read_text()
    assert VIN not in out and VIN not in (folder / "summary.json").read_text()
    assert "== Visit summary: sim-practice" in out and "Changes: no earlier visit" in out
    assert "P0133" in out and "tp-body (tp20 17)" in out


def test_a_visit_never_sends_a_change_or_asks_for_an_approval(data, monkeypatch, capsys):
    monkeypatch.setattr(approvals.Approvals, "require", lambda *a, **k: pytest.fail("visit asked for an approval"))
    monkeypatch.setattr(approvals.Approvals, "grant", lambda *a, **k: pytest.fail("visit recorded an approval"))
    sent = []
    for name, protocol in (("check_obd_request", "obd"), ("check_uds_request", "uds"), ("check_kwp_request", "kwp"),
                           ("check_at_command", "at")):
        real = getattr(safety, name)

        def guarded(*args, _real=real, _protocol=protocol, **kw):
            bound = inspect.signature(_real).bind(*args, **kw).arguments
            grant = bound.pop("grant", None)
            sent.append((_protocol, tuple(bound.values()), grant))
            return _real(**bound)        # checked without any grant: a change would raise here
        monkeypatch.setattr(safety, name, guarded)
    cars = []
    real_car = sim.practice_car
    monkeypatch.setattr(sim, "practice_car", lambda: cars.append(real_car()) or cars[-1])
    assert visit("--sweep") == 0
    assert len(sent) > 500 and all(grant is None for _, _, grant in sent)
    for protocol, args, _ in list(sent):          # describe() goes through the wrapped checks too
        if protocol == "obd":
            assert args[0] in safety.READ_ONLY_SERVICES
        elif protocol in ("uds", "kwp"):
            assert safety.describe(protocol, args[0]).startswith("read"), args
    [car] = cars
    assert all(m.history == [] for m in car.uds)                 # no output control, no routine
    assert all(st["status"] != "failed" for st in summary(folders(data)[0])["steps"])


def test_a_failing_step_is_recorded_and_the_visit_goes_on(data, monkeypatch, capsys):
    def broken(*a, **k):
        raise LinkError("the adapter stopped answering")
    monkeypatch.setattr(monitors, "read_tests", broken)
    assert visit() == 2
    out, err = capsys.readouterr()
    [folder] = folders(data)
    doc = summary(folder)
    st = statuses(doc)
    assert st["obd-tests"] == "failed" and st["backup tp-body"] == "ok" and st["service"] == "ok"
    reason = next(s["reason"] for s in doc["steps"] if s["step"] == "obd-tests")
    assert reason == "LinkError: the adapter stopped answering"
    assert "obd-tests.json" not in {p.name for p in folder.iterdir()} and (folder / "backup-tp20-17.json").exists()
    assert "FAILED   obd-tests" in out and "1 failed step(s): obd-tests" in err


def test_ctrl_c_stops_the_visit_and_keeps_what_was_saved(data, monkeypatch, capsys):
    def interrupted(*a, **k):
        raise KeyboardInterrupt
    monkeypatch.setattr(monitors, "read_tests", interrupted)
    assert visit() == 0
    [folder] = folders(data)
    doc = summary(folder)
    assert doc["interrupted"] and doc["finished"]
    st = statuses(doc)
    assert st["ecus"] == st["dtc"] == st["module-dtc tp-body"] == "ok" and st["obd-tests"] == "failed"
    assert {k for k, v in st.items() if v == "skipped"} >= {"service", "backup engine", "sweep tp-engine"}
    assert {p.name for p in folder.iterdir()} == {"summary.json", "ecus.json", "modules.json", "dtc.json",
                                                   "module-dtc.json"}
    assert "Interrupted: what was read until then is saved." in capsys.readouterr().out


def test_list_shows_the_plan_without_connecting(data, monkeypatch, capsys):
    monkeypatch.setattr(cli, "Session", lambda args: pytest.fail("--list connected"))
    assert cli.main(["visit", "--vehicle", "sim-practice", "--list", "--skip", "backup"]) == 0
    out = capsys.readouterr().out
    assert "identifiers   engine         7E0/7E8: 0600, 0602" in out
    assert "sweep         tp-engine      tp20 01: groups 1-130" in out
    assert "backup        engine         skipped: --skip" in out
    assert not (data / "visits").exists() and not folders(data)
    assert cli.main(["visit", "--vehicle", "audi-q7-2009", "--list"]) == 0
    out = capsys.readouterr().out
    assert "module-dtc                   skipped: the profile lists no UDS or TP2.0 module" in out
    assert cli.main(["visit", "--vehicle", "audi-q7-2009", "--list", "--sweep"]) == 0
    assert cli.main(["visit", "--vehicle", "sim-practice", "--list", "--only", "dtc,nope"]) == 2
    assert "unknown step(s) nope" in capsys.readouterr().err


def test_only_and_skip(data, capsys):
    assert visit("--only", "dtc,module-dtc") == 0
    [folder] = folders(data)
    st = statuses(summary(folder))
    assert {k for k, v in st.items() if v == "ok"} == {"dtc", "module-dtc engine", "module-dtc gateway",
                                                       "module-dtc tp-engine", "module-dtc tp-body"}
    assert {p.name for p in folder.iterdir()} == {"summary.json", "dtc.json", "module-dtc.json"}
    assert visit("--skip", "sweep,backup,obd-tests", "--sweep") == 0
    second = folders(data)[-1]
    st = statuses(summary(second))
    assert not [p for p in second.iterdir() if p.name.startswith(("sweep-", "backup-", "obd-tests"))]
    assert {v for k, v in st.items() if k.startswith(("sweep", "backup", "obd-tests"))} == {"skipped"}


def test_a_module_that_does_not_answer_is_skipped_in_the_module_steps(data, monkeypatch, capsys):
    real_car = sim.practice_car

    def no_gateway():
        car = real_car()
        car.uds = [m for m in car.uds if m.tx != 0x710]
        return car
    monkeypatch.setattr(sim, "practice_car", no_gateway)
    assert visit() == 0
    doc = summary(folders(data)[0])
    st = statuses(doc)
    assert st["module-dtc gateway"] == st["backup gateway"] == "skipped" and st["modules"] == "ok"
    assert "no answer: gateway" in next(s["reason"] for s in doc["steps"] if s["step"] == "modules")


def test_the_second_visit_reports_what_changed(data, monkeypatch, capsys):
    assert visit() == 0
    capsys.readouterr()
    real_car = sim.practice_car

    def changed():
        car = real_car()
        engine, gateway = car.uds[:2]                                # (the third: the bootloader, ADR-0043)
        engine.dtcs.append((bytes.fromhex("040100"), 0x08))         # a new stored code: P0401
        engine.dids[0xF189] = b"SIM-SW-0009"                          # a reflash
        engine.dids[0x0600] = bytes.fromhex("0A0BFF")                 # a coding change
        engine.dids[0x0602] = b"\x00\x05"                             # oil life down
        gateway.dtcs.clear()
        return car
    monkeypatch.setattr(sim, "practice_car", changed)
    assert visit() == 0
    out = capsys.readouterr().out
    first, second = folders(data)
    doc = summary(second)
    assert doc["previous"] == first.name and summary(first)["previous"] is None
    changes = doc["changes"]
    for line in ("7E0/7E8: software_version 'SIM-SW-0001' -> 'SIM-SW-0009'", "ECU 7E8 stored code P0401: new",
                 "engine code P0401-00: new", "gateway code U0100-00: gone", "service oil_life: 16.0 -> 5.0",
                 "7E0/7E8 0600 practice_option: 0A 0B 0C -> 0A 0B FF"):
        assert line in changes, line
        assert f"  {line}" in out
    assert f"Changes since {first.name}:" in out and VIN not in out
    # a third visit of the same car: nothing changed since the second
    assert visit("--only", "ecus,dtc") == 0
    third = folders(data)[-1]
    assert summary(third)["previous"] == second.name and summary(third)["changes"] == []


def test_the_profile_keys_a_visit_reads_are_checked():
    base = profiles._packaged_text("sim-practice")

    def errors(extra_row):
        text = base + "\n[[module]]\nid = \"x\"\nname = \"x\"\nsource = \"synthetic\"\nverified = false\n" + extra_row
        with pytest.raises(profiles.ProfileError) as e:
            profiles.parse(text, "sim-practice")
        return " ".join(e.value.errors)

    assert "`sweep` on a kwp-tp20 module" in errors('protocol = "kwp-tp20"\naddress = 2\nsweep = "1-300"\n')
    assert "`sweep` on a uds module" in errors('protocol = "uds"\ntx = 0x711\nsweep = "F180-F19F,0600"\n')
    assert "`sweep` is for uds and kwp-tp20" in errors('protocol = "obd"\ntx = 0x7E1\nsweep = "F180-F19F"\n')
    assert "`backup_dids` is identifier ranges" in errors('protocol = "uds"\ntx = 0x711\nbackup_dids = "06FF-0600"\n')
    ok = profiles.parse(base, "sim-practice")
    assert ok.module("tp-engine").sweep == "1-130" and ok.module("engine").backup_dids == "0600-062F"
    assert "visit sweeps 1-130" in ok.show()
