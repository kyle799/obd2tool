"""Diagnostic sessions as reads (ADR-0010), session approvals (ADR-0011) and clearing codes (ADR-0012),
against the simulator. Every value is made up."""

import json
import time

import pytest

from obd2tool import approvals, cli, kwp, safety, sim, uds, writes
from obd2tool.elm327 import Elm327Link
from obd2tool.errors import WriteBlocked
from obd2tool.link import Target
from obd2tool.tp20 import Tp20

T = Target(0x7E0, 0x7E8)
FAR = time.time() + 3600


def engine(**kw):
    return sim.UdsModule(0x7E0, 0x7E8, obd=True, vin=b"REDACTED000000000",
                         dtcs=[(bytes.fromhex("013300"), 0x0C), (bytes.fromhex("030100"), 0x04)], **kw)


def tp_engine(**kw):
    return sim.Tp20Module(0x01, 0x740, ident=b"S" * 30, dtcs=[(532, 0x23)], **kw)


def make(uds_modules=None, tp=None):
    s = sim.SimElm327(uds_modules if uds_modules is not None else [engine()], tp or [tp_engine()])
    return s, Elm327Link(s)


def grant(capability="clear-codes", expires=FAR):
    return safety.Grant(capability, "test", expires)


# --- sessions (ADR-0010) ---

@pytest.mark.parametrize("payload", ["1001", "1003"])
def test_uds_default_and_extended_session_are_reads(payload):
    safety.check_uds_request(bytes.fromhex(payload))


def test_kwp_session_89_is_a_read_and_others_are_not():
    safety.check_kwp_request(b"\x10\x89")
    for other in (b"\x10\x85", b"\x10\x86", b"\x10"):
        with pytest.raises(WriteBlocked):
            safety.check_kwp_request(other)


def test_extended_session_unlocks_a_module_that_needs_it():
    _, link = make([engine(needs_extended=True, dids={0xF187: b"SIM1"})])
    with pytest.raises(uds.NegativeResponse, match="serviceNotSupportedInActiveSession"):
        uds.read_did(link, T, 0xF187)
    uds.extended_session(link, T)
    assert uds.read_did(link, T, 0xF187) == b"SIM1"


def test_kwp_read_retries_after_starting_a_session():
    s, link = make(tp=[tp_engine(needs_session=True)])
    with Tp20(link, 0x01) as ch:
        assert kwp.with_session(ch, kwp.read_dtcs)[0].code == 532


# --- the guard with grants (ADR-0011) ---

@pytest.mark.parametrize("protocol, payload", [("obd", "04"), ("uds", "14FFFFFF"), ("kwp", "14FF00")])
def test_clear_requests_need_a_grant(protocol, payload):
    check = {"obd": lambda p, g: safety.check_obd_request(p[0], p[1:], g), "uds": safety.check_uds_request,
             "kwp": safety.check_kwp_request}[protocol]
    data = bytes.fromhex(payload)
    with pytest.raises(WriteBlocked):
        check(data, None)
    check(data, grant())
    with pytest.raises(WriteBlocked):
        check(data, grant(expires=time.time() - 1))
    with pytest.raises(WriteBlocked):
        check(data, grant("no-such-capability"))


@pytest.mark.parametrize("protocol, payload", [
    ("obd", "0400"), ("obd", "08"), ("uds", "14FFFF33"), ("uds", "2EF19000"), ("uds", "1002"), ("uds", "2701"),
    ("uds", "3101FF00"), ("uds", "3400"), ("kwp", "14FF01"), ("kwp", "3B0100"), ("kwp", "2701")])
def test_a_grant_covers_only_its_capabilitys_exact_requests(protocol, payload):
    check = {"obd": lambda p, g: safety.check_obd_request(p[0], p[1:], g), "uds": safety.check_uds_request,
             "kwp": safety.check_kwp_request}[protocol]
    with pytest.raises(WriteBlocked):
        check(bytes.fromhex(payload), grant())


def test_registered_capabilities():
    assert set(safety.WRITE_CAPABILITIES) == {"active-test", "clear-codes", "coding", "cruise-buttons", "programming", "raw"}


