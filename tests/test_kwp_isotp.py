"""KWP2000 on plain ISO-TP (ADR-0049) and `probe`. Simulator only; every answer here is made up."""

import json

import pytest

from obd2tool import cli, kwp
from obd2tool.elm327 import Elm327Link
from obd2tool.errors import WriteBlocked
from obd2tool.kwpisotp import KwpIsoTp
from obd2tool.link import Target
from obd2tool.sim import SimElm327, Tp20Module, UdsModule

IDENT = b"SIM0906032  0010" + bytes(10) + b"SIM ENGINE KWP"


def kwp_engine(**kw) -> UdsModule:
    logic = Tp20Module(0x00, 0, ident=IDENT, dtcs=[(16684, 0x23)], blocks={1: bytes.fromhex("01 C8 00 05 0A 64")},
                       functions=b"\x01\x18", **kw)
    return UdsModule(0x7E0, 0x7E8, obd=True, speed=0, kwp=logic)


@pytest.fixture
def car(monkeypatch, tmp_path):
    s = SimElm327([kwp_engine()])
    monkeypatch.setattr(cli, "open_serial", lambda port, baud: s)
    monkeypatch.setenv("OBD2TOOL_PORT", "/dev/sim")
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    return s


def test_reads_go_on_plain_isotp_and_writes_are_refused_unsent():
    sim = SimElm327([kwp_engine()])
    ch = KwpIsoTp(Elm327Link(sim), Target(0x7E0, 0x7E8))
    assert kwp.identify(ch)["part_number"] == "SIM0906032  0010"
    assert [c.code for c in kwp.read_dtcs(ch)] == [16684]
    before = list(sim.sent)
    for payload in (b"\x14\xff\x00", b"\x27\x01", b"\x3b\x01\x00", b"\x10\x85"):
        with pytest.raises(WriteBlocked):
            ch.request(payload)
    with pytest.raises(WriteBlocked):
        ch.request_uds(b"\x22\xf1\x87", grant=object())
    assert sim.sent == before


def test_a_session_is_started_when_the_module_wants_one():
    sim = SimElm327([kwp_engine(needs_session=True)])
    ch = KwpIsoTp(Elm327Link(sim), Target(0x7E0, 0x7E8))
    assert kwp.with_session(ch, kwp.identify)["component"] == "SIM ENGINE KWP"
    assert "1089" in sim.sent


def test_module_commands_take_kwp_tx(car, capsys):
    assert cli.main(["module-dtc", "--kwp-tx", "7E0"]) == 0
    assert "kwp 7E0/7E8: 1 code(s)" in capsys.readouterr().out
    assert cli.main(["blocks", "--kwp-tx", "7E0", "1"]) == 0
    assert "kwp 7E0/7E8 group 001:" in capsys.readouterr().out
    assert cli.main(["module-functions", "--kwp-tx", "7E0"]) == 0
    assert "kwp 7E0/7E8: 01 18" in capsys.readouterr().out
    assert cli.main(["module-functions"]) == 2


def test_probe_finds_kwp_on_isotp_and_saves(car, capsys, tmp_path):
    assert cli.main(["probe", "--tx", "7E0", "--save"]) == 0
    out = capsys.readouterr().out
    assert "UDS 22 F187" in out and "refused" in out
    assert "Answers: something on ISO-TP (UDS reads refused); KWP2000 on ISO-TP (module-dtc, blocks: --kwp-tx 7E0)" in out
    (snap,) = (tmp_path / "snapshots").glob("*-probe.json")
    rows = json.loads(snap.read_text())["rows"]
    assert any(r["request"].startswith("KWP2000") and r["outcome"] == "answered" for r in rows)


def test_probe_of_a_uds_module_and_a_tp20_address(monkeypatch, tmp_path, capsys):
    s = SimElm327([UdsModule(0x7E0, 0x7E8, obd=True, dids={0xF187: b"SIM-PART"})],
                  [Tp20Module(0x01, 0x740, ident=IDENT)])
    monkeypatch.setattr(cli, "open_serial", lambda port, baud: s)
    monkeypatch.setenv("OBD2TOOL_PORT", "/dev/sim")
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    assert cli.main(["probe", "--tx", "7E0", "--tp20", "01"]) == 0
    out = capsys.readouterr().out
    assert "SIM-PART" in out and "TP2.0 01 KWP2000 1A 9B" in out
    assert "Answers: UDS on ISO-TP; TP2.0 at 01" in out


def test_probe_of_nothing(monkeypatch, tmp_path, capsys):
    s = SimElm327([UdsModule(0x7E1, 0x7E9, obd=True)])
    monkeypatch.setattr(cli, "open_serial", lambda port, baud: s)
    monkeypatch.setenv("OBD2TOOL_PORT", "/dev/sim")
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    assert cli.main(["probe", "--tx", "7E0", "--tp20", "01"]) == 0
    out = capsys.readouterr().out
    assert "Answers: none" in out
    assert [w for w in ("40 ms", "100 ms", "250 ms") if f"TP2.0 01 channel setup, {w} window" in out] == ["40 ms", "100 ms", "250 ms"]
    assert out.count("channel setup, 40 ms window") == 2


def test_probe_stops_trying_once_the_setup_answers(monkeypatch, tmp_path, capsys):
    s = SimElm327([], [Tp20Module(0x01, 0x740, ident=IDENT)])
    monkeypatch.setattr(cli, "open_serial", lambda port, baud: s)
    monkeypatch.setenv("OBD2TOOL_PORT", "/dev/sim")
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    assert cli.main(["probe", "--tx", "7E0", "--tp20", "01"]) == 0
    out = capsys.readouterr().out
    assert out.count("channel setup") == 1 and "TP2.0 01 channel setup, 40 ms window   answered" in out
