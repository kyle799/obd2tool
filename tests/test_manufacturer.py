"""Manufacturer reads (ADR-0008) against the simulator (sim.py): UDS on 11 and 29-bit ids, VW TP2.0 with
KWP2000, discovery and the CLI. Every value is made up."""

import json
import time

import pytest

from obd2tool import cli, discovery, kwp, safety, sim, uds
from obd2tool.errors import WriteBlocked
from obd2tool.elm327 import Elm327Link
from obd2tool.isotp import Frame
from obd2tool.link import Target
from obd2tool.tp20 import Tp20, UdsOverTp20, split

ENGINE = sim.UdsModule(0x7E0, 0x7E8, obd=True, dids={
    0xF187: b"SIM0001234ABC", 0xF189: b"0001", 0xF18C: b"SN12345678\x00\x00",
    0xF190: b"REDACTED000000000", 0xF197: b"SIMENGINE   ", 0xF191: b"\x01\x02\x03"},
    dtcs=[(bytes.fromhex("013300"), 0x2F), (bytes.fromhex("C10087"), 0x08), (bytes.fromhex("012300"), 0x00)])
GATEWAY = sim.UdsModule(0x710, 0x77A, dids={0xF187: b"SIMGW0001"})
BODY29 = sim.UdsModule(0x18DA40F1, 0x18DAF140, dids={0xF187: b"SIM29BODY"})
LONG_IDENT = b"SIM906032AB     " + bytes(range(10)) + b"SIM MOTRONIC ME7   "
TP_ENGINE = sim.Tp20Module(0x01, 0x740, ident=LONG_IDENT, dtcs=[(532, 0x23), (16684, 0x35)],
                           blocks={0x01: bytes.fromhex("01C8640732FF")}, block_size=2)
TP_LOCKED = sim.Tp20Module(0x17, 0x741, ident=b"X" * 30, needs_session=True)


def make():
    s = sim.SimElm327([ENGINE, GATEWAY, BODY29], [TP_ENGINE, TP_LOCKED])
    return s, Elm327Link(s)


def test_read_did_and_text():
    _, link = make()
    t = Target(0x7E0, 0x7E8)
    assert uds.text(uds.read_did(link, t, 0xF187)) == "SIM0001234ABC"
    assert uds.text(uds.read_did(link, t, 0xF191)) == "01 02 03"
    with pytest.raises(uds.NegativeResponse, match="requestOutOfRange"):
        uds.read_did(link, t, 0xF1A0)


def test_multi_frame_answer_and_flow_control_settings():
    s, link = make()
    assert uds.text(uds.read_did(link, Target(0x7E0, 0x7E8), 0xF190)) == "REDACTED000000000"
    assert {"ATSH7E0", "ATCRA7E8", "ATFCSH7E0", "ATFCSD300000", "ATFCSM1", "ATCAF1"} <= set(s.sent)


def test_settings_sent_once_and_reset_for_obd():
    s, link = make()
    t = Target(0x7E0, 0x7E8)
    uds.read_did(link, t, 0xF187)
    uds.read_did(link, t, 0xF189)
    assert s.sent.count("ATSH7E0") == 1
    link.query(0x01, b"\x00")
    assert s.sent[-2:] != [] and "ATSH7DF" in s.sent and s.sent.index("ATCRA") > s.sent.index("ATSH7E0")


def test_read_dtcs_decodes_codes_and_status():
    _, link = make()
    codes = uds.read_dtcs(link, Target(0x7E0, 0x7E8))
    assert [c.code for c in codes] == ["P0133-00", "U0100-87"]
    assert codes[0].flags() == ["test_failed", "test_failed_this_cycle", "pending", "confirmed", "failed_since_clear"]


def test_target_from_tx():
    assert Target.from_tx(0x7E1) == Target(0x7E1, 0x7E9)
    assert Target.from_tx(0x18DA10F1) == Target(0x18DA10F1, 0x18DAF110)
    assert str(Target(0x710, 0x77A)) == "710/77A"


def test_scan_uds11_finds_non_obd_pairs():
    _, link = make()
    assert discovery.scan_uds11(link) == [Target(0x7E0, 0x7E8)]
    assert discovery.scan_uds11(link, range(0x700, 0x800)) == [Target(0x710, 0x77A), Target(0x7E0, 0x7E8)]


def test_scan_uds29():
    _, link = make()
    assert discovery.scan_uds29(link, range(0x30, 0x50)) == [Target(0x18DA40F1, 0x18DAF140)]


def test_tp20_split():
    assert split(b"\x1a\x9b", 15) == [bytes.fromhex("1000021a9b")]
    frames = split(bytes(20), 2)
    assert [f[0] >> 4 for f in frames] == [0x2, 0x0, 0x2, 0x1] and len(frames[0]) == 8


