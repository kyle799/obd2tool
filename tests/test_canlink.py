"""The raw CAN link (ADR-0028) against the simulator's bus: ISO-TP both ways, the guard, the CLI."""

import struct

import pytest

from obd2tool import canbus, cli, isotp, obd, sim, uds
from obd2tool.canbus import SimBus, SocketCanBus, matches
from obd2tool.canlink import CanLink
from obd2tool.errors import LinkError, WriteBlocked
from obd2tool.isotp import Frame
from obd2tool.link import Target
from obd2tool.pids import load_catalog

VIN = sim.PRACTICE_VIN


def car(**kw):
    c = sim.practice_car()
    bus = SimBus(c.uds, c, **kw)
    return c, bus, CanLink(bus, bits29=kw.get("bits29", False))


def test_isotp_encode_round_trips_through_reassemble():
    for n in (1, 7, 8, 13, 14, 200, 4095):
        payload = bytes(i & 0xFF for i in range(n))
        frames = [Frame(0x7E8, f) for f in isotp.encode(payload)]
        assert all(len(f.data) <= 8 for f in frames)
        assert isotp.complete(frames) and not (n > 7 and isotp.complete(frames[:-1]))
        assert isotp.reassemble(frames) == {0x7E8: payload}
    with pytest.raises(LinkError):
        isotp.encode(b"")
    with pytest.raises(LinkError):
        isotp.encode(bytes(4096))


def test_filter_matching():
    assert matches("7E8", 0x7E8) and matches("7EX", 0x7EF) and not matches("7EX", 0x7F0)
    assert matches("18DAF1XX", 0x18DAF110) and not matches("7E8", 0x18DAF110)


def test_obd_broadcast_single_frame_requests_are_padded():
    _, bus, link = car()
    readings = obd.read_pid(link, load_catalog(), 0x0C)
    assert list(readings) == [0x7E8]
    assert bus.sent == [Frame(0x7DF, bytes.fromhex("02010C0000000000"))]


def test_long_answer_gets_our_flow_control_on_the_physical_id():
    _, bus, link = car()
    assert obd.read_vin(link) == {0x7E8: VIN.decode()}
    assert bus.sent[1] == Frame(0x7E0, bytes.fromhex("3000000000000000"))


def test_without_flow_control_the_simulated_module_holds_the_rest():
    c = sim.practice_car()
    bus = SimBus(c.uds)
    bus.send(0x7DF, bytes.fromhex("0209020000000000"))
    assert bus.recv(0).data[0] >> 4 == 1 and bus.recv(0) is None


def test_29_bit_broadcast_and_flow_control_ids():
    c = sim.practice_car()
    c.uds[0].tx, c.uds[0].rx = 0x18DA10F1, 0x18DAF110
    bus = SimBus(c.uds, bits29=True)
    link = CanLink(bus, bits29=True)
    assert obd.read_vin(link) == {0x18DAF110: VIN.decode()}
    assert [f.can_id for f in bus.sent] == [0x18DB33F1, 0x18DA10F1]


def test_uds_read_and_module_discovery():
    _, bus, link = car()
    assert link.uds(Target.from_tx(0x7E0), b"\x22\xf1\x87") == b"\x62\xf1\x87SIM-ENGINE-0001"
    assert link.uds(Target.from_tx(0x7A0), b"\x22\xf1\x87") is None
    found = link.uds_scan(0x710, "7XX", b"\x22\xf1\x87", 50)
    assert list(found) == [0x718]


def test_long_request_waits_for_the_modules_flow_control():
    c, bus, link = car()
    payload = b"\x2e\x06\x00" + bytes(range(20))
    assert link._physical(0x7E0, "7E8", payload, None) == {0x7E8: b"\x6e\x06\x00"}   # below the guard: ISO-TP only
    assert c.uds[0].dids[0x0600] == bytes(range(20))
    assert [f.data[0] >> 4 for f in bus.sent] == [1, 2, 2, 2]


def test_no_flow_control_for_a_long_request_is_an_error():
    link = CanLink(SimBus())
    with pytest.raises(LinkError, match="flow control"):
        link._physical(0x7E0, "7E8", bytes(20), 10)


def test_guard_refuses_before_anything_reaches_the_bus():
    _, bus, link = car()
    with pytest.raises(WriteBlocked):
        link.uds(Target.from_tx(0x7E0), b"\x2e\x06\x00\x01")
    with pytest.raises(WriteBlocked):
        link.query(0x04)
    with pytest.raises(WriteBlocked):
        link.uds_scan(0x7E0, "7XX", b"\x11\x01", 50)
    assert bus.sent == []


