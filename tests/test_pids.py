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
    assert catalog.by_name["obd_standard"].decode(bytes.fromhex("06")) == "06"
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


# --- bit fields (ADR-0017). Layout: SAE J1979 as tabulated in Wikipedia's "OBD-II PIDs". ---

def test_monitor_status_spark(catalog):
    d = catalog.by_name["monitor_status"]
    # A=81: MIL on, 1 code. B=07: spark, three common monitors, complete. C=65, D=04: evap not complete.
    value = d.decode(bytes.fromhex("81076504"))
    assert value == {
        "mil": "on", "dtc_count": 1, "ignition": "spark",
        "misfire": "complete", "fuel_system": "complete", "components": "complete",
        "catalyst": "complete", "evaporative_system": "not complete",
        "oxygen_sensor": "complete", "oxygen_sensor_heater": "complete",
    }
    assert d.format(value).startswith("mil on, dtc_count 1, ignition spark, misfire complete")


def test_monitor_status_every_spark_monitor(catalog):
    value = catalog.by_name["monitor_status"].decode(bytes.fromhex("0077FFFF"))
    assert value["mil"] == "off" and value["dtc_count"] == 0
    assert [k for k, v in value.items() if v == "not complete"] == [
        "misfire", "fuel_system", "components", "catalyst", "heated_catalyst", "evaporative_system",
        "secondary_air", "gasoline_particulate_filter", "oxygen_sensor", "oxygen_sensor_heater", "egr_vvt"]


def test_monitor_status_compression(catalog):
    # B=6F: compression, three common monitors, misfire complete, the other two not. C=FF with the
    # reserved bits 2 and 4 set: they are not shown. D=42: NOx/SCR and PM filter not complete.
    value = catalog.by_name["monitor_status"].decode(bytes.fromhex("7F6FFF42"))
    assert value == {
        "mil": "off", "dtc_count": 127, "ignition": "compression",
        "misfire": "complete", "fuel_system": "not complete", "components": "not complete",
        "nmhc_catalyst": "complete", "nox_scr": "not complete", "boost_pressure": "complete",
        "exhaust_gas_sensor": "complete", "pm_filter": "not complete", "egr_vvt": "complete",
    }


def test_each_monitor_bit(catalog):
    """Each monitor's supported bit is in C (or B0..B2) and its not-complete bit is the same position in
    D (or B4..B6); the two engine types are told apart by B3."""
    fields = {f.name: f for f in catalog.by_name["monitor_status"].fields}
    common = {n: (fields[n].present_bit, fields[n].bit) for n in ("misfire", "fuel_system", "components")}
    assert common == {"misfire": (16, 20), "fuel_system": (17, 21), "components": (18, 22)}
    spark = ["catalyst", "heated_catalyst", "evaporative_system", "secondary_air",
             "gasoline_particulate_filter", "oxygen_sensor", "oxygen_sensor_heater"]
    for i, name in enumerate(spark):
        f = fields[name]
        assert (f.bit, f.present_bit, f.when_bit, f.when_value) == (i, 8 + i, 19, 0)
    diesel = {"nmhc_catalyst": 0, "nox_scr": 1, "boost_pressure": 3, "exhaust_gas_sensor": 5, "pm_filter": 6}
    for name, i in diesel.items():
        f = fields[name]
        assert (f.bit, f.present_bit, f.when_bit, f.when_value) == (i, 8 + i, 19, 1)
    assert (fields["egr_vvt"].bit, fields["egr_vvt"].present_bit, fields["egr_vvt"].when_bit) == (7, 15, None)


def test_monitor_status_drive_cycle_has_no_mil(catalog):
    d = catalog.lookup("41")
    assert d.name == "monitor_status_drive_cycle"
    assert d.decode(bytes.fromhex("00076504")) == {
        "ignition": "spark", "misfire": "complete", "fuel_system": "complete", "components": "complete",
        "catalyst": "complete", "evaporative_system": "not complete",
        "oxygen_sensor": "complete", "oxygen_sensor_heater": "complete"}


@pytest.mark.parametrize("data,first,second", [
    ("0200", "closed loop (oxygen sensor feedback)", "engine off"),
    ("0104", "open loop (engine not warm enough)", "open loop (engine load, or fuel cut on deceleration)"),
    ("0810", "open loop (system failure)", "closed loop (fault in the feedback system)"),
    ("0300", 3, "engine off"),          # not in the table: shown as the number
])
def test_fuel_system_status(catalog, data, first, second):
    value = catalog.by_name["fuel_system_status"].decode(bytes.fromhex(data))
    assert value == {"fuel_system_1": first, "fuel_system_2": second}


def test_bits_short_answer(catalog):
    d = catalog.by_name["monitor_status"]
    assert d.decode(b"\x81\x07") is None and d.decode_fields(b"\x81\x07") is None
    assert d.format(None) == "(short answer)"


BITS = """
[enum.e]
0 = "zero"
[layout.l]
fields = [ {fields} ]
[[pid]]
pid = 1
name = "x"
description = ""
bytes = 1
{entry}
"""
BITS_ENTRY = 'kind = "bits"\nlayouts = ["l"]'


def bits(fields='{ name = "a", bit = 0 }', entry=BITS_ENTRY):
    return load_catalog(BITS.replace("{fields}", fields).replace("{entry}", entry))


def test_bits_format_minimal():
    d = bits('{ name = "a", bit = 0, enum = "e" }, { name = "n", bit = 4, width = 4 }').by_name["x"]
    assert d.decode(b"\xa0") == {"a": "zero", "n": 10} and d.decode(b"\xa1") == {"a": 1, "n": 10}


@pytest.mark.parametrize("fields,entry", [
    ('{ name = "a", bit = 8 }', BITS_ENTRY),                                       # outside the byte
    ('{ name = "a", bit = 6, width = 3 }', BITS_ENTRY),
    ('{ name = "a", bit = 0, present_bit = 9 }', BITS_ENTRY),
    ('{ name = "a", bit = 0, when_bit = 1, when_value = 2 }', BITS_ENTRY),
    ('{ name = "a", bit = 0, enum = "nope" }', BITS_ENTRY),
    ('{ name = "a", bit = 0 }, { name = "a", bit = 1 }', BITS_ENTRY),
    ('{ name = "a", bit = 0 }', 'kind = "bits"\nlayouts = ["nope"]'),
    ('{ name = "a", bit = 0 }', 'kind = "bits"'),                                  # bits without layouts
    ('{ name = "a", bit = 0 }', 'layouts = ["l"]'),                                # layouts without bits
])
def test_bad_bit_definitions_rejected(fields, entry):
    with pytest.raises(ValueError):
        bits(fields, entry)
