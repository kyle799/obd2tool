"""Bus captures, bus message definitions and the start check (ADR-0029). Synthetic data only."""

import io

import pytest

from obd2tool import buscap, busmsg, cli
from obd2tool.buscap import CapFrame
from obd2tool.canbus import SimBus
from obd2tool.errors import LinkError
from obd2tool.isotp import Frame

HEAD = 'vehicle = "t"\nsource = "synthetic"\n'
MSG = HEAD + '[[message]]\nid = 0x100\nname = "m"\nlength = 2\nsource = "synthetic"\nverified = false\n'


@pytest.fixture
def defs():
    return busmsg.load("sim-practice")


def cap(*rows, t0=100.0, step=0.1):
    return [CapFrame(t0 + i * step, "can0", can_id, bytes.fromhex(data)) for i, (can_id, data) in enumerate(rows)]


# --- captures ---
def test_candump_lines_round_trip():
    frames = [CapFrame(1796256000.123456, "can0", 0x3C0, bytes.fromhex("0011223344556677")),
              CapFrame(1796256000.5, "can1", 0x18DAF110, b""), CapFrame(3.0, "vcan0", 0x7FF, b"\x01")]
    text = [f.text() for f in frames]
    assert text[0] == "(1796256000.123456) can0 3C0#0011223344556677"
    assert text[1] == "(1796256000.500000) can1 18DAF110#"
    assert buscap.parse(text) == frames


def test_parse_skips_comments_fd_and_remote_frames_and_refuses_the_rest():
    lines = ["# note", "", "(1.0) can0 123#R", "(1.0) can0 123##1AABB", "(2.0) can0 123#AA"]
    assert buscap.parse(lines) == [CapFrame(2.0, "can0", 0x123, b"\xaa")]
    for bad in ("can0 123#AA", "(1.0) can0 12#AA", "(1.0) can0 123#A", "(1.0) can0 123#" + "00" * 9, "hello"):
        with pytest.raises(ValueError, match="line 1"):
            buscap.parse([bad])


def test_summary_counts_periods_and_changed_bits():
    s = buscap.summarize(cap((0x100, "0000"), (0x200, "FF"), (0x100, "0100"), (0x100, "0300"), (0x100, "0100")))
    assert list(s) == [0x100, 0x200]
    a = s[0x100]
    assert (a.count, a.lengths, a.changing()) == (4, {2}, "03 ..")
    assert a.period_ms == pytest.approx((0.4 - 0.0) * 1000 / 3)
    assert s[0x200].period_ms is None and s[0x200].changing() == ".."


def test_diff_finds_the_new_id_value_and_bit():
    before = cap((0x100, "0000"), (0x100, "0100"), (0x300, "AA"), (0x400, "00"))
    after = cap((0x100, "0000"), (0x100, "0180"), (0x300, "AA"), (0x500, "01"))
    d = {x.can_id: x for x in buscap.diff(before, after)}
    assert d[0x400].kind == "gone" and d[0x500].kind == "new" and 0x300 not in d
    assert d[0x100].new_values == ((1, (0x80,)),) and d[0x100].new_bits == ((1, 0x80),)
    assert buscap.diff(before, before) == []


def test_record_only_receives_and_writes_candump_lines():
    bus = SimBus(traffic=[Frame(0x3C0, b"\x01\x02"), Frame(0x18DAF110, b"")])
    out = io.StringIO()
    assert buscap.record(bus, 1.0, out, clock=lambda: 5.0) == 2
    assert out.getvalue().splitlines() == ["(5.000000) sim 3C0#0102", "(5.000000) sim 18DAF110#"]
    assert bus.sent == [] and bus.listen_only
    with pytest.raises(LinkError):
        bus.send(0x7DF, b"\x02\x01\x00")