def test_tp20_identify_with_blocks_and_acks():
    s, link = make()
    with Tp20(link, 0x01) as ch:
        assert ch.channel.tx == 0x740 and ch.channel.block_size == 2
        ident = kwp.identify(ch)
        assert ident["part_number"] == "SIM906032AB" and ident["component"] == "SIM MOTRONIC ME7"
        assert ident["unnamed_16_25"] == "00 01 02 03 04 05 06 07 08 09"
        assert [c.text() for c in kwp.read_dtcs(ch)] == ["00532 (0x0214) status 0x23",
                                                         "16684 (0x412C) status 0x35"]
        assert kwp.read_block(ch, 1) == [(0x01, 0xC8, 0x64), (0x07, 0x32, 0xFF)]
    assert "ATCAF0" in s.sent and "ATSH200" in s.sent and "ATCRA201" in s.sent and s.sent[-1] == "A8"


def test_tp20_module_needing_a_session_is_reported_not_unlocked():
    s, link = make()
    with Tp20(link, 0x17) as ch:
        with pytest.raises(kwp.KwpNegative, match="0x80"):
            kwp.identify(ch)
    assert not any("1089" in c for c in s.sent)  # no diagnostic session was started


def test_scan_tp20():
    _, link = make()
    found = discovery.scan_tp20(link, range(0x01, 0x20))
    assert [m.address for m in found] == ["tp20 01", "tp20 17"]
    assert found[0].ident["part_number"] == "SIM906032AB"
    # 0x17 refuses 1A 9B until a session is started; discovery starts one (10 89, ADR-0010) and retries.
    assert found[1].error is None and found[1].ident["part_number"] == "X" * 16


def test_obd_after_tp20_restores_formatting():
    s, link = make()
    with Tp20(link, 0x01) as ch:
        kwp.identify(ch)
    link.query(0x01, b"\x00")
    assert s.sent[s.sent.index("ATCAF0"):].count("ATCAF1") == 1


@pytest.fixture
def sim_session(monkeypatch):
    s, _ = make()
    monkeypatch.setattr(cli, "open_serial", lambda port, baud: sim.SimElm327([ENGINE, GATEWAY, BODY29],
                                                                            [TP_ENGINE, TP_LOCKED]))
    monkeypatch.setenv("OBD2TOOL_PORT", "/dev/sim")
    return s


