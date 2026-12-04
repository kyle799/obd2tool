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
    ("warmups_since_clear", "FF", 255),
    ("distance_since_clear", "0102", 258),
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


# --- diesel and aftertreatment PIDs, multi-field (ADR-0023). Every expected value is computed by hand
# from the formula in the data file's comments; the bytes are made up. In each answer the first byte
# (A) is the ECU's own flags: a value whose bit is clear must read "not supported", whatever its bytes.

NS = "not supported"
DIESEL_PIDS = (0x5C, 0x5E, 0x61, 0x62, 0x63, 0x69, 0x6B, 0x6D, 0x70, 0x71, 0x73, 0x74, 0x75, 0x76, 0x77,
               0x78, 0x79, 0x7A, 0x7B, 0x7C, 0x7F, 0x83, 0x85, 0x88, 0x8B, 0x9B, 0xA1, 0xA4)

MULTI = [
    # single values: A - 40, (256A + B) / 20, A - 125, 256A + B. FA = 250 -> 210 °C, the article's maximum.
    (0x5C, "8C", {"oil_temp": 100}),
    (0x5C, "FA", {"oil_temp": 210}),
    (0x5E, "00C8", {"fuel_rate": 10.0}),
    (0x61, "96", {"driver_demand_torque": 25}),
    (0x61, "00", {"driver_demand_torque": -125}),
    (0x62, "91", {"actual_torque": 20}),
    (0x63, "03E8", {"reference_torque": 1000}),
    # 69: A=07, EGR A only. 0x33 = 51 -> 51 * 100 / 255 = 20.0; 0x30 = 48 -> 18.8235; 0x80 -> 0 % error.
    (0x69, "07 33 30 80 FF FF FF", {
        "egr_a_commanded": 20.0, "egr_a_actual": 18.8235, "egr_a_error": 0.0,
        "egr_b_commanded": NS, "egr_b_actual": NS, "egr_b_error": NS}),
    (0x69, "38 FF FF FF FF 00 00", {
        "egr_a_commanded": NS, "egr_a_actual": NS, "egr_a_error": NS,
        "egr_b_commanded": 100.0, "egr_b_actual": 0.0, "egr_b_error": -100.0}),
    # 6B: order of the bytes is A, C, B, D. 0x8C = 140 -> 100 °C.
    (0x6B, "01 8C FF FF FF", {
        "egr_temp_support": "01", "egr_temp_a": 100, "egr_temp_c": NS, "egr_temp_b": NS, "egr_temp_d": NS}),
    (0x6B, "0E FF 28 3C 50", {
        "egr_temp_support": "0E", "egr_temp_a": NS, "egr_temp_c": 0, "egr_temp_b": 20, "egr_temp_d": 40}),
    # 6B wide range (A4): not decoded, and visible in the support byte.
    (0x6B, "10 FF 00 00 00", {
        "egr_temp_support": "10", "egr_temp_a": NS, "egr_temp_c": NS, "egr_temp_b": NS, "egr_temp_d": NS}),
    # 6D: 0x1388 = 5000 -> 50000 kPa; 0x1324 = 4900 -> 49000 kPa; 0x50 = 80 -> 40 °C.
    (0x6D, "07 1388 1324 50 FFFF FFFF FF", {
        "fuel_rail_pressure_a_commanded": 50000, "fuel_rail_pressure_a": 49000, "fuel_rail_temp_a": 40,
        "fuel_rail_pressure_b_commanded": NS, "fuel_rail_pressure_b": NS, "fuel_rail_temp_b": NS}),
    (0x6D, "38 0000 0000 00 0001 0002 28", {
        "fuel_rail_pressure_a_commanded": NS, "fuel_rail_pressure_a": NS, "fuel_rail_temp_a": NS,
        "fuel_rail_pressure_b_commanded": 10, "fuel_rail_pressure_b": 20, "fuel_rail_temp_b": 0}),
    # 70: 0x1900 = 6400 -> 6400 / 32 = 200 kPa; 0x1880 = 6272 -> 196 kPa; J = 02: A closed loop.
    (0x70, "07 1900 1880 FFFF FFFF 02", {
        "boost_a_commanded": 200.0, "boost_a_pressure": 196.0, "boost_a_control": {"status": "closed loop"},
        "boost_b_commanded": NS, "boost_b_pressure": NS, "boost_b_control": NS}),
    # J = 0C: B status 3. 0x0020 = 32 -> 1.0; FFFF -> 2047.96875 kPa, the maximum the article lists.
    (0x70, "38 0000 0000 0020 FFFF 0C", {
        "boost_a_commanded": NS, "boost_a_pressure": NS, "boost_a_control": NS,
        "boost_b_commanded": 1.0, "boost_b_pressure": 2047.96875,
        "boost_b_control": {"status": "fault, data unreliable"}}),
    # 71: 0x80 = 128 -> 50.196 %; 0x7B = 123 -> 48.235 %; F = 01: A open loop.
    (0x71, "07 80 7B FF FF 01", {
        "vgt_a_commanded": 50.196, "vgt_a_position": 48.235, "vgt_a_control": {"status": "open loop"},
        "vgt_b_commanded": NS, "vgt_b_position": NS, "vgt_b_control": NS}),
    (0x71, "38 00 00 FF 00 08", {
        "vgt_a_commanded": NS, "vgt_a_position": NS, "vgt_a_control": NS,
        "vgt_b_commanded": 100.0, "vgt_b_position": 0.0, "vgt_b_control": {"status": "closed loop"}}),
    # a status of 0 has no text in the table: the number
    (0x71, "04 00 00 00 00 00", {
        "vgt_a_commanded": NS, "vgt_a_position": NS, "vgt_a_control": {"status": 0},
        "vgt_b_commanded": NS, "vgt_b_position": NS, "vgt_b_control": NS}),
    # 73: 0x2710 = 10000 -> 100.00 kPa
    (0x73, "01 2710 FFFF", {"exhaust_pressure_bank1": 100.0, "exhaust_pressure_bank2": NS}),
    (0x73, "02 FFFF 0001", {"exhaust_pressure_bank1": NS, "exhaust_pressure_bank2": 0.01}),
    # 74: 0x1388 = 5000 -> 50000 rpm
    (0x74, "01 1388 FFFF", {"turbo_a_rpm": 50000, "turbo_b_rpm": NS}),
    (0x74, "02 FFFF 0001", {"turbo_a_rpm": NS, "turbo_b_rpm": 10}),
    # 75/76: 0x3C = 60 -> 20 °C; 0x8C -> 100 °C; 0x1130 = 4400 -> 440.0 - 40 = 400.0; 0x0F3C = 3900 -> 350.0
    (0x75, "0F 3C 8C 1130 0F3C", {
        "turbo_a_compressor_inlet_temp": 20, "turbo_a_compressor_outlet_temp": 100,
        "turbo_a_turbine_inlet_temp": 400.0, "turbo_a_turbine_outlet_temp": 350.0}),
    (0x75, "00 3C 8C 1130 0F3C", {
        "turbo_a_compressor_inlet_temp": NS, "turbo_a_compressor_outlet_temp": NS,
        "turbo_a_turbine_inlet_temp": NS, "turbo_a_turbine_outlet_temp": NS}),
    (0x76, "0A FF 8C FFFF 0F3C", {
        "turbo_b_compressor_inlet_temp": NS, "turbo_b_compressor_outlet_temp": 100,
        "turbo_b_turbine_inlet_temp": NS, "turbo_b_turbine_outlet_temp": 350.0}),
    (0x76, "05 3C FF 1130 FFFF", {
        "turbo_b_compressor_inlet_temp": 20, "turbo_b_compressor_outlet_temp": NS,
        "turbo_b_turbine_inlet_temp": 400.0, "turbo_b_turbine_outlet_temp": NS}),
    # 77: 0x50 = 80 -> 40 °C
    (0x77, "01 50 FF FF FF", {
        "charge_air_temp_b1s1": 40, "charge_air_temp_b1s2": NS, "charge_air_temp_b2s1": NS,
        "charge_air_temp_b2s2": NS}),
    (0x77, "0E FF 28 29 2A", {
        "charge_air_temp_b1s1": NS, "charge_air_temp_b1s2": 0, "charge_air_temp_b2s1": 1,
        "charge_air_temp_b2s2": 2}),
    # 78/79: 0x0DAC = 3500 -> 310.0 °C; FFFF -> 6553.5 - 40 = 6513.5, the maximum the article lists
    (0x78, "07 1130 0F3C 0DAC FFFF", {"egt_b1s1": 400.0, "egt_b1s2": 350.0, "egt_b1s3": 310.0, "egt_b1s4": NS}),
    (0x78, "08 FFFF FFFF FFFF 0000", {"egt_b1s1": NS, "egt_b1s2": NS, "egt_b1s3": NS, "egt_b1s4": -40.0}),
    (0x79, "09 1130 0000 0000 FFFF", {"egt_b2s1": 400.0, "egt_b2s2": NS, "egt_b2s3": NS, "egt_b2s4": 6513.5}),
    (0x79, "06 FFFF 0F3C 0DAC FFFF", {"egt_b2s1": NS, "egt_b2s2": 350.0, "egt_b2s3": 310.0, "egt_b2s4": NS}),
    # 7A/7B: 0x01F4 = 500 -> 5.00 kPa. The delta is signed: FF9C = -100 -> -1.00 kPa. 0x2774 = 10100.
    (0x7A, "01 01F4 FFFF FFFF", {"dpf1_delta_pressure": 5.0, "dpf1_inlet_pressure": NS, "dpf1_outlet_pressure": NS}),
    (0x7A, "07 FF9C 2710 2774", {
        "dpf1_delta_pressure": -1.0, "dpf1_inlet_pressure": 100.0, "dpf1_outlet_pressure": 101.0}),
    (0x7A, "06 FFFF 0001 0002", {
        "dpf1_delta_pressure": NS, "dpf1_inlet_pressure": 0.01, "dpf1_outlet_pressure": 0.02}),
    # the inlet and outlet are unsigned: 0x8000 = 32768 -> 327.68, FFFF -> 655.35; the delta 0x8000 -> -327.68
    (0x7B, "06 01F4 FFFF 8000", {
        "dpf2_delta_pressure": NS, "dpf2_inlet_pressure": 655.35, "dpf2_outlet_pressure": 327.68}),
    (0x7B, "01 8000 0000 0000", {
        "dpf2_delta_pressure": -327.68, "dpf2_inlet_pressure": NS, "dpf2_outlet_pressure": NS}),
    # 7C: 0x0ED8 = 3800 -> 340.0 °C; 0x0190 = 400 -> 0.0; 0x01F4 = 500 -> 10.0
    (0x7C, "03 0F3C 0ED8 FFFF FFFF", {
        "dpf1_inlet_temp": 350.0, "dpf1_outlet_temp": 340.0, "dpf2_inlet_temp": NS, "dpf2_outlet_temp": NS}),
    (0x7C, "0C FFFF FFFF 0190 01F4", {
        "dpf1_inlet_temp": NS, "dpf1_outlet_temp": NS, "dpf2_inlet_temp": 0.0, "dpf2_outlet_temp": 10.0}),
    # 7F: the two counters, each with its own bit
    (0x7F, "02 00015180 00000E10 00000000", {"engine_run_time_total": NS, "engine_run_time_idle": 3600}),
    (0x7F, "01 00015180 00000E10 00000000", {"engine_run_time_total": 86400, "engine_run_time_idle": NS}),
    # 83 / A1: ppm, one per bit. A=23: sensors 1 and 2 supported, sensor 2 has no result (A5).
    (0x83, "23 0064 FFFF 0000 0000", {"nox_b1s1": 100, "nox_b1s2": "no data", "nox_b2s1": NS, "nox_b2s2": NS}),
    # A=DC: bank 2 supported; "no result" for sensors 1, 3 and 4: not supported wins for sensor 1.
    (0x83, "DC 0000 0000 FFFF FFFF", {"nox_b1s1": NS, "nox_b1s2": NS, "nox_b2s1": "no data", "nox_b2s2": "no data"}),
    (0x83, "0E FFFF 0003 0001 0002", {"nox_b1s1": NS, "nox_b1s2": 3, "nox_b2s1": 1, "nox_b2s2": 2}),
    (0xA1, "01 005A FFFF FFFF FFFF", {
        "nox_corrected_b1s1": 90, "nox_corrected_b1s2": NS, "nox_corrected_b2s1": NS, "nox_corrected_b2s2": NS}),
    (0xA1, "8E 0000 0001 0002 FFFF", {
        "nox_corrected_b1s1": NS, "nox_corrected_b1s2": 1, "nox_corrected_b2s1": 2,
        "nox_corrected_b2s2": "no data"}),
    (0xA1, "08 0000 0000 0000 0004", {
        "nox_corrected_b1s1": NS, "nox_corrected_b1s2": NS, "nox_corrected_b2s1": NS, "nox_corrected_b2s2": 4}),
    # 85: 0x00C8 = 200 -> 200 / 200 = 1.000 L/h; 0x0190 = 400 -> 2.000; 0xCC = 204 -> 80.0 %
    (0x85, "07 00C8 0190 CC FFFFFFFF", {
        "reagent_consumption": 1.0, "reagent_demand": 2.0, "reagent_level": 80.0, "nox_warning_time": NS}),
    (0x85, "08 FFFF FFFF FF 00015180", {
        "reagent_consumption": NS, "reagent_demand": NS, "reagent_level": NS, "nox_warning_time": 86400}),
    # 8B: A=73: no NOx adsorber. B=03: regenerating, active. 0x012C = 300 min, 0x01F4 = 500 km.
    (0x8B, "73 03 80 012C 01F4", {
        "dpf_regen_status": {"state": "in progress"}, "dpf_regen_type": {"type": "active"},
        "nox_adsorber_regen": NS, "nox_adsorber_desulfurization": NS,
        "dpf_regen_trigger": 50.196, "dpf_regen_avg_time": 300, "dpf_regen_avg_distance": 500}),
    (0x8B, "0F 0C FF FFFF FFFF", {
        "dpf_regen_status": {"state": "not in progress"}, "dpf_regen_type": {"type": "passive"},
        "nox_adsorber_regen": {"state": "in progress"}, "nox_adsorber_desulfurization": {"state": "in progress"},
        "dpf_regen_trigger": NS, "dpf_regen_avg_time": NS, "dpf_regen_avg_distance": NS}),
    (0x8B, "70 FF 00 0001 0002", {
        "dpf_regen_status": NS, "dpf_regen_type": NS, "nox_adsorber_regen": NS,
        "nox_adsorber_desulfurization": NS,
        "dpf_regen_trigger": 0.0, "dpf_regen_avg_time": 1, "dpf_regen_avg_distance": 2}),
    # 9B: A=3F: type 3, everything supported. 0x82 = 130 -> 32.5 %; 0x3C -> 20 °C; 0xCC -> 80.0 %
    (0x9B, "3F 82 3C CC", {
        "def_type": {"fluid": "proper DEF mixture"}, "def_concentration": 32.5, "def_temp": 20, "def_level": 80.0}),
    (0x9B, "D0 82 3C CC", {"def_type": NS, "def_concentration": NS, "def_temp": NS, "def_level": NS}),
    # type 13 has a text, 14 is not in the table (the number)
    (0x9B, "D1 00 00 00", {
        "def_type": {"fluid": "no result (no sensor fault)"}, "def_concentration": NS, "def_temp": NS,
        "def_level": NS}),
    (0x9B, "E9 00 00 FF", {"def_type": {"fluid": 14}, "def_concentration": NS, "def_temp": NS, "def_level": 100.0}),
    # A4: gear in the high half of B; ratio 0x03E8 = 1000 -> 1.000; FFFF -> 65.535 (the article's maximum)
    (0xA4, "03 40 03E8", {"transmission_gear": {"gear": 4}, "transmission_gear_ratio": 1.0}),
    (0xA4, "02 F0 FFFF", {"transmission_gear": NS, "transmission_gear_ratio": 65.535}),
    (0xA4, "01 A0 FFFF", {"transmission_gear": {"gear": 10}, "transmission_gear_ratio": NS}),
]


