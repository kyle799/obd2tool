"""Volvo's 29-bit addressing on a car whose OBD-II runs on 11-bit ids (ADR-0050), against the simulator.
Every value is made up; the id pattern is from public sources, unverified on a car."""

import pytest

from obd2tool import cli, discovery, obd, safety, sim, uds
from obd2tool.elm327 import Elm327Link
from obd2tool.errors import LinkError, WriteBlocked
from obd2tool.link import Target

ENGINE_OBD = sim.UdsModule(0x7E0, 0x7E8, obd=True, dids={0xF187: b"SIM-OBD"})
VOLVO_ENGINE = sim.UdsModule(0x1DD01630, 0x1EC60E80, dids={0xF187: b"SIM-VOLVO-1630"},
                             dtcs=[(bytes.fromhex("030000"), 0x2F)])
VOLVO_CEM = sim.UdsModule(0x1DD01A01, 0x1F402E80, dids={0xF187: b"SIM-VOLVO-1A01"})


def make(protocol="6", memory=True):
    s = sim.SimElm327([ENGINE_OBD, VOLVO_ENGINE, VOLVO_CEM], protocol=protocol)
    if not memory:
        real = s._at
        s._at = lambda body: ["?"] if body == "M0" else real(body)
    return s, Elm327Link(s)


def test_volvo_target_pattern():
    assert Target.volvo(0x1630) == Target(0x1DD01630, 0x1EC60E80)
    assert Target.volvo(0x1A01) == Target(0x1DD01A01, 0x1F402E80)
    assert Target.from_tx(0x1DD01630) == Target.volvo(0x1630)
    assert Target.from_tx(0x18DA10F1) == Target(0x18DA10F1, 0x18DAF110)   # normal fixed addressing unchanged
    with pytest.raises(ValueError):
        Target.volvo(0x2000)


@pytest.mark.parametrize("cmd", ["ATCP1D", "ATCP18", "ATCP00", "ATSHD01630", "ATTP6", "ATTP7", "ATTP8", "ATTP9"])
def test_volvo_adapter_commands_allowed(cmd):
    safety.check_at_command(cmd)


@pytest.mark.parametrize("cmd", ["ATCP20", "ATCP1", "ATTP1", "ATTP5", "ATTPA", "ATTPA7", "ATSP7", "ATSHD0163"])
def test_other_protocol_and_priority_commands_refused(cmd):
    with pytest.raises(WriteBlocked):
        safety.check_at_command(cmd)


def test_29bit_read_switches_protocol_and_back_for_obd():
    s, link = make()
    assert link.query(0x01, b"\x00")                      # the search finds protocol 6
    assert uds.text(uds.read_did(link, Target.volvo(0x1630), 0xF187)) == "SIM-VOLVO-1630"
    assert ["ATTP7", "ATCP1D", "ATSHD01630", "ATCRA1EC60E80", "ATFCSH1DD01630"] == \
        [c for c in s.sent if c.startswith(("ATTP", "ATCP", "ATSH", "ATCRA1", "ATFCSH"))][:5]
    assert link.protocol == "7" and link.obd_protocol == "6"
    assert link.query(0x01, b"\x00")                      # OBD-II answers again on 11-bit ids
    assert link.protocol == "6" and s.sent.index("ATTP6") < s.sent.index("ATSH7DF")
    assert uds.text(uds.read_did(link, Target(0x7E0, 0x7E8), 0xF187)) == "SIM-OBD"


def test_settings_sent_once_per_module():
    s, link = make()
    t = Target.volvo(0x1630)
    uds.read_did(link, t, 0xF187)
    uds.read_dtcs(link, t)
    assert s.sent.count("ATTP7") == 1 and s.sent.count("ATSHD01630") == 1


def test_no_switch_when_the_adapter_refused_memory_off():
    s, link = make(memory=False)
    with pytest.raises(LinkError, match="ATM0"):
        uds.read_did(link, Target.volvo(0x1630), 0xF187)
    assert not any(c.startswith("ATTP") for c in s.sent)


def test_29bit_car_needs_no_switch():
    m = sim.UdsModule(0x18DA10F1, 0x18DAF110, obd=True, dids={0xF187: b"SIM29"})
    s = sim.SimElm327([m], protocol="7")
    link = Elm327Link(s)
    assert link.query(0x01, b"\x00")
    assert uds.text(uds.read_did(link, Target.from_tx(0x18DA10F1), 0xF187)) == "SIM29"
    assert link.query(0x01, b"\x00")
    assert not any(c.startswith("ATTP") for c in s.sent)
    assert "ATCP18" in s.sent and "ATSHDA10F1" in s.sent and "ATSHDB33F1" in s.sent


def test_volvo_dtcs():
    _, link = make()
    assert [c.code for c in uds.read_dtcs(link, Target.volvo(0x1630))] == ["P0300-00"]


def test_scan_volvo():
    _, link = make()
    assert discovery.scan_volvo(link, range(0x1620, 0x1640)) == [Target.volvo(0x1630)]
    assert discovery.scan_volvo(link) == [Target.volvo(0x1630), Target.volvo(0x1A01)]


def test_modules_volvo_cli(capsys):
    assert cli.main(["--sim", "modules", "--volvo", "1630,1A00-1A02"]) == 0
    out = capsys.readouterr().out
    assert "Volvo, 29-bit, module numbers 1630,1A00-1A02" in out
    assert "1DD01630/1EC60E80" in out and "SIM-VOLVO-ENGINE-01" in out


def test_did_and_module_dtc_take_a_volvo_request_id(capsys):
    assert cli.main(["--sim", "did", "--tx", "1DD01630", "F187"]) == 0
    assert "SIM-VOLVO-ENGINE-01" in capsys.readouterr().out
    assert cli.main(["--sim", "module-dtc", "--tx", "1DD01630"]) == 0
    assert "P0300" in capsys.readouterr().out