@pytest.mark.parametrize("payload, ok", [("2E060001", True), ("2E0600010203", True), ("2E0600", False),
                                         ("2EF19000", False), ("2EF18711", False), ("2EF1A001", True),
                                         ("14FFFFFF", False), ("3101FF00", False), ("2701", False)])
def test_coding_grant_covers_write_did_but_not_identification(payload, ok):
    data = bytes.fromhex(payload)
    if ok:
        safety.check_uds_request(data, grant("coding"))
    else:
        with pytest.raises(WriteBlocked):
            safety.check_uds_request(data, grant("coding"))
    with pytest.raises(WriteBlocked):
        safety.check_uds_request(data, grant("clear-codes") if payload != "14FFFFFF" else None)


def test_clear_without_a_grant_never_reaches_the_adapter():
    s, link = make()
    link.query(0x01, b"\x00")
    before = list(s.sent)
    with pytest.raises(WriteBlocked):
        link.query(0x04)
    with pytest.raises(WriteBlocked):
        link.uds(T, b"\x14\xff\xff\xff")
    assert s.sent == before


# --- approvals ---

def test_approval_is_asked_once_then_reused_until_it_expires(tmp_path):
    store = approvals.Approvals(tmp_path / "a.json")
    asked = []
    yes = lambda prompt: asked.append(prompt) or "y"
    g = store.require("clear-codes", "car-a", ask=yes, now=1000.0)
    assert store.require("clear-codes", "car-a", ask=yes, now=2000.0) == g and len(asked) == 1
    assert g.expires == 1000.0 + 2 * 3600
    store.require("clear-codes", "car-a", ask=yes, now=g.expires + 1)
    assert len(asked) == 2


def test_approval_is_per_vehicle_and_per_capability_and_can_be_refused_or_revoked(tmp_path):
    store = approvals.Approvals(tmp_path / "a.json")
    store.require("clear-codes", "car-a", ask=lambda p: "y")
    with pytest.raises(WriteBlocked, match="Not approved"):
        store.require("clear-codes", "car-b", ask=lambda p: "")
    with pytest.raises(WriteBlocked, match="not a registered capability"):
        store.require("flash", "car-a", ask=lambda p: "y")
    assert store.revoke() == 1 and store.find("clear-codes", "car-a") is None


def test_no_terminal_means_no_approval(tmp_path, monkeypatch):
    monkeypatch.setattr("sys.stdin", open("/dev/null"))
    with pytest.raises(WriteBlocked, match="person at a terminal"):
        approvals.Approvals(tmp_path / "a.json").require("clear-codes", "car-a")


def test_vehicle_key_is_a_hash():
    key = approvals.vehicle_key("REDACTED000000000")
    assert "REDACTED" not in key and len(key) == 16 and approvals.vehicle_key(None) == "no-vin"


# --- parked check ---

def test_parked_check():
    _, link = make()
    assert writes.check_parked(link) == "0 km/h, engine off"
    _, link = make([engine(speed=30, rpm=1800)])
    with pytest.raises(WriteBlocked, match="moving"):
        writes.check_parked(link, allow_idle=True, assume_parked=True)
    _, link = make([engine(rpm=750)])
    with pytest.raises(WriteBlocked, match="engine is running"):
        writes.check_parked(link)
    assert "idling at 750 rpm" in writes.check_parked(link, allow_idle=True)
    _, link = make([sim.UdsModule(0x7E0, 0x7E8)])
    with pytest.raises(WriteBlocked, match="--parked"):
        writes.check_parked(link)
    assert "owner's word" in writes.check_parked(link, assume_parked=True)


# --- clearing ---

def test_clear_obd_uds_and_kwp():
    _, link = make()
    assert writes.obd_codes(link)["stored"] == {"7E8": ["P0133"]}
    assert writes.obd_codes(link)["pending"] == {"7E8": ["P0133", "P0301"]}
    assert writes.clear_obd(link, grant()) == [0x7E8]
    assert writes.obd_codes(link) == {"stored": {"7E8": []}, "pending": {"7E8": []}, "permanent": {}}

    _, link = make()
    assert [c["code"] for c in writes.uds_codes(link, T)] == ["P0133-00", "P0301-00"]
    assert writes.clear_uds(link, T, grant()) is True and writes.uds_codes(link, T) == []

    _, link = make()
    with Tp20(link, 0x01) as ch:
        assert writes.kwp_codes(ch) == [{"code": 532, "status": 0x23}]
        writes.clear_kwp(ch, grant())
        assert writes.kwp_codes(ch) == []