def same(value, expected):
    if isinstance(expected, (int, float)) and isinstance(value, (int, float)):
        return value == pytest.approx(expected, abs=0.001)
    return value == expected


@pytest.mark.parametrize("pid,data,expected", MULTI, ids=[f"{p:02X}-{d[:2]}" for p, d, _ in MULTI])
def test_diesel_pids(catalog, pid, data, expected):
    """Every entry of the PID is checked in every case, so no value goes untested."""
    answer = bytes.fromhex(data)
    got = {d.name: d.decode(answer) for d in catalog.by_pid[pid]}
    assert got.keys() == expected.keys()
    for name, value in got.items():
        assert same(value, expected[name]), (name, value)


def test_every_diesel_entry_has_a_value_and_a_not_supported_case(catalog):
    """Each entry with a support bit is seen both ways above. PID 88 (no support bits) has its own test."""
    seen: dict[str, set[bool]] = {}
    for _, _, expected in MULTI:
        for name, value in expected.items():
            seen.setdefault(name, set()).add(value == NS)
    for pid in DIESEL_PIDS:
        assert catalog.by_pid[pid]
        for d in catalog.by_pid[pid]:
            if pid == 0x88:
                continue
            assert d.name in seen, d.name
            if d.present_bit is not None:
                assert seen[d.name] == {True, False}, d.name


