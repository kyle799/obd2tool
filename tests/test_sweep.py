"""Discovery sweeps (ADR-0021) against the simulator: both sweeps, the saved file, no VIN on screen,
`compare` of two sweeps, the provenance register's refusal, sweeps that end early, and that only requests
on the read allowlists are sent. Every value here is made up."""

import json

import pytest

from obd2tool import cli, safety, sim, snapshots, sweep
from obd2tool.errors import LinkError

VIN = sim.PRACTICE_VIN.decode()
SHAPED = "TESTVN00000000000"      # shaped like a VIN (17 characters, none of I, O, Q); not a real one


@pytest.fixture
def data(monkeypatch, tmp_path):
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("OBD2TOOL_PORT", raising=False)
    monkeypatch.setattr(cli, "list_ports", lambda: [])
    return tmp_path


@pytest.fixture
def car(monkeypatch):
    """One practice car for the whole test, so a test can change it between runs and see what was sent."""
    c = sim.practice_car()
    monkeypatch.setattr(sim, "practice_car", lambda: c)
    return c


def files(data):
    return sorted((data / "sim" / "snapshots").glob("*-sweep-*.json"))


def run(data, capsys, *argv, code=0):
    """Run one sweep; return (the new file's content, its path, stdout, stderr)."""
    before = files(data)
    assert cli.main(["--sim", "sweep", "--delay", "0", *argv]) == code
    out = capsys.readouterr()
    new = [p for p in files(data) if p not in before]
    assert len(new) <= 1
    return (json.loads(new[0].read_text()) if new else None), (new[0] if new else None), out.out, out.err


def on(module, method, when, do):
    """Make `module.<method>(request)` do something else for the requests `when` picks."""
    real = getattr(module, method)
    setattr(module, method, lambda req: do(req) if when(req) else real(req))


def raiser(exc, times=None):
    left = [times]

    def do(_req):
        if left[0] is None or left[0] > 0:
            left[0] = None if left[0] is None else left[0] - 1
            raise exc
        return bytes([0x7F, _req[0], 0x11])
    return do


# -- the two sweeps and the file ----------------------------------------------------------------------

def test_tp20_sweep_reads_identification_codes_and_every_group(data, car, capsys):
    doc, path, out, err = run(data, capsys, "--tp20", "01")
    assert path.name.endswith("-sweep-tp20-01.json") and path.parent == data / "sim" / "snapshots"
    assert doc["kind"] == snapshots.SWEEP == "module-sweep" and doc["taken"] and doc["target"] == "tp20 01"
    assert doc["protocol"] == "kwp2000-tp20" and doc["range"] == doc["tried"] == "1-255" and doc["stopped"] is None
    assert doc["adapter"]["adapter"].startswith("ELM327")
    assert doc["identification"]["part_number"] == "SIM-TP-ENGINE-01"
    assert doc["dtcs"] == [{"code": 60001, "status": 0x23}, {"code": 60002, "status": 0x35}]
    assert [g["group"] for g in doc["groups"]] == [1, 2, 3, 125]
    first = doc["groups"][0]["fields"][0]
    assert (first["id"], first["a"], first["b"], first["decoded"], first["text"]) == (1, 0xC8, 0x64, True, "4000 rpm")
    raw = doc["groups"][1]["fields"][3]
    assert (raw["id"], raw["decoded"]) == (37, False) and raw["text"].startswith("raw a=0x00 b=0x00")
    assert doc["groups"][2]["fields"][2]["text"] == "raw a=0x01 b=0x02 (no formula known)"
    assert doc["refused"] == {"0x11 serviceNotSupported": 251} and doc["link_errors"] == [] and doc["reopened"] == 0
    # the screen: a summary on stdout, progress and the file on stderr
    for text in ("tp20 01: measuring block groups 1-255", "4 answered", "0x11 serviceNotSupported: 251",
                 "SIM-TP-ENGINE-01", "2 trouble code(s)", "60001", "group 002  0 rpm | 10.0 °C | 12.400 V | raw",
                 "group 125", "unverified on a car"):
        assert text in out, text
    assert "255/255 groups, 4 answered" in err and f"Saved to {path}" in err and "Reads only" in err


def test_tp20_sweep_starts_the_session_once_not_per_refused_group(data, car, capsys):
    asked = []
    on(car.tp20[0x17], "kwp", lambda req: asked.append(bytes(req)) and False, None)
    doc, _, out, _ = run(data, capsys, "--tp20", "17", "--groups", "1-20")
    assert [g["group"] for g in doc["groups"]] == [1] and doc["refused"] == {"0x11 serviceNotSupported": 19}
    assert doc["identification"]["component"] == "SIM PRACTICE BODY" and len(doc["dtcs"]) == 1
    assert asked.count(b"\x10\x89") == 1 and asked[:3] == [b"\x1a\x9b", b"\x10\x89", b"\x1a\x9b"]
    assert len([r for r in asked if r[0] == 0x21]) == 20


