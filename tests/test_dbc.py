"""DBC import (ADR-0037). The DBC snippets and captures here are SYNTHETIC: made up for the tests, they model
no vehicle. The committed imported files are loaded as they are."""

import pytest

from obd2tool import busmsg, cli, dbc
from obd2tool.buscap import CapFrame

SOURCE = "synthetic: test DBC snippet"

# Synthetic. The first two big-endian signals are the examples in opendbc's dbc/README.md: GAS_POS
# "7|8@0+" is the whole first byte; VEHICLE_SPEED is the README's "7|15@0+" moved one byte on, to "15|15@0+".
SNIPPET = '''VERSION ""

BO_ 291 TEST_BIG: 8 XXX
 SG_ GAS_POS : 7|8@0+ (1,0) [0|100] "%" XXX
 SG_ VEHICLE_SPEED : 15|15@0+ (0.01,0) [0|250] "kph" XXX
 SG_ NIBBLE : 55|4@0+ (1,0) [0|15] "" XXX
 SG_ CHECKSUM : 63|8@0+ (1,0) [0|255] "" XXX

BO_ 292 TEST_LITTLE: 4 XXX
 SG_ TEMP : 0|8@1- (1,-10) [-128|127] "degC" XXX
 SG_ GEAR : 8|3@1+ (1,0) [0|7] "" XXX
 SG_ TORQUE : 11|12@1- (0.5,0) [-1024|1023] "Nm" XXX
 SG_ CHECKSUM : 24|8@1+ (1,0) [0|255] "" XXX

BO_ 293 TEST_MUX: 8 XXX
 SG_ MUX M : 0|2@1+ (1,0) [0|3] "" XXX
 SG_ PAGE0 m0 : 8|8@1+ (1,0) [0|255] "" XXX
 SG_ PAGE1 m1 : 8|8@1+ (2,0) [0|510] "" XXX
 SG_ ALWAYS : 16|8@1+ (1,0) [0|255] "" XXX

BO_ 294 TEST_LOWER_MUX: 2 XXX
 SG_ CODE m : 0|2@1+ (1,0) [0|3] "" XXX
 SG_ VALUE m2 : 8|8@1+ (1,0) [0|255] "" XXX

BO_ 2566848512 TEST_EXT: 2 XXX
 SG_ FLAG : 0|1@1+ (1,0) [0|1] "" XXX
 SG_ TOO_FAR : 8|16@1+ (1,0) [0|1] "" XXX

BO_ 1600 TEST_FD: 32 XXX
 SG_ X : 0|8@1+ (1,0) [0|1] "" XXX

CM_ SG_ 292 TEMP "Made-up temperature,
over two lines";
BA_ "GenMsgCycleTime" BO_ 291 20;
VAL_ 292 GEAR 0 "P" 1 "R" 2 "N" 3 "D" ;
VAL_ 293 MUX 0 "page zero" 1 "page one"
'''


@pytest.fixture
def imported():
    text, skipped = dbc.to_toml(dbc.parse(SNIPPET), "synthetic-test", SOURCE, "test bus", ("Synthetic.",))
    return busmsg.parse(text), skipped, text


def test_parse_reads_messages_signals_values_comments_and_period():
    d = {m.name: m for m in dbc.parse(SNIPPET).messages}
    assert d["TEST_BIG"].id == 291 and d["TEST_BIG"].period_ms == 20
    assert d["TEST_EXT"].id == 0x18FF0000 and d["TEST_EXT"].extended        # bit 31 is DBC's "extended" flag
    temp = d["TEST_LITTLE"].signals[0]
    assert (temp.little, temp.signed, temp.offset, temp.minimum, temp.maximum) == (True, True, -10, -128, 127)
    assert temp.comment == "Made-up temperature, over two lines"
    assert d["TEST_LITTLE"].signals[1].values == [(0, "P"), (1, "R"), (2, "N"), (3, "D")]
    assert [s.mux for s in d["TEST_MUX"].signals] == ["M", "m0", "m1", ""]
    assert [s.mux for s in d["TEST_LOWER_MUX"].signals] == ["M", "m2"]   # a lower-case "m" multiplexor


def test_big_endian_start_bits_follow_the_dbc_sawtooth_numbering():
    big = {s.name: s for s in dbc.parse(SNIPPET).messages[0].signals}
    # DBC start = most significant bit, byte * 8 + bit (bit 0 = LSB); busmsg counts from the top of byte 0
    assert [big[n].busmsg_start() for n in ("GAS_POS", "VEHICLE_SPEED", "NIBBLE", "CHECKSUM")] == [0, 8, 48, 56]


def test_big_endian_signals_decode_like_the_opendbc_readme(imported):
    defs, _, _ = imported
    m = defs.by_id[291]
    # GAS_POS: 0x64 in the first byte is 100 %. VEHICLE_SPEED: bytes 1-2 0x27 0x10, top 15 bits = 0x1388 = 50.00
    out = m.decode(bytes.fromhex("6427100000005AA5"))
    assert out["TEST_BIG.GAS_POS"] == 100
    assert out["TEST_BIG.VEHICLE_SPEED"] == pytest.approx(50.0)
    assert out["TEST_BIG.NIBBLE"] == 5 and out["TEST_BIG.CHECKSUM"] == 0xA5
    assert m.period_ms == 20 and m.bus == "test bus"


