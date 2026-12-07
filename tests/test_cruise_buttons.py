"""Cruise control button presses on the bus (ADR-0051). The checksum cases are frames recorded on the owner's
2022 Ram 2500 on 2026-12-07 (docs/vehicles.md); everything else runs against the simulator."""

import time

import pytest

from obd2tool import buttons, cli, safety, sim
from obd2tool.elm327 import Elm327Link
from obd2tool.errors import LinkError, WriteBlocked
from obd2tool.isotp import Frame
from obd2tool.link import Target

FAR = time.time() + 3600
GRANT = safety.Grant("cruise-buttons", "test", FAR)


@pytest.mark.parametrize("frame", ["00C08B", "002039", "0030F4", "0000BE",
                                   "40C061", "086070", "049078", "01A053"])
def test_checksum_matches_the_truck(frame):
    data = bytes.fromhex(frame)
    assert buttons.chrysler_checksum(data[:2]) == data[2] and buttons.check(data)
    assert buttons.frame(data[0], data[1] >> 4) == data


def test_guard_covers_only_the_button_message():
    good = buttons.frame(0x04, 3)
    with pytest.raises(WriteBlocked):
        safety.check_bus_frame(0x23A, good)                                  # no grant
    safety.check_bus_frame(0x23A, good, GRANT)
    for can_id, data in ((0x23B, good), (0x23A, bytes([0x02, 0x30, 0x00])), (0x23A, b"\x04\x31\x00"),
                         (0x23A, good + b"\x00"), (0x7E0, b"\x02\x10\x03")):
        with pytest.raises(WriteBlocked):
            safety.check_bus_frame(can_id, data, GRANT)
    with pytest.raises(WriteBlocked):
        safety.check_bus_frame(0x23A, good, safety.Grant("active-test", "test", FAR))
    with pytest.raises(WriteBlocked):
        safety.check_bus_frame(0x23A, good, safety.Grant("cruise-buttons", "test", time.time() - 1))


def make():
    s = sim.SimElm327([sim.UdsModule(0x7E0, 0x7E8, obd=True, dids={0xF187: b"SIM"})])
    s.cruise_counter = 5
    return s, Elm327Link(s)


def test_press_follows_the_switch_counter_and_restores_responses():
    s, link = make()
    sent = buttons.press(link, "plus", GRANT, times=2, frames=3, gap_s=0)
    assert [f[0] for f in s.bus_sent] == [0x04] * 6
    assert [f[1] >> 4 for f in s.bus_sent] == [0xB, 0xC, 0xD, 0x0, 0x1, 0x2]   # after A, then after F
    assert all(buttons.check(f) for f in s.bus_sent) and len(sent) == 6
    assert "ATR0" in s.sent and "ATSH23A" in s.sent and "ATCRA23A" in s.sent and "ATCSM1" in s.sent
    from obd2tool import uds
    assert uds.text(uds.read_did(link, Target(0x7E0, 0x7E8), 0xF187)) == "SIM"
    assert s.sent.index("ATR1") > s.sent.index("ATR0")


def test_switch_timing_takes_the_least_delayed_frame():
    class Link:
        def listen(self, can_id, seconds):
            # sent at 0.00, 0.02, 0.04; the middle one came through 1 ms late, the others 15 ms
            return [(0.015, Frame(0x23A, buttons.frame(0, 3))), (0.021, Frame(0x23A, buttons.frame(0, 4))),
                    (0.055, Frame(0x23A, buttons.frame(0, 5)))]
    counter, when = buttons.switch_timing(Link())
    assert counter == 5 and when == pytest.approx(0.041)


def test_same_counter_repeats_the_switchs():
    s, link = make()
    buttons.press(link, "set", GRANT, frames=2, same_counter=True)
    assert [f[1] >> 4 for f in s.bus_sent] == [0xA, 0xB]


def test_no_switch_message_sends_nothing():
    s, link = make()
    s.cruise_counter = None
    with pytest.raises(LinkError, match="23A"):
        buttons.press(link, "set", GRANT)
    assert s.bus_sent == []


def test_cruise_button_command(monkeypatch, capsys, tmp_path):
    from obd2tool import approvals
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(approvals.Approvals.require, "__defaults__",
                        (lambda prompt: "y", approvals.DEFAULT_HOURS, None))
    monkeypatch.setattr(buttons.time, "sleep", lambda s: None)
    car = sim.practice_car()
    monkeypatch.setattr(sim, "practice_car", lambda: car)
    assert cli.main(["--sim", "cruise-button", "on"]) == 0
    assert cli.main(["--sim", "cruise-button", "plus", "--times", "4", "--frames", "2"]) == 0
    out = capsys.readouterr().out
    assert "Press cruise plus 4 time(s) (2 frames each) on message 23A" in out
    assert [f[0] for f in car.bus_sent] == [0x40] * 10 + [0x04] * 8
    log = sorted((tmp_path / "sim" / "runs").glob("*-cruise-buttons.jsonl"))
    assert log and '"button": "plus"' in log[-1].read_text()


def test_cruise_button_refused_while_moving(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    car = sim.practice_car()
    car.uds[0].speed = 30
    monkeypatch.setattr(sim, "practice_car", lambda: car)
    assert cli.main(["--sim", "cruise-button", "set", "--idle"]) == 2
    assert "moving" in capsys.readouterr().err and car.bus_sent == []
