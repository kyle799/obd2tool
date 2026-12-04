"""`O` lines of the truck_computer log (ADR-0027): written by `log --format truck`, decoded offline."""

import pytest

from obd2tool import cli, telemetry
from obd2tool.pids import load_catalog


def test_line_round_trip():
    line = telemetry.ObdLine(1796256000, 1234, 0x7E8, 0x0C, bytes.fromhex("1AF8"))
    assert line.text() == "O,1796256000,1234,7E8,0C,1AF8"
    assert telemetry.parse_line(line.text() + "\n") == line
    wide = telemetry.ObdLine(None, 5, 0x18DAF110, 0x0D, b"\x32")
    assert wide.text() == "O,,5,18DAF110,0D,32"
    assert telemetry.parse_line(wide.text()) == wide


def test_other_line_types_are_skipped_and_bad_o_lines_refused():
    for other in ("S,1,2,019,12.6,0.0,,,,,,,,", "E,1,2,BOOT", "# truck_computer log fw=0.6.0", "", "V,1,2,11.9"):
        assert telemetry.parse_line(other) is None
    for bad in ("O,1,2,7E8,0C", "O,x,2,7E8,0C,1AF8", "O,1,2,7E8,0C,1A F", "O,1,-2,7E8,0C,1AF8", "O,1,2,7E8,C,1AF8",
                "O,1,2,7E8,0C,1AF8,extra"):
        with pytest.raises(ValueError):
            telemetry.parse_line(bad)


def test_decode_line_uses_the_data_file():
    catalog = load_catalog()
    rpm = telemetry.decode_line(telemetry.parse_line("O,1,2,7E8,0C,1AF8"), catalog)
    assert rpm == [("engine_rpm", 1726.0, "rpm")]
    assert telemetry.decode_line(telemetry.parse_line("O,1,2,7E8,0C,1A"), catalog) == [("engine_rpm", None, "rpm")]
    several = telemetry.decode_line(telemetry.ObdLine(1, 2, 0x7E8, 0x78, bytes(9)), catalog)
    assert len(several) == len(catalog.by_pid[0x78]) > 1


def test_log_format_truck_writes_o_lines_that_decode(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    assert cli.main(["--sim", "log", "--format", "truck", "--pids", "engine_rpm,vehicle_speed", "--count", "2",
                     "--interval", "0"]) == 0
    (path,) = (tmp_path / "sim" / "logs").glob("*-obd.csv")
    lines = path.read_text().splitlines()
    assert lines[0].startswith("# obd2tool log")
    parsed = [telemetry.parse_line(ln) for ln in lines[1:]]
    assert [(p.ecu, p.pid) for p in parsed] == [(0x7E8, 0x0C), (0x7E8, 0x0D)] * 2
    capsys.readouterr()
    assert cli.main(["telemetry", "decode", str(path)]) == 0
    out = capsys.readouterr().out
    assert out.count("engine_rpm") == 2 and out.count("vehicle_speed") == 2 and "7E8" in out


def test_telemetry_decode_reports_a_bad_file(tmp_path, capsys):
    bad = tmp_path / "bad.csv"
    bad.write_text("O,1,2,7E8\n")
    assert cli.main(["telemetry", "decode", str(bad)]) == 2
    assert "Bad O line" in capsys.readouterr().err
