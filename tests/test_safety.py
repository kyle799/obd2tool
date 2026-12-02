"""The read-only guard (ADR-0002). Each refused request must never reach the adapter."""

import pytest

from obd2tool import safety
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


@pytest.mark.parametrize("cmd", ["ATPP 0C SV 23", "AT@3 X", "ATSP6", "ATSH7E0", "ATMA", "ATCRA7E8", "STSBR 115200", "ATBRD 08"])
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
