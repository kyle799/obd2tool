"""Service 06, on-board monitoring test results (ADR-0035): the data file, the decoding and `obd-tests`.

Every answer here is made up (synthetic); expected values are computed by hand from the data file's
scalings."""

import json

import pytest

from obd2tool import cli, monitors, sim
from obd2tool.canbus import SimBus
from obd2tool.canlink import CanLink
from obd2tool.elm327 import Elm327Link

SOURCES = """
[source.a]
what = "a"
[source.b]
what = "b"
"""


@pytest.fixture(scope="module")
def tables():
    return monitors.load_tables()


def load(rows: str) -> monitors.Tables:
    return monitors.load_tables(rows + SOURCES)


# --- the data file -----------------------------------------------------------------------------------

def test_packaged_file_loads_and_covers_the_standard_ids(tables):
    assert tables.mids[0x01].name == "o2_b1s1" and tables.mids[0xA2].name == "misfire_cyl1"
    assert set(tables.tids) == set(range(0x01, 0x0D))
    assert tables.uasids[0x0A].scale == 0.122 and tables.uasids[0x0A].unit == "mV"
    assert tables.uasids[0x16].offset == -40
    assert all(u.signed for i, u in tables.uasids.items() if i >= 0x80)
    assert not any(u.signed for i, u in tables.uasids.items() if i < 0x80)
    assert {i for i, u in tables.uasids.items() if u.kind == "raw"} == {
        0x3A, 0x3B, 0x3D, 0x3E, 0x40, 0x87, 0x8F, 0x99, 0xAD, 0xAE, 0xFB}
    assert not {0xB0, 0xB1, 0xB2, 0xB3} & set(tables.mids)       # sources disagree: shown by number


def test_every_decoded_row_has_two_sources(tables):
    for u in tables.uasids.values():
        assert len(u.sources) >= (1 if u.kind == "raw" else 2), u
        assert all(s in tables.sources for s in u.sources)
    for row in [*tables.mids.values(), *tables.tids.values()]:
        assert len(row.sources) >= 2, row


@pytest.mark.parametrize("rows, message", [
    ('uasid = [{ id = 1, kind = "linear", scale = 1, description = "x", sources = ["a"] }]', "at least 2"),
    ('uasid = [{ id = 1, kind = "linear", scale = 1, description = "x", sources = ["a", "zz"] }]', "unknown source"),
    ('uasid = [{ id = 1, kind = "linear", scale = 0, description = "x", sources = ["a", "b"] }]', "scale above 0"),
    ('uasid = [{ id = 1, kind = "cubic", description = "x", sources = ["a", "b"] }]', "kind is one of"),
    ('uasid = [{ id = 1, kind = "raw", description = "x", sources = ["a"] }]', "note"),
    ('uasid = [{ id = 1, kind = "raw", note = "n", scale = 2, description = "x", sources = ["a"] }]', "linear rows only"),
    ('uasid = [{ id = 1, kind = "boolean", unit = "V", description = "x", sources = ["a", "b"] }]', "linear rows only"),
    ('uasid = [{ id = 1, kind = "linear", scale = 1, description = "x", sources = ["a", "b"], color = 1 }]', "Bad uasid row"),
    ('uasid = [{ id = 1, kind = "linear", scale = 1, description = "x", sources = ["a", "b"] },'
     '         { id = 1, kind = "linear", scale = 2, description = "y", sources = ["a", "b"] }]', "duplicate"),
    ('uasid = [{ id = 256, kind = "linear", scale = 1, description = "x", sources = ["a", "b"] }]', "Bad or duplicate"),
    ('mid = [{ id = 0x20, name = "m", description = "x", sources = ["a", "b"] }]', "Bad mid id"),
    ('mid = [{ id = 0x01, name = "m", description = "x", sources = ["a"] }]', "at least 2"),
    ('mid = [{ id = 0x01, name = "m", sources = ["a", "b"] }]', "without description"),
    ('mid = [{ id = 0x01, name = "m", description = "x", sources = ["a", "b"], unit = "V" }]', "Unknown keys"),
    ('mid = [{ id = 0x01, name = "m", description = "x", sources = ["a", "b"] },'
     '       { id = 0x02, name = "m", description = "y", sources = ["a", "b"] }]', "Duplicate mid"),
    ('tid = [{ id = 0x01, name = "t", description = "x", sources = ["b", "b"] }]', "at least 2"),
])
def test_loader_refuses_bad_rows(rows, message):
    with pytest.raises(ValueError, match=message):
        load(rows)


# --- decoding -------------------------------------------------------------------------------------------

def test_unsigned_record(tables):
    (t,), extra = monitors.decode_answer(bytes.fromhex("01010A0E660CCD1000"), tables)
    assert extra == 0 and (t.mid, t.tid, t.uasid) == (0x01, 0x01, 0x0A)
    assert t.value == pytest.approx(3686 * 0.122) and t.min == pytest.approx(3277 * 0.122)
    assert t.max == pytest.approx(4096 * 0.122) and t.passed is True
    assert monitors.format_value(t, tables, "value") == "449.7 mV"