# --- definitions ---
def test_little_and_big_endian_signals_decode_and_encode(defs):
    drive = defs.by_id[0x1A0]
    data = drive.encode({"gear": "D", "brake_pedal": "pressed", "wheel_speed": 123.45})
    assert data == bytes.fromhex("0B003039")
    assert drive.decode(data) == {"gear": "D", "brake_pedal": "pressed", "engine_running": "no",
                                  "wheel_speed": pytest.approx(123.45)}
    body = defs.by_id[0x3C0]
    assert body.decode(bytes.fromhex("64021600")) == {
        "window_fl_position": 100, "interior_lamp": "off", "hood": "open", "doors_closed": "no",
        "cabin_setpoint": 21.0}
    assert body.decode(b"\x64") == {"window_fl_position": 100}       # a short frame: only what fits
    assert defs.decode(0x555, bytes(8)) == {}


def test_signed_signal_and_value_that_does_not_fit():
    d = busmsg.parse(MSG + '[[message.signal]]\nname = "s"\nstart = 4\nwidth = 4\nsigned = true\n')
    sig = d.messages[0].signals[0]
    assert d.messages[0].decode(b"\xf0\x00") == {"s": -1}
    assert d.messages[0].encode({"s": -8}) == b"\x80\x00"
    with pytest.raises(busmsg.BadDefinition):
        sig.to_raw(8)


@pytest.mark.parametrize("text, why", [
    (HEAD + '[[message]]\nid = 1\nname = "m"\nlength = 2\n', "source"),
    (MSG.replace('source = "synthetic"\nverified', 'source = " "\nverified'), "empty"),
    (MSG + '[[message.signal]]\nname = "s"\nstart = 12\nwidth = 8\n', "fit"),
    (MSG + '[[message.signal]]\nname = "s"\nstart = 0\nwidth = 8\nbyte_order = "middle"\n', "byte_order"),
    (MSG + '[[message.signal]]\nname = "s"\nstart = 0\nwidth = 1\n[[message.signal]]\nname = "s"\nstart = 1\nwidth = 1\n', "already used"),
    (MSG + 'colour = "red"\n', "unknown key"),
    (MSG.replace("length = 2", "length = 9"), "length"),
    (MSG + '[[command]]\nname = "c"\nid = 1\ndata = "zz"\nfeature = "windows"\nsource = "s"\nverified = false\n', "hex"),
    (MSG + '[[command]]\nname = "c"\nid = 1\ndata = "01"\nfeature = "engine"\nsource = "s"\nverified = false\n', "feature"),
    (MSG + '[[command]]\nname = "c"\nid = 1\ndata = "01"\nfeature = "windows"\nsets = { nope = 1 }\nsource = "s"\nverified = false\n', "unknown signal"),
    (MSG + '[[start_condition]]\nsignal = "nope"\nequals = 1\nsource = "s"\nverified = false\n', "unknown signal"),
    (MSG + '[[message.signal]]\nname = "s"\nstart = 0\nwidth = 1\n[[start_condition]]\nsignal = "s"\nsource = "s"\nverified = false\n', "needs"),
    ("vehicle = [", "bus definitions"),
])
def test_bad_definitions_are_refused(text, why):
    with pytest.raises(busmsg.BadDefinition, match=why):
        busmsg.parse(text)


def test_packaged_file_is_marked_synthetic_and_unverified(defs):
    assert busmsg.names() == ["sim-practice"]
    assert "synthetic" in defs.source
    rows = [*defs.messages, *defs.commands, *defs.start_conditions]
    assert rows and all(r.source == "synthetic" and not r.verified for r in rows)
    assert {c.feature for c in defs.commands} >= {"windows", "lighting", "climate"}


def test_load_from_a_path_and_unknown_name(tmp_path):
    f = tmp_path / "mine.toml"
    f.write_text(MSG)
    assert busmsg.load(str(f)).vehicle == "t"
    with pytest.raises(busmsg.BadDefinition, match="No bus definitions"):
        busmsg.load("nope")
    with pytest.raises(busmsg.BadDefinition):
        busmsg.load(str(tmp_path / "missing.toml"))


# --- the simulated body controller: commands as data, checked against their expected effect ---
def test_every_command_leads_to_the_signal_values_it_names(defs):
    for c in defs.commands:
        body = busmsg.SimBody(defs)
        bus = SimBus(nodes=[body])
        bus._send(c.id, c.data)              # the tester side of the simulated bus, below the link
        seen = defs.latest(iter(bus.queue))
        assert body.seen == [c.name]
        for signal, value in c.sets:
            assert seen[signal] == value, c.name
    body = busmsg.SimBody(defs)
    assert body.on_frame(0x3B5, b"\x09\x09") == [] and body.seen == []     # not a known command: ignored


