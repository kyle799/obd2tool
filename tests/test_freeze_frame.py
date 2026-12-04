"""Freeze frame 0 (OBD service 02) on the made-up practice car, over the ELM327 model and the simulated CAN
bus. The frame is made up (sim.py). Layout: request `02 PID FRAME`, answer `42 PID FRAME data`, the PIDs and
their scaling those of service 01; PID 02 of the frame is the code that stored it (Wikipedia, "OBD-II PIDs",
service 02; x-engineer.org, "OBD Diagnostic Service (Mode) $02")."""

import pytest

from obd2tool import cli, obd, sim
from obd2tool.elm327 import Elm327Link

FRAME = {"engine_load": 40.0, "coolant_temp": 88, "stft_bank1": 3.125, "engine_rpm": 1500.0, "vehicle_speed": 50}


def test_the_practice_car_answers_frame_0():
    engine = sim.practice_car().uds[0]
    # PIDs 02, 04, 05, 06, 0C, 0D in the frame's support bitmap
    assert engine.handle_obd(bytes.fromhex("020000")) == bytes.fromhex("420000" "5C180000")
    assert engine.handle_obd(bytes.fromhex("020200")) == bytes.fromhex("420200" "0133")
    assert engine.handle_obd(bytes.fromhex("020C00")) == bytes.fromhex("420C00" "1770")
    assert engine.handle_obd(bytes.fromhex("022000")) == bytes.fromhex("422000" "00000000")
    assert engine.handle_obd(bytes.fromhex("020C01")) is None          # no frame 1
    assert engine.handle_obd(bytes.fromhex("021000")) is None          # not in the frame


def test_decoded_with_the_service_01_tables(catalog):
    trigger, readings = obd.freeze_frame(Elm327Link(sim.practice_car()), catalog)[0x7E8]
    assert trigger == "P0133"
    assert {r.definition.name: r.value for r in readings} == pytest.approx(FRAME)


def test_clearing_codes_erases_the_frame(catalog):
    car = sim.practice_car()
    car.uds[0].handle_obd(b"\x04")
    assert obd.freeze_frame(Elm327Link(car), catalog) == {0x7E8: (None, [])}


@pytest.mark.parametrize("can", [False, True])
def test_dtc_prints_it(monkeypatch, tmp_path, capsys, can):
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    assert cli.main(["--sim", *(["--can", "sim"] if can else []), "dtc"]) == 0
    out = capsys.readouterr().out
    section = out[out.index("Freeze frame 0:"):out.index("Readiness")].splitlines()
    assert section[1] == "  ECU 7E8: stored by P0133"
    assert [ln.split()[:2] for ln in section[2:]] == [
        ["engine_load", "40.0"], ["coolant_temp", "88"], ["stft_bank1", "3.1"], ["engine_rpm", "1500"],
        ["vehicle_speed", "50"]]
