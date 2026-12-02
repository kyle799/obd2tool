import json

from obd2tool import obd
from obd2tool.elm327 import Elm327Link
from obd2tool.transport.fake import FakeElm327
from obd2tool.transport.recorder import REDACTED_VIN, RecordingTransport, redact_vin_lines

# A made-up VIN, "SAMPLEVIN12345678", in three CAN frames (not from any vehicle).
SAMPLE = ["7E8 10 14 49 02 01 53 41 4D", "7E8 21 50 4C 45 56 49 4E 31", "7E8 22 32 33 34 35 36 37 38"]
SAMPLE_HEX = "53 41 4D 50 4C 45 56 49 4E"


def _session(vin_lines):
    ok = [{"cmd": c, "lines": ["OK"]} for c in ("ATE0", "ATL0", "ATS1", "ATH1", "ATSP0")]
    return FakeElm327([{"cmd": "ATZ", "lines": ["ELM327 v1.5"]}, *ok,
                       {"cmd": "0100", "lines": ["SEARCHING...", "7E8 06 41 00 00 00 00 00 00 00"]},
                       {"cmd": "ATDPN", "lines": ["A6"]}, {"cmd": "0902", "lines": vin_lines}])


def test_redaction_keeps_headers_and_iso_tp_bytes():
    out = redact_vin_lines(SAMPLE)
    assert [ln.split()[:2] for ln in out] == [ln.split()[:2] for ln in SAMPLE]
    assert out[0].startswith("7E8 10 14 49 02 01")
    assert obd.read_vin(Elm327Link(_session(out))) == {0x7E8: REDACTED_VIN.decode()}


def test_redaction_in_a_single_frame_leaves_padding():
    # A short (non-standard) answer: the padding after the declared length stays as it was.
    out = redact_vin_lines(["7E9 06 49 02 01 41 42 43 AA"])
    assert out == ["7E9 06 49 02 01 52 45 44 AA"]


def test_recorded_session_replays_with_redacted_vin(tmp_path):
    rec = RecordingTransport(_session(SAMPLE))
    assert obd.read_vin(Elm327Link(rec)) == {0x7E8: "SAMPLEVIN12345678"}
    path = tmp_path / "session.json"
    rec.save(path, "test")
    text = path.read_text()
    assert SAMPLE_HEX[:8] not in text and "SAMPLEVIN" not in text
    assert json.loads(text)["source"] == "recorded, VIN redacted"
    assert obd.read_vin(Elm327Link(FakeElm327.from_file(path))) == {0x7E8: REDACTED_VIN.decode()}


def test_uds_vin_answer_is_redacted(tmp_path):
    import json

    from obd2tool import uds
    from obd2tool.elm327 import Elm327Link
    from obd2tool.link import Target
    from obd2tool.sim import SimElm327, UdsModule
    from obd2tool.transport.fake import FakeElm327
    from obd2tool.transport.recorder import RecordingTransport

    fake_vin = b"1SIMULATEDVIN0042"
    rec = RecordingTransport(SimElm327([UdsModule(0x7E0, 0x7E8, obd=True, dids={0xF190: fake_vin})]))
    link = Elm327Link(rec)
    assert uds.read_did(link, Target(0x7E0, 0x7E8), 0xF190) == fake_vin
    out = tmp_path / "rec.json"
    rec.save(out, "uds vin")
    text = out.read_text()
    vin_hex = " ".join(f"{b:02X}" for b in fake_vin[:6])
    assert vin_hex not in text
    replay = Elm327Link(FakeElm327(json.loads(text)["exchanges"]))
    assert uds.read_did(replay, Target(0x7E0, 0x7E8), 0xF190) == b"REDACTED000000000"