# --- start conditions ---
def test_start_check_fails_closed(defs):
    good = {"gear": "P", "hood": "closed", "doors_closed": "yes", "engine_running": "no", "wheel_speed": 0.0}
    assert defs.start_ready(good)
    for signal, bad in (("gear", "D"), ("hood", "open"), ("engine_running", "yes"), ("wheel_speed", 0.01),
                        ("wheel_speed", "fast"), ("doors_closed", None)):
        values = {**good, signal: bad}
        assert not defs.start_ready(values), signal
        assert [c.signal for c, _, ok in defs.start_check(values) if not ok] == [signal]
    assert not defs.start_ready({})                                  # nothing seen: not ready
    assert not busmsg.parse(MSG).start_ready(good)                   # no conditions defined: not ready


# --- the command line ---
@pytest.fixture
def capture(tmp_path, defs):
    def write(name, **state):
        body = busmsg.SimBody(defs, state)
        path = tmp_path / name
        path.write_text("".join(CapFrame(10.0 + i, "can0", f.can_id, f.data).text() + "\n"
                                for i, f in enumerate(body.frames() * 2)))
        return str(path)
    return write


def test_cli_summary_diff_decode(capture, capsys):
    idle = capture("idle.log", doors_closed="yes")
    lamp = capture("lamp.log", doors_closed="yes", interior_lamp="on")
    assert cli.main(["bus", "summary", idle]) == 0
    assert "2 ids, 4 frames" in capsys.readouterr().out
    assert cli.main(["bus", "diff", idle, lamp]) == 0
    assert "3C0  byte 1: new values 05" in capsys.readouterr().out
    assert cli.main(["bus", "diff", idle, idle]) == 0
    assert "Nothing in the second capture" in capsys.readouterr().out
    assert cli.main(["bus", "decode", lamp, "--defs", "sim-practice"]) == 0
    out = capsys.readouterr().out
    assert "interior_lamp            on" in out and "9 signals" in out
    assert cli.main(["bus", "decode", lamp, "--defs", "sim-practice", "--all"]) == 0
    assert capsys.readouterr().out.count("interior_lamp") == 2


def test_cli_start_check_exit_codes(capture, capsys):
    assert cli.main(["bus", "start-check", capture("ok.log", doors_closed="yes"), "--defs", "sim-practice"]) == 0
    out = capsys.readouterr().out
    assert "READY" in out and "5 of 5 conditions are unverified" in out
    assert cli.main(["bus", "start-check", capture("d.log", doors_closed="yes", gear="D"), "--defs", "sim-practice"]) == 1
    out = capsys.readouterr().out
    assert "FAIL gear" in out and "NOT READY" in out


def test_cli_defs_check_and_errors(tmp_path, capsys):
    assert cli.main(["bus", "defs"]) == 0
    assert "sim-practice" in capsys.readouterr().out
    assert cli.main(["bus", "defs", "sim-practice"]) == 0
    out = capsys.readouterr().out
    assert "command window_fl_open (windows): 3B5#0164" in out and "unverified: synthetic" in out
    assert cli.main(["bus", "check"]) == 0
    capsys.readouterr()
    bad = tmp_path / "bad.log"
    bad.write_text("nonsense\n")
    assert cli.main(["bus", "summary", str(bad)]) == 2
    assert "not a candump log line" in capsys.readouterr().err
    assert cli.main(["bus", "record"]) == 2
    assert "needs --can" in capsys.readouterr().err


def test_cli_record_in_practice_mode(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    assert cli.main(["--sim", "--can", "sim", "bus", "record", "--seconds", "1"]) == 0
    (path,) = (tmp_path / "sim" / "captures").glob("*.log")
    assert len(buscap.load(path)) == 10
    assert "keep it out of the repo" in capsys.readouterr().err
    assert cli.main(["bus", "start-check", str(path), "--defs", "sim-practice"]) == 0