def test_scr_inducement(catalog):
    # A=89: active, level low, NOx too high. B=21: B0 and B5. C=84: C2 and C7. Then 1, 2, 3, 4, 5 km.
    answer = bytes.fromhex("89 21 84 0001 0002 0003 0004 0005")
    got = {d.name: d.decode(answer) for d in catalog.by_pid[0x88]}
    assert got.pop("scr_inducement") == {
        "active": "yes", "reagent_level_low": "yes", "incorrect_reagent": "no",
        "consumption_deviation": "no", "nox_too_high": "yes"}
    history = got.pop("scr_inducement_history")
    assert {k for k, v in history.items() if v == "yes"} == {
        "level_low_0_10k", "incorrect_reagent_10_20k", "deviation_20_30k", "nox_30_40k"}
    assert len(history) == 16 and set(history.values()) == {"yes", "no"}
    assert got == {
        "scr_inducement_distance": 1, "scr_block_distance": 2, "scr_inducement_distance_10_20k": 3,
        "scr_inducement_distance_20_30k": 4, "scr_inducement_distance_30_40k": 5}
    quiet = {d.name: d.decode(bytes(13)) for d in catalog.by_pid[0x88]}
    assert set(quiet["scr_inducement"].values()) == {"no"} and quiet["scr_block_distance"] == 0