def test_little_endian_signed_and_value_tables(imported):
    defs, _, _ = imported
    # TEMP 0xF6 = -10 signed, minus 10 = -20. GEAR bits 8-10 = 3 = "D". TORQUE bits 11-22: -2 raw = 0xFFE.
    data = bytes([0xF6, 0x03 | (0xFFE & 0x1F) << 3, (0xFFE >> 5) & 0x7F, 0x42])
    out = defs.by_id[292].decode(data)
    assert out["TEST_LITTLE.TEMP"] == -20
    assert out["TEST_LITTLE.GEAR"] == "D"
    assert out["TEST_LITTLE.TORQUE"] == pytest.approx(-1.0)
    assert out["TEST_LITTLE.CHECKSUM"] == 0x42
    m = defs.by_id[292]
    assert m.encode({"TEST_LITTLE.TEMP": -20, "TEST_LITTLE.GEAR": "D", "TEST_LITTLE.TORQUE": -1.0,
                     "TEST_LITTLE.CHECKSUM": 0x42}) == data


def test_multiplexed_unfit_and_fd_are_skipped_and_listed(imported):
    defs, skipped, text = imported
    names = {s.name for m in defs.messages for s in m.signals}
    assert "TEST_MUX.MUX" in names and "TEST_MUX.ALWAYS" in names and "TEST_LOWER_MUX.CODE" in names
    assert not {"TEST_MUX.PAGE0", "TEST_MUX.PAGE1", "TEST_LOWER_MUX.VALUE", "TEST_EXT.TOO_FAR"} & names
    assert 1600 not in defs.by_id and 0x18FF0000 in defs.by_id
    assert "TEST_MUX.PAGE0: multiplexed (m0)" in skipped
    assert "TEST_EXT.TOO_FAR: does not fit the 2-byte message" in skipped
    assert "TEST_FD: 32 bytes (CAN FD or empty)" in skipped
    assert "#   TEST_MUX.PAGE1: multiplexed (m1)" in text
    mux = defs.by_id[293].signals[0]
    assert "multiplexor" in mux.description and mux.values == ((0, "page zero"), (1, "page one"))


def test_every_row_is_sourced_and_unverified_with_no_commands(imported):
    defs, _, text = imported
    assert all(m.source == SOURCE and not m.verified for m in defs.messages)
    assert defs.commands == () and defs.start_conditions == ()
    assert text.startswith("# Synthetic.\n")


def test_strings_are_escaped():
    text, _ = dbc.to_toml(dbc.parse('BO_ 1 M: 1 X\n SG_ S : 0|8@1+ (1,0) [0|1] "a\\\\b" X\n'), "v", 'say "hi"\\')
    defs = busmsg.parse(text)
    assert defs.source == 'say "hi"\\' and defs.messages[0].signals[0].unit == "a\\\\b"


def test_bad_lines_are_refused():
    with pytest.raises(dbc.DbcError, match="line 2"):
        dbc.parse("BO_ 1 M: 8 X\n SG_ broken\n")
    with pytest.raises(dbc.DbcError, match="outside a message"):
        dbc.parse(' SG_ S : 0|8@1+ (1,0) [0|1] "" X\n')


# --- the committed imports ---
OPENDBC = {"ram-2500-2022-opendbc": (23, 146), "vw-jetta-tdi-2013-opendbc": (86, 1244),
           "audi-q5-2011-opendbc": (145, 1356)}


@pytest.mark.parametrize("name", sorted(OPENDBC))
def test_committed_opendbc_files_load_sourced_and_unverified(name):
    defs = busmsg.load(name)
    assert (len(defs.messages), sum(len(m.signals) for m in defs.messages)) == OPENDBC[name]
    assert defs.vehicle == name.removesuffix("-opendbc")
    assert all(m.source.startswith("opendbc@8bbfd0aadb05de414e01632c0378d71f822ae69f opendbc/dbc/")
               and not m.verified for m in defs.messages)
    assert defs.commands == () and defs.start_conditions == ()


def test_ram_imported_rows_decode_known_bytes():
    # ECM_1 ENGINE_RPM is "7|16@0+" in opendbc: the first two bytes, big-endian. Gear_State is "2|3@1+".
    ram = busmsg.load("ram-2500-2022-opendbc")
    assert ram.decode(0x108, bytes.fromhex("0C80000000000000"))["ECM_1.ENGINE_RPM"] == 3200
    assert ram.decode(0x170, bytes.fromhex("1000000000000000"))["Transmission_Status.Gear_State"] == "D"


def test_cli_import_dbc_and_decode_a_synthetic_capture(tmp_path, capsys):
    src, out = tmp_path / "t.dbc", tmp_path / "t.toml"
    src.write_text(SNIPPET, encoding="utf-8")
    assert cli.main(["bus", "import-dbc", str(src), "--source", SOURCE, "--out", str(out),
                     "--note", "Synthetic."]) == 0
    assert "5 messages, 12 signals written" in capsys.readouterr().out
    assert busmsg.load(str(out)).vehicle == "t"
    log = tmp_path / "cap.log"      # synthetic capture
    log.write_text("".join(CapFrame(1.0 + i, "can0", i_d, bytes.fromhex(d)).text() + "\n" for i, (i_d, d) in
                           enumerate([(0x124, "F6030000"), (0x170, "10000000"), (0x123, "6427100000005AA5")])))
    assert cli.main(["bus", "decode", str(log), "--defs", str(out)]) == 0
    text = capsys.readouterr().out
    assert "TEST_LITTLE.GEAR" in text and " D" in text and "TEST_BIG.VEHICLE_SPEED   50 kph" in text
    assert "1 ids in the capture have no definition" in text
    assert cli.main(["bus", "decode", str(log), "--defs", "ram-2500-2022-opendbc"]) == 0
    assert "Transmission_Status.Gear_State D" in capsys.readouterr().out
    assert cli.main(["bus", "import-dbc", str(tmp_path / "missing.dbc"), "--source", "x", "--out", str(out)]) == 2
