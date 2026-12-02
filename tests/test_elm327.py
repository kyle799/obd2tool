import pytest

from obd2tool.elm327 import Elm327Link, check_lines, parse_frame
from obd2tool.errors import LinkError, NotSupportedYet
from obd2tool.transport.fake import FakeElm327


def test_parse_11_bit():
    f = parse_frame("7E8 06 41 00 BE 3F A8 13")
    assert f.can_id == 0x7E8 and f.data == bytes.fromhex("064100BE3FA813")


def test_parse_29_bit():
    f = parse_frame("18 DA F1 10 03 41 0D 32")
    assert f.can_id == 0x18DAF110 and f.data == bytes.fromhex("03410D32")


def test_parse_garbage_raises():
    with pytest.raises(LinkError):
        parse_frame("ELM327 v1.5")


def test_no_data_is_empty_and_searching_skipped():
    assert check_lines(["SEARCHING...", "NO DATA"]) == []


@pytest.mark.parametrize("line", ["CAN ERROR", "BUFFER FULL", "?", "UNABLE TO CONNECT", "BUS INIT: ...ERROR"])
def test_error_lines_raise(line):
    with pytest.raises(LinkError):
        check_lines([line])


def test_init_and_describe(link, fake):
    assert fake.sent[:7] == ["ATZ", "ATE0", "ATL0", "ATS1", "ATH1", "ATM0", "ATSP0"]
    d = link.describe()
    assert d["adapter"] == "ELM327 v1.5"
    assert d["protocol"].startswith("6: ISO 15765-4 CAN (11 bit")
    assert d["voltage"] == "12.6V"
    assert d["memory"].startswith("off")


def _session(dpn: str) -> FakeElm327:
    ok = [{"cmd": c, "lines": ["OK"]} for c in ("ATE0", "ATL0", "ATS1", "ATH1", "ATSP0")]
    return FakeElm327([{"cmd": "ATZ", "lines": ["ELM327 v1.5"]}, *ok,
                       {"cmd": "0100", "lines": ["SEARCHING...", "48 6B 10 41 00 BE 3F A8 13 C4"]},
                       {"cmd": "ATDPN", "lines": [dpn]}])


def test_non_can_protocol_not_supported_yet():
    with pytest.raises(NotSupportedYet, match="ISO 9141-2"):
        Elm327Link(_session("A3")).query(0x01, b"\x0c")


def test_unable_to_connect_hints_ignition():
    fake = _session("A6")
    fake._answers["0100"] = [["SEARCHING...", "UNABLE TO CONNECT"]]
    with pytest.raises(LinkError, match="ignition"):
        Elm327Link(fake).query(0x01, b"\x0c")
