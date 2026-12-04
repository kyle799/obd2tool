"""`bus record --elm`: recording through the ELM327 adapter's monitor mode (ADR-0048). Simulator only; every
frame here is made up."""

import io

import pytest

from obd2tool import buscap, cli, safety
from obd2tool.elm327 import Elm327Link
from obd2tool.errors import LinkError, WriteBlocked
from obd2tool.sim import SimElm327, practice_car

TRAFFIC = [(0x280, bytes.fromhex("0102030405060708")), (0x1A0, bytes.fromhex("AABB")),
           (0x280, bytes.fromhex("0102030405060709")), (0x5A0, bytes.fromhex("00"))]


def car_with(traffic, overflow_every=0) -> SimElm327:
    car = practice_car()
    car.traffic = list(traffic)
    car.overflow_every = overflow_every
    return car


def test_monitor_and_silent_mode_are_on_the_read_list_and_nothing_else_is():
    safety.check_at_command("ATMA")
    safety.check_at_command("AT CSM1")
    for cmd in ("ATCSM0", "ATMR10", "ATMT10", "ATBD"):
        with pytest.raises(WriteBlocked):
            safety.check_at_command(cmd)


def test_records_every_frame_raw_with_the_adapter_silent():
    car = car_with(TRAFFIC)
    link = Elm327Link(car)
    out = io.StringIO()
    n, stops = buscap.record_elm(link, 1.0, out, clock=lambda: 7.0)
    assert (n, stops) == (4, 0)
    frames = buscap.parse(out.getvalue().splitlines())
    assert [(f.can_id, f.data) for f in frames] == TRAFFIC
    assert {f.channel for f in frames} == {"elm"}
    sent = car.sent
    assert sent.index("ATCAF0") < sent.index("ATCSM1") < sent.index("ATMA")
    # Nothing goes on the bus but the protocol search's first OBD request.
    assert [c for c in sent if not c.startswith("AT")] == ["0100"]


def test_a_buffer_overflow_restarts_the_monitor_and_is_counted():
    car = car_with(TRAFFIC, overflow_every=1)
    out = io.StringIO()
    n, stops = buscap.record_elm(Elm327Link(car), 1.0, out)
    assert n == 4 and stops == 3
    assert car.sent.count("ATMA") == 4


def test_an_adapter_without_silent_monitoring_is_not_monitored():
    class NoSilent(SimElm327):
        def _at(self, body):
            return ["?"] if body == "CSM1" else super()._at(body)

    car = NoSilent(practice_car().uds)
    car.traffic = list(TRAFFIC)
    with pytest.raises(LinkError, match="ATCSM1"):
        buscap.record_elm(Elm327Link(car), 1.0, io.StringIO())
    assert "ATMA" not in car.sent


def test_a_transport_that_cannot_stream_is_refused():
    class NoStream:
        def __init__(self):
            self.car = practice_car()

        def request(self, cmd, timeout=5.0):
            return self.car.request(cmd, timeout)

        def close(self):
            pass

    with pytest.raises(LinkError, match="can't stream"):
        buscap.record_elm(Elm327Link(NoStream()), 1.0, io.StringIO())


def test_cli_records_through_the_practice_adapter(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    assert cli.main(["--sim", "bus", "record", "--elm", "--seconds", "1"]) == 0
    (path,) = (tmp_path / "sim" / "captures").glob("*-elm.log")
    assert len(buscap.load(path)) == 10
    err = capsys.readouterr().err
    assert "monitor mode" in err and "keep it out of the repo" in err
    assert cli.main(["bus", "start-check", str(path), "--defs", "sim-practice"]) == 0


def test_cli_refuses_elm_and_can_together(capsys):
    assert cli.main(["--sim", "--can", "sim", "bus", "record", "--elm"]) == 2
    assert "Pick one" in capsys.readouterr().err
