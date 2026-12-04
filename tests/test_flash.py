"""The programming runner (`flash`), the firmware backup store (`fw read`) and the plan format 2 (ADR-0043),
against the simulator's made-up bootloader (sim.Bootloader) over both links. Every image and value here is
made up; the key algorithm `sim` is made up."""

import hashlib
import json

import pytest

from obd2tool import approvals, cli, flash, keys, plan, safety, sim
from obd2tool.canbus import SimBus
from obd2tool.canlink import CanLink
from obd2tool.elm327 import Elm327Link
from obd2tool.errors import WriteBlocked
from obd2tool.link import Target

FAR = 4102444800.0
OLD = sim.bootloader_image()
NEW = sim.bootloader_image(software="SIM-BOOT-SW-0002")
BOOT = Target(0x6E0, 0x6E8)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def plan_doc(image=NEW, *, can=True, verify="upload", identity=None, algorithm="sim", **seq):
    """A plan for the practice car's bootloader. Over the ELM327 (`can=False`) every request must fit one CAN
    frame: 2-byte addresses and sizes, and an erase without an address record (all of the made-up flash)."""
    alfid = "44" if can else "22"
    block = {"name": "app", "file": "app.bin", "sha256": sha(image), "bytes": len(image), "address": "8000",
             "data_format": "00", "address_and_length_format": alfid}
    if not can:
        block["erase"] = ""
    return {"kind": "plan", "format": 2, "name": "sim-boot-sw-0002", "capability": "programming", "class": "W2",
            "target": {"vehicle": "sim-practice", "access": "simulator", "protocol": "uds", "tx": "6E0", "rx": "6E8",
                       "identity": identity or {"F187": "SIM-BOOT-PART-01", "F189": "SIM-BOOT-SW-0001"}},
            "preconditions": {"engine": "off", "stationary": True, "min_voltage": 12.0},
            "sequence": {"security": {"level": 1, "algorithm": algorithm}, "erase_routine": "FF00",
                         "check": {"routine": "FF01", "data": "", "expect": "00"}, "reset": "01",
                         "pre_check": {"routine": "0203", "data": "", "expect": "00"}, "reset_wait_s": 0, **seq},
            "blocks": [block],
            "backup": {"method": "upload", "session": "programming", "security": True,
                       "address_and_length_format": alfid, "data_format": "00",
                       "ranges": [{"address": "8000", "size": "1000"}]},
            "verify": verify, "identity_after": {"F189": "SIM-BOOT-SW-0002"}, "recovery": ["Run the plan again"]}


def write(folder, doc, image=NEW):
    (folder / "app.bin").write_bytes(image)
    path = folder / "plan.json"
    path.write_text(json.dumps(doc, indent=1))
    return str(path)


@pytest.fixture
def data(monkeypatch, tmp_path):
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("OBD2TOOL_PORT", raising=False)
    monkeypatch.setattr(cli, "list_ports", lambda: [])
    return tmp_path


@pytest.fixture
def car(monkeypatch):
    """One practice car for the whole test, so its bootloader keeps its memory between runs."""
    c = sim.practice_car()
    monkeypatch.setattr(sim, "practice_car", lambda: c)
    return c


def boot(car) -> sim.Bootloader:
    return next(m for m in car.uds if isinstance(m, sim.Bootloader))


def answer(monkeypatch, text):
    asked = []
    monkeypatch.setattr(approvals.Approvals.require, "__defaults__",
                        (lambda prompt: asked.append(prompt) or text, approvals.DEFAULT_HOURS, None))
    return asked


def run(*argv, can=True):
    return cli.main(["--sim", *(["--can", "sim"] if can else []), *argv])


def changes(module) -> list[bytes]:
    """Every request the module got that is not a read."""
    return [r for r in module.requests if r[0] not in (0x22, 0x3E) and r[:2] not in (b"\x10\x01", b"\x10\x03")]


def reports(data):
    found = (data / "sim" / "runs").glob("*-programming-report.json")
    return [json.loads(p.read_text()) for p in sorted(found, key=lambda p: p.stat().st_mtime_ns)]


# --- the guard ---