def test_scr_history_bit_positions(catalog):
    """B0..B3 are bits 8..11, B4..B7 bits 12..15, C0..C3 bits 0..3, C4..C7 bits 4..7; within each block
    the order is level low, incorrect reagent, consumption deviation, NOx."""
    fields = catalog.by_name["scr_inducement_history"].fields
    blocks = {"0_10k": 8, "10_20k": 12, "20_30k": 0, "30_40k": 4}
    reasons = ["level_low", "incorrect_reagent", "deviation", "nox"]
    assert {f.name: f.bit for f in fields} == {
        f"{r}_{b}": base + i for b, base in blocks.items() for i, r in enumerate(reasons)}


def test_flag_formatting_and_short_answers(catalog):
    egt = catalog.by_name["egt_b1s4"]
    assert egt.format(egt.decode(bytes.fromhex("07 1130 0F3C 0DAC FFFF"))) == "not supported"
    assert catalog.by_name["egt_b1s1"].format(400.0) == "400.0 °C"
    assert catalog.by_name["nox_b1s2"].format("no data") == "no data"
    assert catalog.by_name["def_concentration"].format(32.5) == "32.50 %"
    assert catalog.by_name["boost_a_pressure"].format(196.0) == "196.00 kPa"
    assert catalog.by_name["dpf_regen_status"].format({"state": "in progress"}) == "state in progress"
    # No byte A at all: short. Byte A says not supported: that, even though the value bytes are missing.
    assert egt.decode(b"") is None
    assert egt.decode(b"\x00") == "not supported"
    assert catalog.by_name["egt_b1s1"].decode(bytes.fromhex("01 11")) is None


