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


def test_readiness(link, catalog):
    r = obd.readiness(link, catalog)
    assert (r[0x7E8].mil_on, r[0x7E8].dtc_count, r[0x7E8].ignition) == (True, 1, "spark")
    assert [(name, complete) for name, _, complete in r[0x7E8].monitors] == [
        ("misfire", True), ("fuel_system", True), ("components", True), ("catalyst", True),
        ("evaporative_system", False), ("oxygen_sensor", True), ("oxygen_sensor_heater", True)]
    assert r[0x7E9] == obd.Readiness(False, 0, "spark", [])


def test_fuel_system_status(link, catalog):
    [reading] = obd.read_pid(link, catalog, 0x03)[0x7E8]
    assert reading.text() == "fuel_system_1 closed loop (oxygen sensor feedback), fuel_system_2 engine off"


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


def test_calibration_ids_and_cvns(link):
    assert obd.read_calibration_ids(link) == {0x7E8: ["SYNTHCAL0001", "SYNTHCAL0002"], 0x7E9: ["SYNTHTCM01"]}
    assert obd.read_cvns(link) == {0x7E8: ["12345678", "9ABCDEF0"], 0x7E9: ["0F1E2D3C"]}


def test_ecu_names(link):
    assert obd.read_ecu_names(link) == {0x7E8: "ECM-EngineControl", 0x7E9: "TCM-TransmissionCtl"}


def test_service09_items_respect_the_count():
    class OneEcu(obd.ObdLink):
        def _query(self, service, data):
            return {0x7E8: bytes.fromhex("490601AABBCCDD11223344")}  # count 1, a stray second item

        def describe(self):
            return {}

    assert obd.read_cvns(OneEcu()) == {0x7E8: ["AABBCCDD"]}


def test_identify_ecus(link):
    ecus = obd.identify_ecus(link)
    assert list(ecus) == [0x7E8, 0x7E9]
    ecm, tcm = ecus[0x7E8], ecus[0x7E9]
    assert ecm.name == "ECM-EngineControl" and ecm.vin == "REDACTED000000000" and ecm.service01
    assert ecm.service09 == {0x02, 0x04, 0x06, 0x0A}
    assert tcm.vin is None and tcm.calibration_ids == ["SYNTHTCM01"] and tcm.cvns == ["0F1E2D3C"]


def test_vin_disagreements():
    E = obd.EcuIdentity
    assert obd.vin_disagreements({1: E(1, vin="A"), 2: E(2)}) == set()
    assert obd.vin_disagreements({1: E(1, vin="A"), 2: E(2, vin="A"), 3: E(3, vin="B")}) == {3}
    assert obd.vin_disagreements({1: E(1, vin="A"), 2: E(2, vin="B")}) == {1, 2}