@pytest.mark.parametrize("payload, ok", [
    ("1002", True), ("2701", True), ("2702AABBCCDD", True), ("3101FF00", True),
    ("3101FF004400008000000010", True), ("3101FF01", True), ("3103FF01", True), ("31010203", True),
    ("3101E200", False), ("3102FF00", False), ("34004400008000000010", True), ("35002280001000", True),
    ("3601AABB", True), ("3601", True), ("37", True), ("1101", True), ("1102", False), ("2322800010", True),
    ("2E060001", False), ("3D14800001", False), ("8502", False), ("2803", False), ("14FFFFFF", False)])
def test_programming_grant_covers_its_requests_only(payload, ok):
    p = bytes.fromhex(payload)
    grant = safety.Grant("programming", "v", FAR)
    if ok:
        safety.check_uds_request(p, grant)
        for g in (None, safety.Grant("programming", "v", 1.0), safety.Grant("coding", "v", FAR),
                  safety.Grant("active-test", "v", FAR)):
            if p[:4] != b"\x31\x01\x02\x03":       # an ordinary routine: active-test covers it too
                with pytest.raises(WriteBlocked):
                    safety.check_uds_request(p, g)
    else:
        with pytest.raises(WriteBlocked):
            safety.check_uds_request(p, grant)


@pytest.mark.parametrize("make", [lambda c: Elm327Link(c), lambda c: CanLink(SimBus(c.uds, c))])
def test_programming_requests_without_the_grant_never_reach_the_module(make):
    c = sim.practice_car()
    link = make(c)
    for p in ("1002", "2701", "3101FF00", "34002280001000", "360100", "37", "1101", "35002280001000", "2322800010"):
        with pytest.raises(WriteBlocked):
            link.uds(BOOT, bytes.fromhex(p))
        with pytest.raises(WriteBlocked):
            link.uds(BOOT, bytes.fromhex(p), grant=safety.Grant("coding", "v", FAR))
    assert boot(c).requests == []


# --- the plan format ---

def test_plan_format_2_validates_describes_and_lists_every_fixed_request():
    doc = plan_doc()
    assert plan.validate(doc) == []
    text = "\n".join(plan.describe(doc))
    for part in ("format 2", "6E0/6E8", "F187, F189", "31 01 02 03", "10 02", "27 01, 27 02 <key>", "'sim'",
                 "31 01 FF 00 44 00 00 80 00 00 00 10 00", "34 00 44 00 00 80 00 00 00 10 00", "36 01 ...", "37",
                 "31 01 FF 01", "upload of each block", "11 01", sha(NEW), plan.digest(doc)):
        assert part in text
    sent = [p.hex().upper() for _, p in plan.flash_requests(doc)]
    assert sent == ["22F187", "22F189", "1003", "31010203", "1002", "2701", "3101FF004400008000000010 00".replace(" ", ""),
                    "34004400008000000010 00".replace(" ", ""), "37", "3101FF01",
                    "35004400008000000010 00".replace(" ", ""), "1101"]
    assert "SIM-BOOT-PART-01" not in text           # identity values are not shown, only their fields


@pytest.mark.parametrize("change, message", [
    (lambda d: d["sequence"]["security"].update(algorithm="nope"), "no key algorithm 'nope'"),
    (lambda d: d["sequence"]["security"].update(level=2), "level must be odd"),
    (lambda d: d["sequence"]["pre_check"].update(routine="E200"), "not covered by capability 'programming'"),
    (lambda d: d["sequence"].update(reset="02"), "not covered by capability 'programming'"),
    (lambda d: d["blocks"].append({**d["blocks"][0], "name": "two"}), "overlap"),
    (lambda d: d["blocks"][0].update(file="../app.bin"), "relative to the plan's folder"),
    (lambda d: d["blocks"][0].update(address_and_length_format="21"), "does not fit"),
    (lambda d: d.update(recovery=[]), "recovery"),
    (lambda d: d.update(capability="coding"), "not registered"),
    (lambda d: d["target"].update(identity={}), "identity"),
    (lambda d: d["sequence"].update(extra=1), "unknown field 'extra'"),
    (lambda d: d.update(verify="maybe"), "verify"),
])
def test_invalid_programming_plans_are_rejected(change, message):
    doc = plan_doc()
    change(doc)
    assert any(message in e for e in plan.validate(doc)), plan.validate(doc)


