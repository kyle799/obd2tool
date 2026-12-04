"""The read-only guard (ADR-0002). Each refused request must never reach the adapter."""

import pytest

from pathlib import Path

from obd2tool import safety
from obd2tool.elm327 import Elm327Link
from obd2tool.errors import WriteBlocked


@pytest.mark.parametrize("service", [0x04, 0x08, 0x10, 0x11, 0x14, 0x27, 0x2E, 0x2F, 0x31, 0x34, 0x3B, 0x85])
def test_write_services_refused_and_never_sent(link, fake, service):
    before = list(fake.sent)
    with pytest.raises(WriteBlocked):
        link.query(service)
    assert fake.sent == before


def test_clear_dtcs_message_says_why(link):
    with pytest.raises(WriteBlocked, match="clears DTCs"):
        link.query(0x04)


@pytest.mark.parametrize("service", sorted(safety.READ_ONLY_SERVICES))
def test_read_services_allowed(service):
    safety.check_obd_request(service)


@pytest.mark.parametrize("cmd", ["ATPP 0C SV 23", "AT@3 X", "ATSP6", "ATSP00", "ATCSM0", "ATM1", "STSBR 115200",
                                 "ATBRD 08", "ATSH7E", "ATSH 7E0 1", "ATCRA7E", "ATFCSD 10 00 00",
                                 "ATFCSD 30", "ATFCSM2", "ATPB C0 01", "ATCEA 04", "ATCFC0", "ATD", "ATSTFFF"])
def test_adapter_writes_and_unknown_commands_refused(link, fake, cmd):
    before = list(fake.sent)
    with pytest.raises(WriteBlocked):
        link.at(cmd)
    assert fake.sent == before


def test_read_only_lists_are_disjoint():
    assert not set(safety.READ_ONLY_SERVICES) & set(safety.KNOWN_WRITES)


def test_only_read_services_were_sent_during_a_full_session(link, fake, catalog):
    from obd2tool import obd

    obd.monitor_status(link)
    for s in (0x03, 0x07, 0x0A):
        obd.read_dtcs(link, s)
    obd.freeze_frame(link, catalog)
    obd.read_vin(link)
    for cmd in fake.sent:
        if not cmd.startswith("AT"):
            assert int(cmd[:2], 16) in safety.READ_ONLY_SERVICES, cmd


@pytest.mark.parametrize("cmd", ["ATSH7E0", "AT SH 18 DA 10 F1", "ATCRA7E8", "ATCRA 7XX", "ATCRA18DAF1XX", "ATCRA",
                                 "ATFCSH7E0", "ATFCSD300000", "ATFCSM1", "ATFCSM0", "ATST19", "ATCAF0", "ATM0", "ATV1", "ATV0"])
def test_addressing_commands_allowed(cmd):
    safety.check_at_command(cmd)


@pytest.mark.parametrize("payload", ["1002", "1060", "10", "1101", "14FFFFFF", "2701", "2EF19000", "2F010103", "3101FF00",
                                     "3400", "3500", "3600", "3D00", "8502", "2803", "1955", "3E01", "19", ""])
def test_uds_writes_refused_and_never_sent(payload):
    from obd2tool.link import Target
    from obd2tool.sim import SimElm327, UdsModule

    sim = SimElm327([UdsModule(0x7E0, 0x7E8, obd=True)])
    link = Elm327Link(sim)
    before = list(sim.sent)
    with pytest.raises(WriteBlocked):
        link.uds(Target(0x7E0, 0x7E8), bytes.fromhex(payload))
    assert sim.sent == before


@pytest.mark.parametrize("payload", ["2201F190", "1902FF", "190A", "3E00", "3E80", "190106"])
def test_uds_reads_allowed(payload):
    safety.check_uds_request(bytes.fromhex(payload))


@pytest.mark.parametrize("payload", ["1085", "1086", "10", "108900", "14FF00", "2701", "3B0100", "2E0100", "3101", "31B80001", "3000", "3400", ""])
def test_kwp_writes_refused(payload):
    with pytest.raises(WriteBlocked):
        safety.check_kwp_request(bytes.fromhex(payload))


def test_kwp_write_refused_before_any_tp20_frame():
    from obd2tool.sim import SimElm327, Tp20Module
    from obd2tool.tp20 import Tp20

    sim = SimElm327(tp20=[Tp20Module(0x01, 0x740)])
    link = Elm327Link(sim)
    with Tp20(link, 0x01) as ch:
        before = list(sim.sent)
        with pytest.raises(WriteBlocked):
            ch.request(b"\x3b\x01\x00")
        assert sim.sent == before


@pytest.mark.parametrize("send_id,frame", [(0x200, "01C000100003"), (0x200, "01D000100003"), (0x740, "C0"),
                                           (0x740, "4000"), (0x740, "A4"), (0x740, "000102030405060708")])
def test_tp20_frame_guard(send_id, frame):
    from obd2tool.tp20 import check_frame

    with pytest.raises(WriteBlocked):
        check_frame(bytes.fromhex(frame), send_id)


def test_raw_frames_only_used_by_tp20():
    import obd2tool

    root = Path(obd2tool.__file__).parent
    users = sorted(p.name for p in root.rglob("*.py") if "_raw_frames(" in p.read_text())
    assert users == ["canlink.py", "elm327.py", "tp20.py"]   # canlink: the raw CAN link's version (ADR-0028)


def test_only_the_can_link_sends_on_a_bus():
    """ADR-0028, ADR-0029: canlink.py (under ObdLink's guard) is the one place that puts a frame on a
    CAN bus. The capture and bus-message code never sends."""
    import obd2tool

    root = Path(obd2tool.__file__).parent
    senders = sorted(p.name for p in root.rglob("*.py") if "bus.send(" in p.read_text())
    assert senders == ["canlink.py"]