def test_select_gives_every_entry_of_a_hex_pid(catalog):
    assert [d.name for d in catalog.select("78")] == ["egt_b1s1", "egt_b1s2", "egt_b1s3", "egt_b1s4"]
    assert [d.name for d in catalog.select("egt_b1s2")] == ["egt_b1s2"]
    assert [d.name for d in catalog.select("0x0c")] == ["engine_rpm"]
    with pytest.raises(KeyError):
        catalog.select("nope")


FLAGS = '[[pid]]\npid = 1\nname = "x"\ndescription = ""\nstart = 1\nbytes = 2\n'


def test_flag_keys_minimal():
    d = load_catalog(FLAGS + "signed = true\nscale = 0.5\npresent_bit = 7\nno_data_bit = 0\n").by_name["x"]
    assert d.decode(bytes.fromhex("80 FFFE")) == -1.0
    assert d.decode(bytes.fromhex("7F FFFE")) == "not supported"
    assert d.decode(bytes.fromhex("81 FFFE")) == "no data"


@pytest.mark.parametrize("extra", [
    "present_bit = 8\n", "present_bit = -1\n", "no_data_bit = 8\n", "present_bit = 1\nno_data_bit = 1\n",
    'signed = true\nkind = "raw"\n',
])
def test_bad_flag_definitions_rejected(extra):
    with pytest.raises(ValueError):
        load_catalog(FLAGS + extra)