class ScriptBus(canbus.CanBus):
    """Answers each sent frame with the next scripted list of frames."""
    simulated = True

    def __init__(self, script):
        self.script, self.queue, self.sent = list(script), [], []

    def _send(self, can_id, data):
        self.sent.append(Frame(can_id, data))
        if self.script:
            self.queue += self.script.pop(0)

    def recv(self, timeout):
        return self.queue.pop(0) if self.queue else None


def test_response_pending_then_the_answer_and_other_traffic_is_ignored():
    pending = Frame(0x7E8, bytes.fromhex("037F227800000000"))
    answer = Frame(0x7E8, bytes.fromhex("0462F18741000000"))
    bus = ScriptBus([[Frame(0x123, b"\x01\x02"), pending, Frame(0x3C0, bytes(8)), answer]])
    assert CanLink(bus).uds(Target.from_tx(0x7E0), b"\x22\xf1\x87") == b"\x62\xf1\x87A"


def test_stale_frames_are_dropped_before_a_request():
    bus = ScriptBus([[Frame(0x7E8, bytes.fromhex("0462F18741000000"))]])
    bus.queue.append(Frame(0x7E8, bytes.fromhex("037F221100000000")))    # a late answer to something else
    assert CanLink(bus).uds(Target.from_tx(0x7E0), b"\x22\xf1\x87") == b"\x62\xf1\x87A"


def test_listen_only_bus_refuses_every_send():
    bus = SimBus()
    bus.listen_only = True
    with pytest.raises(LinkError, match="listen-only"):
        CanLink(bus).query(0x01, b"\x00")
    assert bus.sent == []


def test_socketcan_frame_layout():
    class FakeSocket:
        def __init__(self):
            self.out, self.inbox = [], []
        def send(self, raw):
            self.out.append(raw)
        def settimeout(self, t):
            pass
        def recv(self, n):
            if not self.inbox:
                raise TimeoutError
            return self.inbox.pop(0)
    bus = object.__new__(SocketCanBus)
    bus.name, bus.listen_only, bus.sock = "can0", False, FakeSocket()
    bus.send(0x7DF, b"\x02\x01\x0c")
    bus.send(0x18DB33F1, b"\x01")
    assert bus.sock.out[0] == struct.pack("=IB3x8s", 0x7DF, 3, b"\x02\x01\x0c")
    assert struct.unpack("=IB3x8s", bus.sock.out[1])[0] == 0x18DB33F1 | canbus.EFF_FLAG
    bus.sock.inbox = [struct.pack("=IB3x8s", 0x20000004, 8, bytes(8)),                 # an error frame: skipped
                      struct.pack("=IB3x8s", 0x18DAF110 | canbus.EFF_FLAG, 2, b"\xaa\xbb")]
    assert bus.recv(0.01) == Frame(0x18DAF110, b"\xaa\xbb")
    assert bus.recv(0.01) is None
    with pytest.raises(LinkError):
        bus.send(0x7DF, bytes(9))


@pytest.fixture
def practice(monkeypatch, tmp_path):
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))


def run(capsys, *argv):
    code = cli.main(["--sim", "--can", "sim", *argv])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_cli_reads_over_the_simulated_bus(practice, capsys):
    code, out, _ = run(capsys, "info")
    assert code == 0 and "raw CAN (sim)" in out and VIN.decode() in out
    code, out, _ = run(capsys, "dtc")
    assert code == 0 and "P0133" in out
    code, out, _ = run(capsys, "modules", "--uds11", "700-7FF")
    assert code == 0 and "SIM-ENGINE-0001" in out and "SIM-GATEWAY-0001" in out
    code, out, _ = run(capsys, "did", "--tx", "7E0", "F187")
    assert code == 0 and "SIM-ENGINE-0001" in out


def test_cli_tp20_over_the_simulated_bus(practice, capsys):
    code, out, err = run(capsys, "modules", "--tp20", "01-20")
    assert code == 0, err
    assert "SIM-TP-ENGINE-01" in out and "SIM-TP-BODY-17" in out
    code, out, err = run(capsys, "blocks", "--tp20", "01", "1")
    assert code == 0, err


def test_cli_can_refuses_elm327_options(capsys):
    assert cli.main(["--can", "can0", "--record", "x.json", "info"]) == 2
    assert "--can is the raw CAN link" in capsys.readouterr().err


def test_uds_negative_response_over_can():
    _, _, link = car()
    with pytest.raises(uds.NegativeResponse):
        uds.read_did(link, Target.from_tx(0x7E0), 0xF198)
