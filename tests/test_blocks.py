"""VW/Audi measuring block formulas (ADR-0020): the data file, the forms worked by hand, and the
`blocks` command against the simulator. Every block value here is made up."""

import pytest

from obd2tool import blocks, cli, kwp, sim
from obd2tool.elm327 import Elm327Link
from obd2tool.tp20 import Tp20

PERMISSIVE = {"kw1281test"}                       # formulas may be written from these
REFERENCE_ONLY = {"klinekwp1281lib", "vag-blocks"}   # GPL: compared, never the named source


@pytest.fixture(scope="module")
def table():
    return blocks.load_table()


def test_data_file_loads_and_every_entry_has_a_source(table):
    assert len(table.formulas) > 100
    for key, src in table.sources.items():
        assert src["url"].startswith("https://") and src["license"] and src["revision"] and src["use"], key
    assert {k for k, s in table.sources.items() if s["license"].startswith("GPL")} == REFERENCE_ONLY
    for f in table.formulas.values():
        assert f.sources and set(f.sources) <= set(table.sources), f.id
        if f.form == "raw":
            assert f.reason and f.value(1, 2) is None, f.id
        else:
            assert f.sources[0] in PERMISSIVE and not f.reason, f.id
            assert len(f.sources) >= 2, f.id     # no formula rests on one source


def test_every_decoded_formula_computes_for_all_bytes(table):
    for f in table.formulas.values():
        for a, b in ((0, 0), (0, 255), (255, 0), (255, 255), (128, 128), (1, 127)):
            v = f.value(a, b)
            assert (v is None) == (f.form == "raw"), f.id
            table.decode(f.id, a, b).text()


@pytest.mark.parametrize("fid, a, b, text", [
    (1, 200, 100, "4000 rpm"),            # 0.2 * 200 * 100
    (7, 50, 255, "127.5 km/h"),           # 0.01 * 50 * 255
    (5, 10, 120, "20.0 °C"),              # 10 * (120 - 100) * 0.1
    (5, 10, 90, "-10.0 °C"),
    (4, 100, 137, "-10.00 deg BTDC"),     # 100 * (137 - 127) * -0.01: after top dead centre
    (6, 100, 125, "12.500 V"),            # 0.001 * 100 * 125
    (11, 100, 133, "1.050"),              # 1 + 0.0001 * 100 * 5
    (18, 250, 90, "900 mbar"),            # 0.04 * 250 * 90
    (23, 100, 64, "25.0 %"),              # 100 * 64 / 256
    (26, 40, 65, "25 °C"),                # b - a
    (33, 200, 50, "25.0 %"),              # 100 * 50 / 200
    (33, 0, 1, "100.0 %"),                # a = 0 is taken as 1
    (36, 1, 2, "2580 km"),                # (256 + 2) * 10
    (40, 16, 50, "13.0 A"),               # 25.5 * 16 + 0.1 * 50 - 400
    (50, 2, 130, "100.0 mbar"),           # (130 - 128) * 100 / 2
    (78, 0, 0xFF, "-1.8 /s"),             # b as a signed byte: -1 * 1.819
    (116, 0xFF, 0x38, "-200 rpm"),        # signed word
    (150, 0x68, 0x01, "2.0 g/s"),         # b is the high byte: (256 + 104) / 180
    (159, 16, 128, "27.2 °C"),            # ((128 - 127) * 256 + 16) * 0.1
    (177, 128, 5, "5 Nm"),                # (128 - 128) * 256 + 5
    (10, 7, 0, "cold"), (10, 7, 1, "warm"),
    (29, 5, 4, "map 1"), (29, 5, 5, "map 2"),
    (17, 0x53, 0x49, "SI"), (17, 0x00, 0x49, ".I"),
    (16, 0x0F, 0x05, "00001111 00000101"),
    (107, 0xAB, 0x01, "AB 01"),
    (163, 9, 5, "09:05"),
])
def test_formulas_by_hand(table, fid, a, b, text):
    v = table.decode(fid, a, b)
    assert v.decoded and v.text() == text and v.source == "kw1281test"


def test_unknown_and_disputed_ids_are_shown_raw(table):
    unknown = table.decode(200, 0x01, 0x02)
    assert not unknown.decoded and unknown.formula is None and unknown.source == ""
    assert unknown.text() == "raw a=0x01 b=0x02 (no formula known)"
    disputed = table.decode(45, 0x01, 0x02)      # the sources give two different scales
    assert not disputed.decoded and "disagree" in disputed.formula.reason
    assert disputed.text() == "raw a=0x01 b=0x02 (sources disagree or no form)"