# --- the command ---

@pytest.fixture
def car(monkeypatch, tmp_path):
    s = sim.SimElm327([engine()], [tp_engine()])
    monkeypatch.setattr(cli, "open_serial", lambda port, baud: s)
    monkeypatch.setenv("OBD2TOOL_PORT", "/dev/sim")
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    return s


def answer(monkeypatch, text):
    asked = []
    monkeypatch.setattr(approvals.Approvals.require, "__defaults__",
                        (lambda prompt: asked.append(prompt) or text, approvals.DEFAULT_HOURS, None))
    return asked


def test_clear_codes_command_shows_saves_asks_clears_and_logs(car, monkeypatch, capsys, tmp_path):
    asked = answer(monkeypatch, "y")
    assert cli.main(["clear-codes"]) == 0
    out = capsys.readouterr().out
    assert out.index("P0133") < out.index("Lasting effect") < out.index("Confirmed by: ['7E8']")
    assert "REDACTED" not in out and len(asked) == 1 and car.uds[0].dtcs == []
    records = [json.loads(ln) for ln in next((tmp_path / "runs").glob("*-clear-codes.jsonl")).read_text().splitlines()]
    assert records[0]["before"]["stored"] == {"7E8": ["P0133"]} and records[1]["after"]["stored"] == {"7E8": []}
    assert "REDACTED" not in json.dumps(records)
    # a second change in the same session is not asked again
    car.tp20[0x01].dtcs.append((1, 1))
    assert cli.main(["clear-codes", "--tp20", "01"]) == 0 and len(asked) == 1 and car.tp20[0x01].dtcs == []
    assert cli.main(["approvals"]) == 0 and "clear-codes" in capsys.readouterr().out
    assert cli.main(["approvals", "--revoke"]) == 0
    assert cli.main(["clear-codes", "--tx", "7E0"]) == 0 and len(asked) == 2


def test_clear_codes_command_prints_readiness_after_an_obd_clear(car, monkeypatch, capsys):
    answer(monkeypatch, "y")
    car.uds[0].readiness = bytes.fromhex("076500")      # made up: spark, 7 monitors, all complete
    assert cli.main(["dtc"]) == 0
    before = capsys.readouterr().out
    assert "ECU 7E8: MIL ON, 1 stored" in before and "7 of 7 complete" in before
    assert cli.main(["clear-codes"]) == 0
    out = capsys.readouterr().out
    assert out.index("Codes after") < out.index("Readiness (monitors since codes were cleared):")
    assert "ECU 7E8: spark ignition, 0 of 7 complete" in out and out.count("not complete") == 7
    # a module clear (--tx, --tp20) is not an OBD clear: no readiness section
    assert cli.main(["clear-codes", "--tx", "7E0"]) == 0 and "Readiness" not in capsys.readouterr().out
    assert cli.main(["clear-codes", "--tp20", "01"]) == 0 and "Readiness" not in capsys.readouterr().out


def test_clear_codes_command_readiness_without_an_answer(car, monkeypatch, capsys):
    answer(monkeypatch, "y")
    assert cli.main(["clear-codes"]) == 0
    assert capsys.readouterr().out.rstrip().endswith("Readiness (monitors since codes were cleared):\n  (no answer)")


def test_clear_codes_command_refused_sends_no_clear(car, monkeypatch, capsys):
    answer(monkeypatch, "n")
    assert cli.main(["clear-codes"]) == 2
    assert "04" not in car.sent and len(car.uds[0].dtcs) == 2
    assert "Not approved" in capsys.readouterr().err


