"""`send` and the `raw` approval (ADR-0031): the owner sends any request; the guard prevents accidents
(nothing unapproved, nothing while moving, everything shown and logged), it does not limit the owner."""

import json

import pytest

from obd2tool import approvals, cli, safety
from obd2tool.errors import WriteBlocked

FAR = 4102444800.0


def raw(capability="raw", expires=FAR):
    return safety.Grant(capability, "v", expires)


@pytest.mark.parametrize("protocol, payload", [
    ("uds", "2701"), ("uds", "2702AABBCCDD"), ("uds", "1101"), ("uds", "2803"), ("uds", "8502"),
    ("uds", "3101FF00"), ("uds", "3101E200"), ("uds", "34004411000010000000"), ("uds", "3601AABB"), ("uds", "37"),
    ("uds", "2EF19041"), ("uds", "1002"), ("uds", "3D14"), ("uds", "AA"),
    ("kwp", "3B9A0102"), ("kwp", "2703"), ("kwp", "1085"), ("kwp", "31B90001"),
    ("obd", "08"), ("obd", "04"),
])
def test_raw_grant_covers_any_request(protocol, payload):
    p = bytes.fromhex(payload)
    check = {"uds": lambda g: safety.check_uds_request(p, g), "kwp": lambda g: safety.check_kwp_request(p, g),
             "obd": lambda g: safety.check_obd_request(p[0], p[1:], g)}[protocol]
    if safety.describe(protocol, p).startswith("CHANGE"):
        with pytest.raises(WriteBlocked):
            check(None)                                 # without an approval: refused
        with pytest.raises(WriteBlocked):
            check(raw(expires=1.0))                     # expired: refused
        with pytest.raises(WriteBlocked):
            check(raw("coding"))                        # another capability's grant: only its own requests
    check(raw())


def test_raw_grant_covers_adapter_commands_but_not_an_empty_request():
    with pytest.raises(WriteBlocked):
        safety.check_uds_request(b"", raw())
    for g in (None, raw("coding"), raw(expires=1.0)):
        with pytest.raises(WriteBlocked):
            safety.check_at_command("ATPP 0C SV 08", g)
    safety.check_at_command("ATPP 0C SV 08", raw())
    assert safety.describe("at", b"ATPP0CSV08").startswith("CHANGE: adapter setting")
    assert safety.describe("at", b"ATRV").startswith("read")


def test_send_at(data, monkeypatch, capsys):
    asked = answer(monkeypatch, "n")
    assert cli.main(["--sim", "send", "--at", "ATRV", "@1"]) == 0
    out = capsys.readouterr().out
    assert asked == [] and "< 12.4V" in out and "< SIMULATED ADAPTER" in out
    assert cli.main(["--sim", "send", "--at", "ATPP 0C SV 08"]) == 2
    assert len(asked) == 1
    asked = answer(monkeypatch, "y")
    assert cli.main(["--sim", "send", "--at", "ATPP 0C SV 08"]) == 0
    assert "> ATPP 0C SV 08\n< OK" in capsys.readouterr().out
    assert log_records(data)[-1] == {**log_records(data)[-1], "sent": "ATPP 0C SV 08"}
    assert cli.main(["--sim", "--can", "sim", "send", "--at", "ATRV"]) == 2
    assert "raw CAN link has no adapter commands" in capsys.readouterr().err


def test_describe_names_reads_changes_and_programming():
    assert safety.describe("uds", bytes.fromhex("22F187")) == "read: ReadDataByIdentifier"
    assert safety.describe("uds", bytes.fromhex("2E060001")).startswith("CHANGE: writes a data identifier")
    assert "PROGRAMMING" in safety.describe("uds", bytes.fromhex("3601AA"))
    assert "PROGRAMMING" in safety.describe("uds", bytes.fromhex("3101FF00"))
    assert "PROGRAMMING" not in safety.describe("uds", bytes.fromhex("31010203"))
    assert safety.describe("obd", b"\x04").startswith("CHANGE: clears DTCs")
    assert safety.describe("kwp", bytes.fromhex("1A9B")) == "read: readEcuIdentification"
    assert safety.describe("uds", b"\xaa") == "CHANGE: service not known to this tool"


@pytest.fixture
def data(monkeypatch, tmp_path):
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    return tmp_path


def answer(monkeypatch, text):
    asked = []
    monkeypatch.setattr(approvals.Approvals.require, "__defaults__",
                        (lambda prompt: asked.append(prompt) or text, approvals.DEFAULT_HOURS, None))
    return asked