def test_programming_is_the_one_registered_plan_capability_and_takes_format_2_only():
    assert set(plan.CAPABILITIES) == {"programming"} and plan.CAPABILITIES["programming"].plan_format == 2
    assert "programming" in safety.WRITE_CAPABILITIES
    one = {"kind": "plan", "format": 1, "name": "x-one", "capability": "programming", "class": "W2", "target": {},
           "preconditions": {}, "backup": [], "steps": [], "readback": [], "recovery": []}
    assert plan.validate(one) == ["plan: capability 'programming' uses format 2 plans"]


def test_plan_new_writes_a_valid_plan(data, tmp_path, capsys):
    (tmp_path / "app.bin").write_bytes(NEW)
    out = tmp_path / "p.json"
    argv = ["plan", str(out), "--new", "--name", "sim-new", "--tx", "6E0", "--identity", "F187=SIM-BOOT-PART-01",
            "--identity", "F189=SIM-BOOT-SW-0001", "--image", f"{tmp_path / 'app.bin'}@8000", "--algorithm", "sim",
            "--pre-check", "0203", "--verify", "upload", "--identity-after", "F189=SIM-BOOT-SW-0002"]
    assert cli.main(argv) == 0
    doc = json.loads(out.read_text())
    assert plan.validate(doc) == [] and doc["target"]["rx"] == "6E8" and doc["blocks"][0]["sha256"] == sha(NEW)
    assert doc["backup"]["ranges"] == [{"address": "8000", "size": "1000"}]
    assert cli.main(argv) == 2                                   # exists: not overwritten
    assert cli.main(["plan", str(out)]) == 0 and plan.digest(doc) in capsys.readouterr().out
    assert cli.main(["plan", str(tmp_path / "q.json"), "--new", "--name", "x"]) == 2


# --- the command: refusals ---