def test_uds_sweep_reads_the_identification_range(data, car, capsys):
    doc, path, out, err = run(data, capsys, "--tx", "7E0")
    assert path.name.endswith("-sweep-7E0-7E8.json")
    assert doc["kind"] == "module-sweep" and doc["target"] == "7E0/7E8" and doc["protocol"] == "uds"
    assert doc["range"] == doc["tried"] == "F180-F19F" and doc["extended"] is False and doc["stopped"] is None
    assert [e["did"] for e in doc["identifiers"]] == ["F186", "F187", "F189", "F18A", "F18C", "F190", "F191", "F197"]
    part = doc["identifiers"][1]
    assert part == {"did": "F187", "name": "spare_part_number", "hex": b"SIM-ENGINE-0001".hex(" ").upper(),
                    "text": "SIM-ENGINE-0001", "vin": False}
    assert doc["identifiers"][0]["text"] == "01"
    assert doc["refused"] == {"0x31 requestOutOfRange": 23, "0x33 securityAccessDenied": 1} and doc["no_answer"] == 0
    for text in ("7E0/7E8: identifiers F180-F19F", "8 answered", "0x31 requestOutOfRange: 23",
                 "0x33 securityAccessDenied: 1", "F187  spare_part_number        SIM-ENGINE-0001"):
        assert text in out, text
    assert "32/32 identifiers, 8 answered" in err


def test_the_saved_path_is_added_to_the_sessions_list(data, car, capsys):
    args = cli.build_parser().parse_args(["--sim", "sweep", "--tx", "710", "--dids", "F187-F189", "--delay", "0"])
    session = cli.Session(args)
    sweep.command(session)
    assert len(session.saved) == 1 and json.loads(session.saved[0].read_text())["target"] == "710/718"
    sweep.command(session)                          # the same second: a new file, not the first one again
    assert len(set(session.saved)) == 2 and all(p.exists() for p in session.saved)


def test_extended_session_and_tester_present(data, car, capsys, monkeypatch):
    engine = car.uds[0]
    engine.needs_extended = True
    asked = []
    on(engine, "handle", lambda req: asked.append(bytes(req)) and False, None)
    doc, _, _, _ = run(data, capsys, "--tx", "7E0", "--dids", "F187-F189")
    assert doc["identifiers"] == [] and doc["refused"] == {"0x7F serviceNotSupportedInActiveSession": 3}
    assert b"\x10\x03" not in asked                 # no session change unasked (ADR-0010)
    asked.clear()
    monkeypatch.setattr(sweep, "TESTER_PRESENT_S", -1.0)      # as if every pause were a long one
    doc, _, _, _ = run(data, capsys, "--tx", "7E0", "--dids", "F187-F189", "--extended")
    assert [e["did"] for e in doc["identifiers"]] == ["F187", "F189"] and doc["extended"] is True
    assert asked[0] == b"\x10\x03" and asked.count(b"\x10\x03") == 1 and asked.count(b"\x3e\x00") == 2


def test_bad_arguments_send_nothing(data, car, capsys):
    for argv in (["--tp20", "01", "--tx", "7E0"], [], ["--tp20", "01", "--groups", "0-256"],
                 ["--tp20", "01", "--groups", "9-3"], ["--tx", "7E0", "--dids", "F1XX"], ["--tp20", "01", "--delay", "-1"]):
        assert cli.main(["--sim", "sweep", *argv]) == 2
    assert not files(data) and not [c for c in car.sent if not c.startswith("AT")]
    assert cli.main(["--sim", "sweep", "--tp20", "05"]) == 2          # no module there: nothing read, no file
    assert "no module answered" in capsys.readouterr().err and not files(data)


# -- never a VIN on screen ----------------------------------------------------------------------------

def test_no_vin_on_screen_but_in_the_file(data, car, capsys):
    car.uds[0].dids.update({0x0610: VIN.encode() + b"\x00", 0x0611: SHAPED.encode(), 0x0612: b"SIM NOT A VIN"})
    doc, path, out, err = run(data, capsys, "--tx", "7E0", "--dids", "0600-0612")
    assert VIN not in out + err and SHAPED not in out + err and out.count("(present, not shown)") == 2
    assert "SIM NOT A VIN" in out
    assert {e["did"]: e["vin"] for e in doc["identifiers"]} == {"0600": False, "0601": False, "0602": False,
                                                                 "0610": True, "0611": True, "0612": False}
    assert VIN in path.read_text() and "may contain the VIN" in err
    doc, path, out, err = run(data, capsys, "--tx", "7E0")           # the identifier the data file flags
    assert VIN not in out + err and "F190  vin                      (present, not shown)" in out
    assert doc["identifiers"][5]["text"] == VIN