def log_records(data):
    [log] = (data / "sim" / "runs").glob("*-raw.jsonl")
    return [json.loads(line) for line in log.read_text().splitlines()]


def test_reads_go_without_an_approval(data, monkeypatch, capsys):
    asked = answer(monkeypatch, "n")
    assert cli.main(["--sim", "send", "--tx", "7E0", "22F187", "1003"]) == 0
    out = capsys.readouterr().out
    assert asked == [] and "< 62 F1 87" in out and "read: ReadDataByIdentifier" in out
    assert not (data / "sim" / "runs").exists()


def test_a_write_is_shown_approved_saved_sent_and_logged(data, monkeypatch, capsys):
    asked = answer(monkeypatch, "y")
    assert cli.main(["--sim", "send", "--tx", "7E0", "2E0602ABCD", "220602"]) == 0
    out = capsys.readouterr().out
    assert len(asked) == 1 and "'raw'" in asked[0]
    assert out.index("CHANGE: writes a data identifier") < out.index("before 0602: 00 10") < out.index("< 6E 06 02")
    assert "(to undo: send --tx 7E0 2E06020010)" in out and "< 62 06 02 AB CD" in out
    records = log_records(data)
    assert records[0]["requests"] == ["2E 06 02 AB CD", "22 06 02"]
    assert any(r.get("before") == {"0602": "00 10"} for r in records)
    assert any(r.get("sent") == "2E 06 02 AB CD" for r in records)


def test_negative_answers_are_decoded_and_programming_is_flagged(data, monkeypatch, capsys):
    answer(monkeypatch, "y")
    assert cli.main(["--sim", "send", "--tx", "7E0", "2E0601FF", "3401AA"]) == 0
    out = capsys.readouterr().out
    assert "0x33 securityAccessDenied" in out and "PROGRAMMING" in out


def test_refused_approval_or_a_moving_car_sends_nothing(data, monkeypatch, capsys):
    asked = answer(monkeypatch, "n")
    assert cli.main(["--sim", "send", "--tx", "7E0", "2E0602ABCD"]) == 2
    assert len(asked) == 1 and "< " not in capsys.readouterr().out
    monkeypatch.setattr("obd2tool.sim.UdsModule.speed", 30, raising=False)
    from obd2tool import sim
    real = sim.practice_car

    def moving():
        car = real()
        car.uds[0].speed = 30
        return car
    monkeypatch.setattr(sim, "practice_car", moving)
    asked = answer(monkeypatch, "y")
    assert cli.main(["--sim", "send", "--tx", "7E0", "2E0602ABCD"]) == 2
    assert asked == [] and "moving" in capsys.readouterr().err


def test_obd_broadcast_and_tp20(data, monkeypatch, capsys):
    answer(monkeypatch, "y")
    assert cli.main(["--sim", "send", "--obd", "04"]) == 0
    assert "< 7E8 44" in capsys.readouterr().out
    assert cli.main(["--sim", "send", "--tp20", "01", "1A9B"]) == 0
    assert "< 5A 9B" in capsys.readouterr().out
    assert cli.main(["--sim", "send", "--tp20", "01", "1400FF"]) == 0
    assert "CHANGE" in capsys.readouterr().out


def test_send_over_the_can_link(data, monkeypatch, capsys):
    answer(monkeypatch, "y")
    assert cli.main(["--sim", "--can", "sim", "send", "--tx", "7E0", "2E0600010203", "220600"]) == 0
    assert "< 62 06 00 01 02 03" in capsys.readouterr().out


def test_send_argument_errors(data, capsys):
    assert cli.main(["--sim", "send", "22F187"]) == 2
    assert "one of --tx" in capsys.readouterr().err
    assert cli.main(["--sim", "send", "--tx", "7E0", "ZZ"]) == 2
    assert "hex" in capsys.readouterr().err


def test_service_reset_with_a_value_of_your_own(data, monkeypatch, capsys):
    car = "audi-q7-2009"
    src = ["--source", "synthetic"]
    assert cli.main(["--sim", "profile", "add-module", car, "e", "Engine", "--tx", "7E0", *src]) == 0
    assert cli.main(["--sim", "profile", "add-service", car, "--tx", "7E0", "0602", "oil_life", *src]) == 0
    answer(monkeypatch, "y")
    capsys.readouterr()
    assert cli.main(["--sim", "service-reset", "--vehicle", car, "oil_life", "--value", "0050"]) == 0
    assert "read back: 80  OK" in capsys.readouterr().out