def test_clear_codes_command_refuses_a_moving_vehicle_before_asking(car, monkeypatch, capsys):
    asked = answer(monkeypatch, "y")
    car.uds[0].speed = 12
    assert cli.main(["clear-codes"]) == 2
    assert asked == [] and "04" not in car.sent and "moving" in capsys.readouterr().err


# --- relayed approval (ADR-0013) ---

def test_relayed_approval_keeps_the_owners_words_and_replaces_the_old_grant(tmp_path):
    store = approvals.Approvals(tmp_path / "a.json")
    store.grant("coding", "car-a", 1, "relayed: yes, code the Q7")
    g = store.grant("coding", "car-a", 99, "relayed: again", now=1000.0)
    assert [x.source for x in store.active(1001.0)] == ["relayed: again"]
    assert g.expires == 1000.0 + approvals.MAX_HOURS * 3600
    with pytest.raises(WriteBlocked):
        store.grant("flash", "car-a", 1, "relayed: x")


def test_approve_command_relayed_then_change_runs_without_a_terminal(car, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr("sys.stdin", open("/dev/null"))
    assert cli.main(["clear-codes"]) == 2 and len(car.uds[0].dtcs) == 2      # no approval, no terminal
    assert cli.main(["approve", "clear-codes", "--owner-said", " "]) == 2
    assert cli.main(["approve", "clear-codes", "--owner-said", "clear the codes on the test car"]) == 0
    assert "relayed: clear the codes on the test car" in capsys.readouterr().out
    assert cli.main(["clear-codes"]) == 0 and car.uds[0].dtcs == []
    log = next((tmp_path / "runs").glob("*-clear-codes.jsonl")).read_text()
    assert "relayed: clear the codes on the test car" in log
    assert cli.main(["write-did", "--tx", "7E0", "0600", "01"]) == 2          # coding was not approved


# --- write-did (ADR-0014) ---

@pytest.fixture
def coded(car):
    car.uds[0].dids.update({0x0600: bytes.fromhex("0A0B0C"), 0x0601: b"\x01"})
    car.uds[0].locked = {0x0601}
    return car


def test_write_did_shows_saves_writes_reads_back_and_can_be_undone(coded, monkeypatch, capsys, tmp_path):
    asked = answer(monkeypatch, "y")
    assert cli.main(["write-did", "--tx", "7E0", "0600", "0A0BFF"]) == 0
    out = capsys.readouterr().out
    assert "now: 0A 0B 0C" in out and "new: 0A 0B FF" in out and "read back: 0A 0B FF  OK" in out
    assert "To undo: write-did --tx 7E0 0600 0A0B0C" in out and coded.uds[0].dids[0x0600] == bytes.fromhex("0A0BFF")
    records = [json.loads(x) for x in next((tmp_path / "runs").glob("*-coding.jsonl")).read_text().splitlines()]
    assert records[0]["before"] == "0A 0B 0C" and records[1] == {**records[1], "after": "0A 0B FF", "verified": True}
    assert cli.main(["write-did", "--tx", "7E0", "0600", "0A0B0C"]) == 0 and len(asked) == 1
    assert coded.uds[0].dids[0x0600] == bytes.fromhex("0A0B0C")


def test_write_did_refusals(coded, monkeypatch, capsys):
    asked = answer(monkeypatch, "y")
    sent = lambda: [c for c in coded.sent if c.startswith("2E")]
    assert cli.main(["write-did", "--tx", "7E0", "0600", "0A0B0C"]) == 0      # already that value
    assert "nothing was sent" in capsys.readouterr().out and asked == [] and sent() == []
    assert cli.main(["write-did", "--tx", "7E0", "0600", "0A"]) == 2          # wrong length
    assert "Nothing was sent" in capsys.readouterr().err and sent() == []
    assert cli.main(["write-did", "--tx", "7E0", "F190", "00" * 17]) == 2     # no answer for it here
    coded.uds[0].dids[0xF190] = b"REDACTED000000000"
    assert cli.main(["write-did", "--tx", "7E0", "F190", "00" * 17]) == 2     # identification: not coding
    assert sent() == [] and coded.uds[0].dids[0xF190] == b"REDACTED000000000"
    assert cli.main(["write-did", "--tx", "7E0", "0601", "02"]) == 2          # module wants security access
    assert "security access" in capsys.readouterr().err and coded.uds[0].dids[0x0601] == b"\x01"
    coded.uds[0].speed = 5
    assert cli.main(["write-did", "--tx", "7E0", "0600", "000000"]) == 2 and "moving" in capsys.readouterr().err


# --- active tests (ADR-0015) ---

@pytest.mark.parametrize("payload, ok", [
    ("2F010003FF", True), ("2F010000", True), ("2F010002", True), ("2F010004", False), ("2F0100", False),
    ("31010203", True), ("310202031122", True), ("31030203", True), ("31040203", False),
    ("3101E200", False), ("3101E2FF", False), ("3101FF00", False), ("3101FF01", False), ("3103FF02", False),
    ("2E060001", False), ("14FFFFFF", False), ("3400", False), ("1002", False)])
def test_active_test_grant(payload, ok):
    data = bytes.fromhex(payload)
    if ok:
        safety.check_uds_request(data, grant("active-test"))
    else:
        with pytest.raises(WriteBlocked):
            safety.check_uds_request(data, grant("active-test"))
    with pytest.raises(WriteBlocked):
        safety.check_uds_request(data, None)
    with pytest.raises(WriteBlocked):
        safety.check_uds_request(data, grant("coding") if not payload.startswith("2E") else None)


@pytest.fixture
def actuators(car):
    car.uds[0].outputs = {0x0100: b"\x00"}
    car.uds[0].routines = {0x0203: b"\x01\x02"}
    return car


def test_drive_output_holds_keeps_the_session_alive_and_returns_control():
    s, link = make([engine(outputs={0x0100: b"\x00"})])
    naps = []
    during, after = writes.drive_output(link, T, 0x0100, b"\xff", 5, grant("active-test"), sleep=naps.append)
    assert (during, after) == (b"\xff", b"\x00") and naps == [2.0, 2.0, 1.0]
    assert s.uds[0].driven == {} and s.sent.count("3E00") == 2
    assert [h.hex() for h in s.uds[0].history] == ["2f010003ff", "2f010000"]
    naps.clear()
    writes.drive_output(link, T, 0x0100, b"\xff", 500, grant("active-test"), sleep=naps.append)
    assert sum(naps) == writes.MAX_HOLD_S


def test_control_is_returned_when_the_hold_is_interrupted():
    s, link = make([engine(outputs={0x0100: b"\x00"})])

    def interrupted(_):
        assert s.uds[0].driven == {0x0100: b"\xff"}
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        writes.drive_output(link, T, 0x0100, b"\xff", 5, grant("active-test"), sleep=interrupted)
    assert s.uds[0].driven == {} and s.uds[0].history[-1] == bytes.fromhex("2f010000")


def test_io_control_command(actuators, monkeypatch, capsys, tmp_path):
    asked = answer(monkeypatch, "y")
    monkeypatch.setattr(writes.time, "sleep", lambda s: None)
    assert cli.main(["io-control", "--tx", "7E0", "0100", "FF", "--seconds", "1"]) == 0
    out = capsys.readouterr().out
    assert "Drive output 0100" in out and "while driven: FF" in out and "module reports: 00" in out
    assert len(asked) == 1 and "1003" in actuators.sent and actuators.uds[0].driven == {}
    log = next((tmp_path / "runs").glob("*-active-test.jsonl")).read_text()
    assert '"during": "FF"' in log and '"after": "00"' in log
    assert cli.main(["io-control", "--tx", "7E0", "0999", "FF"]) == 2      # no such output
    assert "requestOutOfRange" in capsys.readouterr().err


def test_routine_command_and_refusals(actuators, monkeypatch, capsys):
    asked = answer(monkeypatch, "y")
    assert cli.main(["routine", "--tx", "7E0", "start", "0203"]) == 0 and actuators.uds[0].running == {0x0203}
    assert cli.main(["routine", "--tx", "7E0", "results", "0203"]) == 0
    assert "module answered: 01 02" in capsys.readouterr().out
    assert cli.main(["routine", "--tx", "7E0", "stop", "0203"]) == 0 and actuators.uds[0].running == set()
    assert len(asked) == 1
    before = len(actuators.uds[0].history)
    for rid in ("FF00", "E200"):
        assert cli.main(["routine", "--tx", "7E0", "start", rid]) == 2
    assert len(actuators.uds[0].history) == before and "Refused UDS service 0x31" in capsys.readouterr().err
    actuators.uds[0].rpm = 800
    assert cli.main(["routine", "--tx", "7E0", "start", "0203"]) == 2 and "engine is running" in capsys.readouterr().err
    assert cli.main(["routine", "--tx", "7E0", "start", "0203", "--idle"]) == 0


def test_freeze_frame_is_saved_as_text_for_the_run_log(link, catalog):
    frames = writes.obd_freeze_frame(link, catalog)
    assert frames and all(set(f) == {"dtc", "values"} for f in frames.values())
    assert any(f["values"] for f in frames.values()) and json.dumps(frames)


# --- supported-functions query (ADR-0016) ---

def test_only_the_exact_query_is_a_read():
    safety.check_kwp_request(bytes.fromhex("31B80000"))
    for other in ("31B8", "31B80001", "31B80102", "31B9000A", "31BA0001", "32B80001", "31B8000000"):
        with pytest.raises(WriteBlocked):
            safety.check_kwp_request(bytes.fromhex(other))


def test_module_functions_command(car, capsys):
    car.tp20[0x01].functions = bytes.fromhex("010201050999")
    assert cli.main(["module-functions", "--tp20", "01"]) == 0
    out = capsys.readouterr().out
    assert "01 02 01 05 09 99" in out and "0105  Coding-II" in out and "0999  (not named)" in out
    car.tp20[0x01].functions = None
    assert cli.main(["module-functions", "--tp20", "01"]) == 2 and "refused" in capsys.readouterr().err


# --- baseline ---

def test_baseline_reads_saves_and_registers_without_sending_a_change(car, capsys, tmp_path):
    assert cli.main(["baseline", "--label", "testcar", "--tp20", "01-02"]) == 0
    out = capsys.readouterr().out
    for title in ("Adapter and protocol", "ECUs", "Supported PIDs", "Codes", "Modules", "Provenance register"):
        assert f"== {title}" in out
    assert len(list((tmp_path / "snapshots").glob("*.json"))) == 2
    register = json.loads((tmp_path / "provenance.json").read_text())
    assert "REDACTED000000000" not in json.dumps(register) and "testcar" in json.dumps(register)
    assert len(car.uds[0].dtcs) == 2 and not any(c.startswith(("04", "14", "2E", "2F", "31")) for c in car.sent)
    assert cli.main(["provenance", "show", "--label", "testcar"]) == 0 and "7E8" in capsys.readouterr().out


def test_clear_codes_logs_the_since_clear_counters_and_dtc_shows_them(car, monkeypatch, capsys, tmp_path):
    answer(monkeypatch, "y")
    # made up: 1234 km and 40 warm-ups since the last clear, 300 km with the MIL on
    car.uds[0].pids.update({0x21: bytes.fromhex("012C"), 0x30: bytes([40]), 0x31: bytes.fromhex("04D2")})
    assert cli.main(["dtc"]) == 0
    out = capsys.readouterr().out
    assert "Since codes were last cleared:" in out
    assert "ECU 7E8: distance_with_mil 300 km, warmups_since_clear 40, distance_since_clear 1234 km" in out
    assert cli.main(["clear-codes"]) == 0
    out = capsys.readouterr().out
    assert out.index("distance_since_clear 1234 km") < out.index("Confirmed by")
    records = [json.loads(ln) for ln in next((tmp_path / "runs").glob("*-clear-codes.jsonl")).read_text().splitlines()]
    assert records[0]["since_clear"] == {"7E8": {"distance_with_mil": "300 km", "warmups_since_clear": "40",
                                                 "distance_since_clear": "1234 km"}}
    assert cli.main(["dtc"]) == 0
    assert "warmups_since_clear 0, distance_since_clear 0 km" in capsys.readouterr().out