def test_loader_refuses_bad_entries():
    src = '[source.s]\nlicense = "MIT"\n'
    ok = '[[formula]]\nid = 1\nform = "ab"\nscale = 2.0\nsources = ["s"]\n'
    assert blocks.load_table(src + ok).decode(1, 3, 4).value == 24.0
    for bad in (ok + ok,                                           # the id twice
                ok.replace('"ab"', '"expr"'),                      # not one of the forms
                ok.replace('["s"]', "[]"), ok.replace('["s"]', '["t"]'),
                ok.replace('"ab"', '"raw"'),                       # raw without a reason
                ok + '[[formula]]\nid = 2\nform = "compare"\ntest = "b_gt_a"\ntexts = ["x", "y"]\nsources = ["s"]\n'):
        with pytest.raises(ValueError):
            blocks.load_table(src + bad)


# id 1, id 5, id 45 (disputed) and id 200 (unknown); group 3 has two fields
SIM_BLOCKS = {1: bytes.fromhex("01C864" "050A78" "2D0102" "C80102"), 3: bytes.fromhex("11534D" "A30905")}


def modules():
    return [sim.Tp20Module(0x01, 0x740, blocks=dict(SIM_BLOCKS), block_size=2),
            sim.Tp20Module(0x17, 0x741, blocks=dict(SIM_BLOCKS), needs_session=True)]


def test_decode_a_block_read_over_tp20(table):
    with Tp20(Elm327Link(sim.SimElm327([], modules())), 0x01) as ch:
        values = table.decode_block(kwp.read_block(ch, 1))
    assert [v.text() for v in values[:2]] == ["4000 rpm", "20.0 °C"]
    assert [v.decoded for v in values] == [True, True, False, False]


@pytest.fixture
def sim_port(monkeypatch):
    monkeypatch.setattr(cli, "open_serial", lambda port, baud: sim.SimElm327([], modules()))
    monkeypatch.setattr(cli.time, "sleep", lambda s: None)
    monkeypatch.setenv("OBD2TOOL_PORT", "/dev/sim")


def test_cli_blocks(sim_port, capsys):
    assert cli.main(["blocks", "--tp20", "01", "1", "3", "2"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "tp20 01 group 001:"
    assert out[1].split() == ["1", "id", "1", "4000", "rpm", "formula", "from", "kw1281test", "(MIT),",
                              "unverified", "on", "a", "car"]
    assert "20.0 °C" in out[2] and out[2].endswith("formula from kw1281test (MIT), unverified on a car")
    assert out[3].split() == ["3", "id", "45", "raw", "a=0x01", "b=0x02", "(sources", "disagree", "or", "no", "form)"]
    assert out[4].split()[:3] == ["4", "id", "200"] and out[4].endswith("(no formula known)")
    assert out[5] == "tp20 01 group 003:" and "SM" in out[6] and "09:05" in out[7]
    assert out[8].startswith("tp20 01 group 002: refused:")
    assert "not checked on this car" in out[-1]


def test_cli_blocks_repeats_and_starts_a_session_when_refused(sim_port, capsys):
    assert cli.main(["blocks", "--tp20", "17", "1", "--count", "2", "--interval", "0"]) == 0
    out = capsys.readouterr().out
    assert out.count("tp20 17 group 001:") == 2 and out.count("4000 rpm") == 2


def test_cli_blocks_refuses_a_group_out_of_range(sim_port, capsys):
    assert cli.main(["blocks", "--tp20", "01", "256"]) == 2
    assert "0 to 255" in capsys.readouterr().err


def test_majority_formulas_are_decoded_and_marked(table):
    air = table.decode(49, 40, 100)
    assert air.decoded and air.value == pytest.approx(100.0) and air.formula.unit == "mg/h"
    assert "divides by 4 instead of 40" in air.formula.disputed
    assert table.decode(20, 100, 192).value == pytest.approx(50.0)
    assert table.decode(53, 0, 128).value == pytest.approx(0.0, abs=0.01)
    assert table.decode(67, 0xFF, 0xFF).value == pytest.approx(-2.5)
    assert table.decode(44, 9, 5).text() == "09:05"
    marked = sorted(f.id for f in table.formulas.values() if f.disputed)
    assert marked == [8, 20, 25, 39, 44, 49, 53, 56, 57, 58, 66, 67, 68, 69, 70, 81, 94]
    assert all(f.form != "raw" for f in table.formulas.values() if f.disputed)
    still_raw = sorted(f.id for f in table.formulas.values() if f.form == "raw")
    assert still_raw == [32, 37, 45, 46, 72, 127, 164]