def test_signed_values_decode_and_compare_as_signed(tables):
    # value -200 ms between -500 and 500: unsigned, FF38 would be above 01F4 and fail.
    (t,), _ = monitors.decode_answer(bytes.fromhex("219090FF38FE0C01F4"), tables)
    assert (t.value, t.min, t.max, t.passed) == (-200, -500, 500, True)
    (t,), _ = monitors.decode_answer(bytes.fromhex("219090FE0BFE0C01F4"), tables)    # -501: below min
    assert t.passed is False and t.verdict() == "FAIL"
    (t,), _ = monitors.decode_answer(bytes.fromhex("019696FC18FC1803E8"), tables)    # 0.1 °C, signed
    assert (t.value, t.min, t.max, t.passed) == (-100.0, -100.0, 100.0, True)


def test_offset_and_boolean(tables):
    (t,), _ = monitors.decode_answer(bytes.fromhex("0181160000019001F4"), tables)
    assert t.value == pytest.approx(-40) and t.min == pytest.approx(0) and t.max == pytest.approx(10)
    assert t.passed is False
    (a, b), _ = monitors.decode_answer(bytes.fromhex("01822E000100000001" "01832E000200000001"), tables)
    assert a.value is True and monitors.format_value(a, tables, "value") == "true" and a.passed
    assert b.value == 2 and b.passed is False                     # neither 0 nor 1: the number


def test_unknown_uasid_is_raw_and_unjudged(tables):
    (t,), _ = monitors.decode_answer(bytes.fromhex("0185770102000003FF"), tables)
    assert t.value == "0102" and t.passed is None and t.verdict() == "?"
    assert monitors.format_value(t, tables, "max") == "0x03FF (raw)"


def test_raw_row_keeps_its_signedness_for_pass_fail(tables):
    (t,), _ = monitors.decode_answer(bytes.fromhex("A20C87FFFFFFFE0005"), tables)   # 87: one source only
    assert t.value == "FFFF" and t.passed is True                 # -1 between -2 and 5
    assert monitors.format_value(t, tables, "value") == "0xFFFF (raw)"


def test_leftover_bytes_and_other_mids(tables):
    data = bytes.fromhex("01010A0E660CCD1000" "02010A000000001000" "0101")
    results, extra = monitors.decode_answer(data, tables, mid=0x01)
    assert [r.mid for r in results] == [0x01] and extra == 2


# --- reading through a link -----------------------------------------------------------------------------

def module(**kw):
    return sim.UdsModule(0x7E0, 0x7E8, obd=True, **kw)


RECORDS = {0x01: bytes.fromhex("01010A0E660CCD1000" "010510005000000064" "010610005000000064"),
           0xA2: bytes.fromhex("A20B240000000000C8")}


@pytest.mark.parametrize("over", ["elm327", "can"])
def test_multi_frame_answers_and_the_support_chain(tables, over):
    """28 bytes for MID 01 (four CAN frames), and MID A2 found through the 20, 40, 60, 80 bitmaps."""
    m = module(tests06=dict(RECORDS))
    link = Elm327Link(sim.SimElm327([m])) if over == "elm327" else CanLink(SimBus([m]))
    assert monitors.supported_mids(link) == {0x7E8: {0x01, 0xA2}}
    result = monitors.read_tests(link, tables)
    tests, extra = result[0x7E8][0x01]
    assert extra == 0 and [t.tid for t in tests] == [0x01, 0x05, 0x06]
    assert all(t.passed for t in tests)
    assert [t.tid for t in result[0x7E8][0xA2][0]] == [0x0B]
    assert list(monitors.read_tests(link, tables, only={0xA2})[0x7E8]) == [0xA2]


def test_no_service06(tables):
    link = Elm327Link(sim.SimElm327([module()]))
    assert monitors.read_tests(link, tables) == {}


# --- the command on the practice car --------------------------------------------------------------------

@pytest.fixture
def data(monkeypatch, tmp_path):
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    return tmp_path


@pytest.mark.parametrize("link_args", [[], ["--can", "sim"]])
def test_cli_on_the_simulator(data, capsys, link_args):
    assert cli.main(["--sim", *link_args, "obd-tests", "--save"]) == 0
    out = capsys.readouterr().out
    for text in ("ECU 7E8: 3 monitor(s) answered", "MID 01  Oxygen sensor monitor, bank 1 sensor 1",
                 "Rich to lean sensor threshold voltage", "449.7 mV", "MID 21  Catalyst monitor, bank 1",
                 "-200 ms", "-500 ms", "TID 90  (no standard name)", "MID A2  Misfire, cylinder 1",
                 "UASID 87 shown raw: python-OBD only", "6 test(s): 5 pass, 1 fail"):
        assert text in out, text
    fail = [ln for ln in out.splitlines() if ln.rstrip().endswith("FAIL")]
    assert len(fail) == 1 and "TID 91" in fail[0] and "30 counts" in fail[0]
    [snap] = (data / "sim" / "snapshots").glob("*-obd-tests.json")
    doc = json.loads(snap.read_text())
    assert doc["kind"] == "obd-tests" and len(doc["tests"]) == 6
    assert {t["result"] for t in doc["tests"]} == {"PASS", "FAIL"}
    assert sim.PRACTICE_VIN.decode() not in snap.read_text()


def test_cli_mid_filter(data, capsys):
    assert cli.main(["--sim", "obd-tests", "--mid", "21"]) == 0
    out = capsys.readouterr().out
    assert "MID 21" in out and "MID 01" not in out and "2 test(s): 1 pass, 1 fail" in out
    assert cli.main(["--sim", "obd-tests", "--mid", "zz"]) == 2
    assert "--mid takes hex" in capsys.readouterr().err
