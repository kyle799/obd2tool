from obd2tool import obd


def test_supported_follows_bitmaps(link):
    result = obd.supported(link, 0x01)
    assert {0x0C, 0x21, 0x42, 0x5C} <= result[0x7E8]
    assert result[0x7E9] == {0x01, 0x05, 0x0D}


def test_read_pid_decodes_per_ecu(link, catalog):
    first = obd.read_pid(link, catalog, 0x0C)
    assert first[0x7E8][0].value == 1726.0
    assert obd.read_pid(link, catalog, 0x0C)[0x7E8][0].text() == "800 rpm"
    temps = obd.read_pid(link, catalog, 0x05)
    assert temps[0x7E8][0].value == 83 and temps[0x7E9][0].value == 83


def test_module_voltage(link, catalog):
    assert obd.read_pid(link, catalog, 0x42)[0x7E8][0].text() == "14.00 V"


def test_monitor_status(link):
    st = obd.monitor_status(link)
    assert st[0x7E8] == obd.MonitorStatus(True, 1)
    assert st[0x7E9] == obd.MonitorStatus(False, 0)


def test_dtcs(link):
    assert obd.read_dtcs(link, 0x03) == {0x7E8: ["P0133"], 0x7E9: []}
    assert obd.read_dtcs(link, 0x07) == {0x7E8: [], 0x7E9: []}
    assert obd.read_dtcs(link, 0x0A) == {0x7E8: ["P0133"]}


def test_decode_dtc_letters():
    assert obd.decode_dtc(bytes.fromhex("0133")) == "P0133"
    assert obd.decode_dtc(bytes.fromhex("4123")) == "C0123"
    assert obd.decode_dtc(bytes.fromhex("9A10")) == "B1A10"
    assert obd.decode_dtc(bytes.fromhex("C100")) == "U0100"


def test_freeze_frame(link, catalog):
    trigger, readings = obd.freeze_frame(link, catalog)[0x7E8]
    assert trigger == "P0133"
    values = {r.definition.name: r.value for r in readings}
    assert values["engine_rpm"] == 1000.0 and values["coolant_temp"] == 70 and values["vehicle_speed"] == 0


def test_vin(link):
    assert obd.read_vin(link) == {0x7E8: "REDACTED000000000"}


def test_negative_response_ignored_and_reported():
    resp = {0x7E8: bytes.fromhex("7F0112"), 0x7E9: bytes.fromhex("410D10")}
    assert obd.negative(resp) == {0x7E8: 0x12}
    assert obd._positive(resp, 0x01, b"\x0d") == {0x7E9: b"\x10"}