def test_no_vin_on_screen_from_tp20(data, car, capsys):
    engine = car.tp20[0x01]
    spelled = (VIN + "X").encode()
    engine.blocks = {10 + i: b"".join(b"\x11" + spelled[j : j + 2] for j in range(6 * i, 6 * i + 6, 2))
                     for i in range(3)}
    engine.blocks[20] = bytes.fromhex("01C864")
    engine.ident = b"SIM-TP-ENGINE-01" + bytes(10) + VIN.encode()
    doc, path, out, err = run(data, capsys, "--tp20", "01", "--groups", "1-30")
    assert VIN not in out + err and "SI" not in out.replace("SIM-TP", "") and "4000 rpm" in out
    assert out.count("(present, not shown)") == 10 and doc["vin_fields"] == ["component"] and doc["vin_in_groups"]
    assert doc["identification"]["component"] == VIN and doc["groups"][0]["fields"][0]["text"] == "SI"
    engine.blocks[10] = bytes.fromhex("115858115858115858")
    engine.ident = b"SIM-TP-ENGINE-01" + bytes(10) + SHAPED.encode()
    _, newer, _, _ = run(data, capsys, "--tp20", "01", "--groups", "1-30")
    assert cli.main(["compare", str(path), str(newer)]) == 0
    out = capsys.readouterr().out
    assert VIN not in out and SHAPED not in out and "SI" not in out and "XX" not in out
    assert "tp20 01 component: changed (values not shown)" in out
    assert "tp20 01 group 010 field 1: changed (values not shown)" in out


def test_looks_like_vin():
    assert snapshots.looks_like_vin(SHAPED) and snapshots.looks_like_vin(f" {SHAPED} ")
    for text in (VIN, "SIM-ENGINE-0001", SHAPED[:-1], SHAPED + "0", "", None, 5):
        assert not snapshots.looks_like_vin(text)


# -- compare, provenance ------------------------------------------------------------------------------

