import pytest

from obd2tool.pids import load_catalog


@pytest.mark.parametrize("name,data,expected", [
    ("engine_load", "FF", 100.0),
    ("coolant_temp", "00", -40),
    ("stft_bank1", "80", 0.0),
    ("stft_bank1", "00", -100.0),
    ("timing_advance", "80", 0.0),
    ("maf_rate", "FFFF", 655.35),
    ("fuel_rail_pressure", "0001", 10),
    ("commanded_lambda", "8000", 1.0),
    ("fuel_rate", "0014", 1.0),
    ("odometer", "000003E8", 100.0),
    ("engine_run_time_total", "03" "00015180" "00000E10" "00000000", 86400),
    ("engine_run_time_idle", "03" "00015180" "00000E10" "00000000", 3600),
])
def test_standard_scaling(catalog, name, data, expected):
    assert catalog.by_name[name].decode(bytes.fromhex(data)) == pytest.approx(expected)


def test_raw_and_short(catalog):
    assert catalog.by_name["monitor_status"].decode(bytes.fromhex("81076504")) == "81 07 65 04"
    assert catalog.by_name["engine_rpm"].decode(b"\x1a") is None


def test_lookup_by_name_and_hex(catalog):
    assert catalog.lookup("0C").name == "engine_rpm"
    assert catalog.lookup("0x0d").name == "vehicle_speed"
    with pytest.raises(KeyError):
        catalog.lookup("nope")


def test_duplicate_names_rejected():
    entry = '[[pid]]\npid = 1\nname = "x"\ndescription = ""\nbytes = 1\n'
    with pytest.raises(ValueError, match="Duplicate"):
        load_catalog(entry * 2)