def test_dry_run_is_offline_and_checks_the_images(data, tmp_path, capsys):
    path = write(tmp_path, plan_doc())
    assert cli.main(["flash", "--plan", path, "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "Images match their SHA-256" in out and "Dry run: no adapter was opened" in out and plan.digest(plan_doc()) in out
    assert not (data / "runs").exists()
    (tmp_path / "app.bin").write_bytes(OLD)
    assert cli.main(["flash", "--plan", path, "--dry-run"]) == 2
    assert "is not the image the plan names" in capsys.readouterr().err


def test_refused_approval_sends_nothing(data, car, tmp_path, monkeypatch, capsys):
    path = write(tmp_path, plan_doc())
    asked = answer(monkeypatch, "n")
    assert run("flash", "--plan", path, "--force", "--confirm", plan.digest(plan_doc())) == 2
    assert len(asked) == 1 and "'programming'" in asked[0] and "Not approved" in capsys.readouterr().err
    assert changes(boot(car)) == [] and bytes(boot(car).memory) == OLD


def test_wrong_plan_hash_or_name_is_refused(data, car, tmp_path, monkeypatch, capsys):
    path = write(tmp_path, plan_doc())
    answer(monkeypatch, "y")
    assert run("flash", "--plan", path, "--force", "--confirm", "0" * 64) == 2
    assert "Not confirmed" in capsys.readouterr().err
    monkeypatch.setattr(flash, "ask", lambda prompt: "sim-boot-sw-0001")
    assert run("flash", "--plan", path, "--force") == 2
    assert "Not confirmed" in capsys.readouterr().err
    assert changes(boot(car)) == [] and not reports(data)
    monkeypatch.setattr(flash, "ask", lambda prompt: "sim-boot-sw-0002")   # the name typed exactly
    assert run("flash", "--plan", path, "--force") == 0
    assert bytes(boot(car).memory) == NEW


def test_identity_mismatch_is_refused_unless_forced(data, car, tmp_path, monkeypatch, capsys):
    doc = plan_doc(identity={"F187": "SIM-BOOT-PART-01", "F189": "SIM-OTHER-SW"})
    path = write(tmp_path, doc)
    answer(monkeypatch, "y")
    assert run("fw", "read", "--plan", path) == 0
    del boot(car).requests[:]
    assert run("flash", "--plan", path, "--confirm", plan.digest(doc)) == 2
    out = capsys.readouterr()
    assert "F189 DIFFERS" in out.out and "F189 differ from the plan's" in out.err and "SIM-OTHER-SW" not in out.err
    assert changes(boot(car)) == []
    assert run("flash", "--plan", path, "--confirm", plan.digest(doc), "--force") == 0
    assert bytes(boot(car).memory) == NEW and boot(car).dids[0xF189] == b"SIM-BOOT-SW-0002"


def test_no_stored_backup_is_refused_unless_forced(data, car, tmp_path, monkeypatch, capsys):
    path = write(tmp_path, plan_doc())
    answer(monkeypatch, "y")
    assert run("flash", "--plan", path, "--confirm", plan.digest(plan_doc())) == 2
    assert "no stored backup of this module" in capsys.readouterr().err and changes(boot(car)) == []
    assert run("flash", "--plan", path, "--confirm", plan.digest(plan_doc()), "--force") == 0
    assert "Backup: none (--force)" in capsys.readouterr().out


def test_moving_vehicle_low_voltage_and_long_requests_on_the_elm327_are_refused(data, car, tmp_path, monkeypatch,
                                                                                capsys):
    answer(monkeypatch, "y")
    path = write(tmp_path, plan_doc(can=True))
    assert run("flash", "--plan", path, "--force", "--confirm", "x", can=False) == 2
    assert "Use the raw CAN link (--can)" in capsys.readouterr().err
    doc = plan_doc(can=False)
    doc["preconditions"]["min_voltage"] = 13.0          # the simulated adapter reads 12.4 V
    path = write(tmp_path, doc)
    assert run("flash", "--plan", path, "--force", "--confirm", plan.digest(doc), can=False) == 2
    assert "12.4 V is below the plan's 13.0 V" in capsys.readouterr().err
    car.uds[0].speed = 30
    path = write(tmp_path, plan_doc(can=False))
    assert run("flash", "--plan", path, "--force", "--confirm", plan.digest(plan_doc(can=False)), can=False) == 2
    assert "moving" in capsys.readouterr().err
    assert changes(boot(car)) == []


# --- the command: runs ---

@pytest.mark.parametrize("can", [True, False], ids=["raw-can", "elm327"])
def test_backup_then_full_flash_verified_by_reading_back(data, car, tmp_path, monkeypatch, capsys, can):
    doc = plan_doc(can=can)
    path = write(tmp_path, doc)
    asked = answer(monkeypatch, "y")
    assert run("fw", "read", "--plan", path, can=can) == 0
    first = len(boot(car).requests)
    assert run("flash", "--plan", path, "--confirm", plan.digest(doc), can=can) == 0
    out = capsys.readouterr().out
    assert len(asked) == 1                                       # one approval of `programming` for both
    assert bytes(boot(car).memory) == NEW and boot(car).dids[0xF189] == b"SIM-BOOT-SW-0002"
    assert "read back 'app': matches the image" in out and "app: 4096 of 4096 bytes (100%)" in out
    assert "Identity after: F187 SIM-BOOT-PART-01, F189 SIM-BOOT-SW-0002" in out and "Flashed" in out
    [report] = reports(data)
    assert report["completed"] and report["stopped"] is None and report["plan_sha256"] == plan.digest(doc)
    assert report["done"][:4] == ["extended session", "pre-check routine", "programming session", "security access"]
    order = [r[:4] for r in boot(car).requests[first:]]
    seen = [order.index(p) for p in (b"\x10\x03", b"\x31\x01\x02\x03", b"\x10\x02", b"\x27\x01", b"\x31\x01\xff\x00",
                                     next(r for r in order if r[0] == 0x34), b"\x37", b"\x31\x01\xff\x01", b"\x11\x01")]
    assert seen == sorted(seen)
    log = [json.loads(x) for f in sorted((data / "sim" / "runs").glob("*-programming.jsonl"))
           for x in f.read_text().splitlines()]
    head = next(r for r in log if "confirmation" in r)
    assert head["plan_sha256"] == plan.digest(doc) and head["confirmation"]["plan_sha256"] == plan.digest(doc)
    sent = [r["sent"] for r in log if "sent" in r]
    assert any(s.startswith("27 02 <key, 4 bytes>") for s in sent)           # the key itself is not logged
    assert any(s.startswith("36 01 <") for s in sent) and any(r.get("completed") for r in log)
    # Reading it back independently gives the new image.
    folder = data / "sim" / "firmware" / "backups"
    before = set(folder.glob("*.json"))
    assert run("fw", "read", "--tx", "6E0", "--address", "8000", "--size", "1000", "--algorithm", "sim",
               "--alfid", "22", can=can) == 0
    [sidecar] = set(folder.glob("*.json")) - before
    side = json.loads(sidecar.read_text())
    assert (folder / side["ranges"][0]["file"]).read_bytes() == NEW and side["identity"]["F189"] == "SIM-BOOT-SW-0002"


def test_interrupted_transfer_reports_where_it_stopped_and_a_rerun_completes(data, car, tmp_path, monkeypatch, capsys):
    doc = plan_doc()
    path = write(tmp_path, doc)
    answer(monkeypatch, "y")
    assert run("fw", "read", "--plan", path) == 0
    boot(car).faults.silent_after_blocks = 5
    assert run("flash", "--plan", path, "--confirm", plan.digest(doc)) == 2
    out, err = capsys.readouterr()
    assert "Stopped at: download 'app' (unknown)" in out and "1280 of 4096 bytes acknowledged" in out
    assert "next address 0x8500, block counter 06" in out and "erased and partly written" in out
    assert "Flash stopped" in err and "whether the module carried it out is unknown" in err
    [report] = reports(data)
    assert report["stopped"]["transfer"] == {"block": "app", "counter": 6, "address": "8500", "acknowledged": 1280,
                                             "bytes": 4096}
    assert report["blocks"]["app"]["written"] == 1280 and not report["completed"]
    assert bytes(boot(car).memory[:1280]) == NEW[:1280] and bytes(boot(car).memory[1280:]) != NEW[1280:]
    assert boot(car).dids[0xF189] == b"SIM-BOOT-SW-0001"          # the identity has not changed yet
    assert run("flash", "--plan", path, "--confirm", plan.digest(doc)) == 0
    assert bytes(boot(car).memory) == NEW and reports(data)[-1]["completed"]


def test_wrong_key_is_invalid_then_attempts_exceeded(data, car, tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(keys.ALGORITHMS, "wrong", keys.KeyAlgorithm("wrong", "test only", lambda s, lv: bytes(4)))
    doc = plan_doc(algorithm="wrong")
    path = write(tmp_path, doc)
    answer(monkeypatch, "y")
    assert run("flash", "--plan", path, "--confirm", plan.digest(doc), "--force") == 2
    assert "security access: key: refused, 0x35 invalidKey" in capsys.readouterr().err
    assert run("flash", "--plan", path, "--confirm", plan.digest(doc), "--force") == 2
    assert "0x36 exceedNumberOfAttempts" in capsys.readouterr().err
    assert run("flash", "--plan", path, "--confirm", plan.digest(doc), "--force") == 2
    assert "0x37 requiredTimeDelayNotExpired" in capsys.readouterr().err
    assert bytes(boot(car).memory) == OLD and not any(r[0] in (0x31, 0x34, 0x36) and r[:4] != b"\x31\x01\x02\x03"
                                                      for r in boot(car).requests)


def test_check_routine_failure_stops_before_the_reset(data, car, tmp_path, monkeypatch, capsys):
    doc = plan_doc()
    path = write(tmp_path, doc)
    answer(monkeypatch, "y")
    boot(car).faults.fail_check = True
    assert run("flash", "--plan", path, "--confirm", plan.digest(doc), "--force") == 2
    out, err = capsys.readouterr()
    assert "check routine: answered 01, the plan expects 00" in err and "Stopped at: check routine (mismatch)" in out
    assert reports(data)[0]["done"][-1] == "download 'app'"
    assert b"\x11\x01" not in boot(car).requests and boot(car).dids[0xF189] == b"SIM-BOOT-SW-0001"


def test_wrong_block_counter_is_refused(data, car, tmp_path, monkeypatch, capsys):
    doc = plan_doc()
    path = write(tmp_path, doc)
    answer(monkeypatch, "y")
    boot(car).faults.bad_counter_at = 3
    assert run("flash", "--plan", path, "--confirm", plan.digest(doc), "--force") == 2
    assert "transfer 'app': refused, 0x73 wrongBlockSequenceCounter" in capsys.readouterr().err
    # The module itself checks the counter: a skipped one is refused, the last one again is answered again.
    m = sim.Bootloader(0x6E0, 0x6E8)
    m.handle(b"\x10\x03"), m.handle(b"\x10\x02")
    seed = m.handle(b"\x27\x01")[2:]
    assert m.handle(b"\x27\x02" + keys.key("sim", seed, 1)) == b"\x67\x02"
    assert m.handle(b"\x31\x01\xff\x00")[-1] == b"\x71\x01\xff\x00\x00"
    assert m.handle(bytes.fromhex("34002280001000")) == bytes.fromhex("74200102")
    assert m.handle(b"\x36\x02\xaa") == b"\x7f\x36\x73"
    assert m.handle(b"\x36\x01\xaa") == b"\x76\x01" and m.handle(b"\x36\x01\xaa") == b"\x76\x01"
    assert m.handle(b"\x36\x02\xbb") == b"\x76\x02" and m.memory[:2] == b"\xaa\xbb"
    assert m.handle(b"\x37") == b"\x7f\x37\x24"                     # not all of it came


def test_backup_reads_twice_and_stores_only_matching_reads(data, car, monkeypatch, capsys):
    answer(monkeypatch, "y")
    assert run("fw", "read", "--tx", "6E0", "--address", "8000", "--size", "1000", "--algorithm", "sim",
               "--session", "extended", "--method", "read-memory", "--chunk", "512") == 0
    folder = data / "sim" / "firmware" / "backups"
    [sidecar] = folder.glob("*.json")
    side = json.loads(sidecar.read_text())
    assert side["kind"] == "firmware-backup" and side["reads"] == 2 and side["target"] == {"tx": "6E0", "rx": "6E8"}
    assert side["identity"] == {"F187": "SIM-BOOT-PART-01", "F189": "SIM-BOOT-SW-0001"}
    assert side["ranges"] == [{"address": "8000", "size": "1000", "file": side["ranges"][0]["file"], "sha256": sha(OLD)}]
    assert (folder / side["ranges"][0]["file"]).read_bytes() == OLD and side["session"] == "extended"
    assert sum(r[0] == 0x23 for r in boot(car).requests) == 2 * 8 and b"\x10\x02" not in boot(car).requests
    assert boot(car).requests[-1] == b"\x10\x01"                    # back to the default session
    # Two reads that differ: nothing is stored.
    real, calls = flash.Runner.read, []

    def flaky(self, *a, **kw):
        got = real(self, *a, **kw)
        calls.append(1)
        return got if len(calls) == 1 else b"\x00" + got[1:]
    monkeypatch.setattr(flash.Runner, "read", flaky)
    assert run("fw", "read", "--tx", "6E0", "--address", "8000", "--size", "1000", "--algorithm", "sim") == 2
    assert "differ; nothing was stored" in capsys.readouterr().err and len(list(folder.glob("*.json"))) == 1
    # Without security access the module refuses the upload; nothing is stored.
    monkeypatch.setattr(flash.Runner, "read", real)
    assert run("fw", "read", "--tx", "6E0", "--address", "8000", "--size", "1000") == 2
    assert "0x33 securityAccessDenied" in capsys.readouterr().err


def test_response_pending_and_tester_present_during_long_waits():
    c = sim.practice_car()
    b = boot(c)
    b.faults.pending = 3
    link = CanLink(SimBus(c.uds, c))
    doc = plan_doc(verify="none", reset_wait_s=5, tester_present_s=2)
    now = [0.0]
    sleep = lambda s: now.__setitem__(0, now[0] + s)

    class Log:
        records = []

        def write(self, r):
            self.records.append(r)
    grant = safety.Grant("programming", "v", FAR)
    report = flash.run_plan(link, doc, {"app": NEW}, grant, Log(), {}, out=lambda *a: None, sleep=sleep,
                            clock=lambda: now[0])
    assert report["completed"] and bytes(b.memory) == NEW
    assert b.requests.count(b"\x3e\x80") == 2                    # at 2 s and 4 s of the 5 s wait after the reset
    assert {"tester_present": "3E 80"} in Log.records
    erase = next(r for r in Log.records if r.get("step") == "erase 'app'")
    assert erase["answer"] == "71 01 FF 00 00"                   # the answer after three "response pending"