def test_compare_two_uds_sweeps(data, car, capsys):
    engine = car.uds[0]
    _, old, _, _ = run(data, capsys, "--tx", "7E0")
    assert cli.main(["compare", str(old), str(old)]) == 0 and capsys.readouterr().out == "No differences.\n"
    engine.dids[0xF189] = b"SIM-SW-0002"
    engine.dids[0xF190] = b"SIMVIN00000000001"
    engine.dids[0xF181] = b"SIM-APP-0001"
    del engine.dids[0xF18A]
    _, new, _, _ = run(data, capsys, "--tx", "7E0")
    assert cli.main(["compare", str(old), str(new)]) == 0
    out = capsys.readouterr().out
    assert out.splitlines() == [
        "7E0/7E8 F181 application_software: new",
        "7E0/7E8 F189 software_version: 'SIM-SW-0001' -> 'SIM-SW-0002'",
        "7E0/7E8 F18A supplier: no longer answers",
        "7E0/7E8 F190 vin: changed (values not shown)"]
    assert "SIMVIN" not in out
    # a shorter sweep: only what both tried is compared, and it says so
    _, short, _, _ = run(data, capsys, "--tx", "7E0", "--dids", "F187-F189")
    assert cli.main(["compare", str(new), str(short)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 1 and "did not try the same range (F180-F19F, then F187-F189)" in out[0]
    # another module, another kind of file
    _, gateway, _, _ = run(data, capsys, "--tx", "710")
    assert cli.main(["compare", str(new), str(gateway)]) == 2
    assert "not the same module" in capsys.readouterr().err
    assert cli.main(["--sim", "modules", "--save"]) == 0
    capsys.readouterr()
    [scan] = (data / "sim" / "snapshots").glob("*-modules.json")
    assert cli.main(["compare", str(scan), str(new)]) == 2
    assert "Can't compare a module-scan snapshot with a module-sweep one" in capsys.readouterr().err


def test_compare_two_tp20_sweeps(data, car, capsys):
    engine = car.tp20[0x01]
    _, old, _, _ = run(data, capsys, "--tp20", "01")
    engine.blocks[1] = bytes.fromhex("01C8650732FF")          # field 1 moved
    engine.blocks[40] = bytes.fromhex("01C800")               # a new group
    del engine.blocks[125]                                    # one gone
    engine.dtcs = [(60001, 0x24), (60009, 0x23)]
    engine.ident = b"SIM-TP-ENGINE-02" + bytes(10) + b"SIM PRACTICE ENGINE"
    _, new, _, _ = run(data, capsys, "--tp20", "01")
    assert cli.main(["compare", str(old), str(new)]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "tp20 01 part_number: 'SIM-TP-ENGINE-01' -> 'SIM-TP-ENGINE-02'",
        "tp20 01 code 60001: status 0x23 -> 0x24",
        "tp20 01 code 60002: gone",
        "tp20 01 code 60009: new",
        "tp20 01 group 001 field 1: 4000 rpm [id 1 a=0xC8 b=0x64] -> 4040 rpm [id 1 a=0xC8 b=0x65]",
        "tp20 01 group 040: new",
        "tp20 01 group 125: no longer answers"]


def test_provenance_refuses_a_sweep(data, car, capsys):
    _, path, _, _ = run(data, capsys, "--tx", "7E0")
    assert cli.main(["--sim", "provenance", "add", str(path), "--label", "practice"]) == 2
    err = capsys.readouterr().err
    assert str(path) in err and "a discovery sweep" in err and "`modules --save`" in err
    assert not (data / "sim" / "provenance.json").exists()
    assert snapshots.SWEEP not in snapshots.KINDS                 # what the register and `baseline` take


# -- sweeps that end early ----------------------------------------------------------------------------

def test_interrupted_sweeps_still_save(data, car, capsys):
    on(car.tp20[0x01], "kwp", lambda req: req == b"\x21\x03", raiser(KeyboardInterrupt()))
    doc, path, out, err = run(data, capsys, "--tp20", "01")
    assert doc["stopped"] == "interrupted" and doc["tried"] == "1-2" and doc["range"] == "1-255"
    assert [g["group"] for g in doc["groups"]] == [1, 2] and doc["identification"]["part_number"]
    assert "tried 1-2" in out and "Interrupted" in err and f"Saved to {path}" in err
    on(car.uds[0], "handle", lambda req: req == b"\x22\xf1\x8c", raiser(KeyboardInterrupt()))
    doc, path, out, err = run(data, capsys, "--tx", "7E0")
    assert doc["stopped"] == "interrupted" and doc["tried"] == "F180-F18B"
    assert [e["did"] for e in doc["identifiers"]] == ["F186", "F187", "F189", "F18A"] and "Interrupted" in err


def test_one_link_error_is_noted_and_the_sweep_goes_on(data, car, capsys):
    on(car.tp20[0x01], "kwp", lambda req: req == b"\x21\x02", raiser(LinkError("made-up bus error"), times=1))
    doc, _, out, _ = run(data, capsys, "--tp20", "01", "--groups", "1-5")
    assert doc["stopped"] is None and doc["tried"] == "1-5" and [g["group"] for g in doc["groups"]] == [1, 3]
    assert doc["link_errors"] == [{"at": "group 002", "error": "made-up bus error"}] and doc["reopened"] == 1
    assert "link error at group 002: made-up bus error" in out and "channel reopened 1 time(s)" in out


def test_several_link_errors_in_a_row_stop_the_sweep_and_save(data, car, capsys):
    on(car.tp20[0x01], "kwp", lambda req: req[0] == 0x21 and req[1] >= 3, raiser(LinkError("made-up bus error")))
    doc, path, out, err = run(data, capsys, "--tp20", "01", code=2)
    assert doc["tried"] == "1-4" and len(doc["link_errors"]) == sweep.MAX_LINK_ERRORS == 3
    assert "3 link errors in a row, the last at group 005" in doc["stopped"]
    assert [g["group"] for g in doc["groups"]] == [1, 2] and "4000 rpm" in out
    assert "The sweep stopped early" in err and "What was read until then is in the file" in err
    assert f"Saved to {path}" in err
    on(car.uds[0], "handle", lambda req: req[0] == 0x22 and req[2] >= 0x88, raiser(LinkError("made-up bus error")))
    doc, _, _, err = run(data, capsys, "--tx", "7E0", code=2)
    assert [e["did"] for e in doc["identifiers"]] == ["F186", "F187"] and "the last at F18A" in doc["stopped"]


def test_module_closing_the_channel_is_reopened_and_the_group_read_again(data, monkeypatch, capsys):
    class Closing(sim.SimElm327):
        drops = 1

        def _raw(self, frame):
            lines = super()._raw(frame)
            if self._chan is not None and getattr(self._chan, "drop", False):
                self._chan.drop, self._chan = False, None
                Closing.drops -= 1
                return [self._line(0x300, b"\xa8", False)]
            return lines

    plain = sim.practice_car()
    body = plain.tp20[0x17]                        # wants the 10 89 session again on the new channel
    body.blocks[4] = bytes.fromhex("01C864")
    c = Closing(plain.uds, plain.tp20.values())
    monkeypatch.setattr(sim, "practice_car", lambda: c)
    asked = []
    real = body.kwp

    def kwp(req):
        asked.append(bytes(req))
        if req == b"\x21\x04" and Closing.drops:
            body.drop = True
        return real(req)
    body.kwp = kwp
    doc, _, out, _ = run(data, capsys, "--tp20", "17", "--groups", "1-6")
    assert doc["stopped"] is None and doc["reopened"] == 1 and doc["link_errors"] == []
    assert [g["group"] for g in doc["groups"]] == [1, 4] and doc["tried"] == "1-6"
    # closed; the channel reopens itself, starts the session again and sends the read again (ADR-0038)
    assert asked.count(b"\x21\x04") == 2 and asked.count(b"\x10\x89") == 2
    assert "channel reopened 1 time(s)" in out


def test_a_module_that_stops_answering_ends_the_uds_sweep(data, car, capsys):
    engine = car.uds[0]
    on(engine, "handle", lambda req: req[0] == 0x22 and req[2] >= 0x90, lambda req: None)
    doc, _, _, _ = run(data, capsys, "--tx", "7E0")        # silent for identifiers, but it is there
    assert doc["stopped"] is None and doc["no_answer"] == 16 and doc["tried"] == "F180-F19F"
    on(engine, "handle", lambda req: req[0] == 0x3E or (req[0] == 0x22 and req[2] >= 0x88), lambda req: None)
    doc, _, _, err = run(data, capsys, "--tx", "7E0", code=2)
    assert doc["no_answer"] == sweep.MAX_SILENT == 10 and doc["tried"] == "F180-F191"
    assert "does not answer" in doc["stopped"] and "stopped early" in err
    assert [e["did"] for e in doc["identifiers"]] == ["F186", "F187"]


# -- reads only ---------------------------------------------------------------------------------------

def test_only_requests_on_the_read_allowlists_are_sent(data, car, capsys, monkeypatch):
    kwp_seen, uds_seen, obd_seen = [], [], []
    for m in car.tp20.values():
        on(m, "kwp", lambda req: kwp_seen.append(bytes(req)) and False, None)
    for m in car.uds:
        on(m, "handle", lambda req: uds_seen.append(bytes(req)) and False, None)
        on(m, "handle_obd", lambda req: obd_seen.append(bytes(req)) and False, None)
    car.uds[1].needs_extended = True
    monkeypatch.setattr(sweep, "TESTER_PRESENT_S", -1.0)
    run(data, capsys, "--tp20", "01")
    run(data, capsys, "--tp20", "17", "--groups", "0-40")
    run(data, capsys, "--tx", "7E0", "--dids", "F180-F1FF")
    run(data, capsys, "--tx", "710", "--extended")
    assert kwp_seen and uds_seen and obd_seen
    for req in kwp_seen:
        safety.check_kwp_request(req)                 # no grant: a read, or it raises
    for req in uds_seen:
        safety.check_uds_request(req)
    for req in obd_seen:
        safety.check_obd_request(req[0], req[1:])
    for cmd in car.sent:
        if cmd.startswith("AT"):
            safety.check_at_command(cmd)
    assert {r[:1] for r in kwp_seen} == {b"\x1a", b"\x18", b"\x21", b"\x10"}
    assert {r for r in kwp_seen if r[0] != 0x21} == {b"\x1a\x9b", b"\x18\x02\xff\x00", b"\x10\x89"}
    assert all(len(r) == 2 for r in kwp_seen if r[0] == 0x21)
    assert len([r for r in kwp_seen if r[0] == 0x21]) == 255 + 41 + 1       # one per group, one again after 10 89
    assert {r[:1] for r in uds_seen} == {b"\x22", b"\x10", b"\x3e"}
    assert {r for r in uds_seen if r[0] != 0x22} == {b"\x10\x03", b"\x3e\x00"}
    assert len([r for r in uds_seen if r[0] == 0x22]) == 128 + 32
    assert {r[:1] for r in obd_seen} <= {b"\x01", b"\x09"}                 # the protocol search, the VIN
    # and the guard itself is as it was: a sweep cannot ask for anything else
    assert set(safety.KWP_READ_SERVICES) == {0x1A, 0x18, 0x21, 0x3E}
    assert set(safety.UDS_READ_SERVICES) == {0x10, 0x22, 0x19, 0x3E}