def test_cli_modules_default_and_save(sim_session, capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    assert cli.main(["modules", "--uds11", "700-7FF", "--tp20", "01-1F", "--save"]) == 0
    out = capsys.readouterr()
    assert "7E0/7E8" in out.out and "710/77A" in out.out and "tp20 01" in out.out
    assert "SIM0001234ABC" in out.out and "REDACTED" not in out.out and "(present, not shown)" in out.out
    [snap] = (tmp_path / "snapshots").glob("*-modules.json")
    doc = json.loads(snap.read_text())
    assert doc["kind"] == "module-scan" and {m["id"] for m in doc["modules"]} >= {"710/77A", "tp20 17"}


def test_cli_module_dtc_and_did(sim_session, capsys):
    assert cli.main(["module-dtc", "--tx", "7E0"]) == 0
    assert "P0133-00" in capsys.readouterr().out
    assert cli.main(["module-dtc", "--tp20", "01"]) == 0
    assert "16684" in capsys.readouterr().out
    assert cli.main(["did", "--tx", "710", "--rx", "77A", "spare_part_number", "F18C"]) == 0
    out = capsys.readouterr().out
    assert "SIMGW0001" in out and "F18C  refused" in out


def test_compare_module_scans(tmp_path, capsys):
    from obd2tool import snapshots

    a = {"kind": "module-scan", "modules": [{"id": "7E0/7E8", "kind": "uds", "software_version": "0001",
                                              "vin": "REDACTED000000000"}]}
    b = {"kind": "module-scan", "modules": [{"id": "7E0/7E8", "kind": "uds", "software_version": "0002",
                                              "vin": "OTHER"}]}
    lines = snapshots.compare(a, b)
    assert "7E0/7E8: software_version '0001' -> '0002'" in lines and "7E0/7E8: VIN changed (values not shown)" in lines


def test_scan_with_an_answer_id_offset():
    body = sim.UdsModule(0x742, 0x4C2, dids={0xF187: b"SIMOFFSET"})
    link = Elm327Link(sim.SimElm327([ENGINE, body]))
    assert discovery.scan_uds11(link, range(0x740, 0x748)) == []            # 0x4C2 is outside 7XX
    found = discovery.scan_uds11(link, range(0x740, 0x748), rx_offset=-0x280)
    assert found == [Target(0x742, 0x4C2)]
    assert uds.text(uds.read_did(link, found[0], 0xF187)) == "SIMOFFSET"
    assert discovery.scan_uds11(link, range(0x100, 0x104), rx_offset=-0x280) == []   # would be below 0


class ScriptedLink:
    """Answers raw frames from a script, as the Q7 did on 2026-12-03 (recording q7-tp20-scan5)."""

    def __init__(self, script):
        self.script = list(script)
        self.sent = []

    def _raw_frames(self, send_id, rx_filter, frame, timeout_ms):
        self.sent.append((frame.hex(" ").upper(), timeout_ms))
        lines = self.script.pop(0) if self.script else []
        return [Frame(int(ln[:3], 16), bytes.fromhex(ln[4:])) for ln in lines]


Q7_ESP_IDENT = [
    ["203 00 D0 00 03 90 07 01"],
    ["300 A1 0F 8A FF 4A FF"],
    ["300 B1", "300 10 80 03 7F 1A 78"],                 # ACK, then "response pending"
    ["300 21 80 24 5A 9B 34 4C 30", "300 22 39 31 30 35 31 37 42", "300 23 20 20 30 30 31 30 03",
     "300 24 01 84 11 00 00 0E 2C", "300 25 7A B6 45 53 50 20 41", "300 16 4C 4C 52"],  # all in our ACK's answer
    [], [],
]


def test_tp20_frames_after_a_pending_answer_are_kept():
    link = ScriptedLink(Q7_ESP_IDENT)
    with Tp20(link, 0x03) as ch:
        assert ch.timeout_ms == 70  # T1 0x8A = 100 ms
        answer = ch.request(bytes.fromhex("1A9B"))
    assert answer[:2] == bytes.fromhex("5A9B") and b"ESP ALLR" in answer
    assert [f for f, _ in link.sent][3:5] == ["B1", "B7"]


def test_tp20_repeated_last_frame_is_acked_again():
    script = [["203 00 D0 00 03 90 07 01"], ["300 A1 0F 8A FF 4A FF"],
              ["300 B1", "300 10 00 03 5A 9B 41"],
              ["300 10 00 03 5A 9B 41"],                  # our ACK was late: the module repeats its frame
              ["300 B2", "300 11 00 03 5A 9B 42"], [], [], []]
    link = ScriptedLink(script)
    with Tp20(link, 0x03) as ch:
        assert ch.request(bytes.fromhex("1A9B")) == bytes.fromhex("5A9B41")
        assert ch.request(bytes.fromhex("1A9B")) == bytes.fromhex("5A9B42")
    assert [f for f, _ in link.sent][2:] == ["10 00 02 1A 9B", "B1", "11 00 02 1A 9B", "B1", "B2", "A8"]


TP_UDS = sim.Tp20Module(0x22, 0x742, uds_dids={0xF187: b"4L0907163B ", 0xF197: b"SIM AWD"},
                        uds_dtcs=[(bytes.fromhex("C10000"), 0x09), (bytes.fromhex("C15201"), 0x50),
                                  (bytes.fromhex("C15301"), 0x20)])


def make_uds_tp20():
    s = sim.SimElm327(tp20=[TP_UDS])
    return s, Elm327Link(s)


def test_scan_tp20_falls_back_to_uds_inside_the_channel():
    s, link = make_uds_tp20()
    found = discovery.scan_tp20(link, range(0x20, 0x24))
    assert [(m.address, m.kind) for m in found] == [("tp20 22", "tp20-uds")]
    assert found[0].ident["spare_part_number"] == "4L0907163B" and found[0].error is None


def test_uds_over_tp20_refuses_changes_even_with_a_grant():
    s, link = make_uds_tp20()
    grant = safety.Grant("clear-codes", "x", time.time() + 60)
    with Tp20(link, 0x22) as ch:
        with pytest.raises(WriteBlocked):
            UdsOverTp20(ch).uds(None, b"\x14\xff\xff\xff", grant=grant)
        with pytest.raises(WriteBlocked):
            ch.request_uds(b"\x2e\x06\x00\x01")
        assert uds.read_did(UdsOverTp20(ch), None, 0xF197) == b"SIM AWD"


def test_module_dtc_and_did_tp20_read_uds(monkeypatch, capsys):
    monkeypatch.setattr(cli, "open_serial", lambda port, baud: sim.SimElm327(tp20=[TP_UDS]))
    monkeypatch.setenv("OBD2TOOL_PORT", "/dev/sim")
    assert cli.main(["module-dtc", "--tp20", "22"]) == 0
    out = capsys.readouterr().out
    assert "3 code(s) reported, 2 with a failure bit, 1 confirmed" in out and "U0100-00" in out
    assert "U0153-01" in out and "U0152-01" not in out and "1 with only" in out
    assert out.index("U0100-00") < out.index("U0153-01")  # confirmed first
    assert cli.main(["module-dtc", "--tp20", "22", "--all"]) == 0
    assert "U0152-01" in capsys.readouterr().out
    assert cli.main(["did", "--tp20", "22", "F197", "F190"]) == 0
    out = capsys.readouterr().out
    assert "SIM AWD" in out and "F190" in out and "refused" in out
