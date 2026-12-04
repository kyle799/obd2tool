"""Offline firmware file analysis (ADR-0042). Every file here is synthetic, built in the test: no real
firmware, part number or calibration is used. The identifiers are made up in the documented shapes."""

import json
import os
import random
import zlib

import pytest

from obd2tool import cli, fw


def synthetic_image(size=0x4000, seed=1) -> bytearray:
    """Made-up firmware: a fill area, a table-like area, a random (encrypted-looking) area, and strings."""
    rnd = random.Random(seed)
    img = bytearray(b"\xff" * size)
    img[0x1000:0x2000] = bytes((i * 7) % 61 for i in range(0x1000))
    img[0x2000:0x3000] = bytes(rnd.getrandbits(8) for _ in range(0x1000))
    img[0x0100:0x0100 + 40] = b"SYNTHETIC 0281099999 1037999999 \x00\x00\x00\x00\x00\x00\x00\x00"
    img[0x0200:0x0200 + 24] = b"03L906018ZZ EDC17C99 \x00\x00\x00"
    img[0x0300:0x0300 + 12] = b"SW V1.2.3   "
    return img


def bitwise_crc32(data: bytes, init: int, xorout: int) -> int:
    """Reference: CRC-32 bit by bit, reflected polynomial EDB88320."""
    reg = init
    for byte in data:
        reg ^= byte
        for _ in range(8):
            reg = (reg >> 1) ^ (0xEDB88320 if reg & 1 else 0)
    return reg ^ xorout


# --- Intel HEX ---
def test_ihex_round_trip_with_gaps_and_upper_addresses():
    segs = [(0x0000, bytes(range(40))), (0x8000, b"\xaa" * 5), (0x1FFF0, bytes(range(32)))]   # crosses 64K
    text = fw.write_ihex(segs)
    assert ":020000040001F9" in text                      # extended linear address 0001
    assert text.rstrip().endswith(":00000001FF")
    assert fw.parse_ihex(text) == fw.merge(segs)


def test_ihex_known_record_and_errors():
    assert fw.parse_ihex(":0300300002337A1E\n:00000001FF\n") == [(0x30, bytes.fromhex("02337A"))]
    with pytest.raises(ValueError, match="line 1: checksum"):
        fw.parse_ihex(":0300300002337A1F\n")
    with pytest.raises(ValueError, match="count byte"):
        fw.parse_ihex(":0400300002337A1E\n")
    with pytest.raises(ValueError, match="after the end"):
        fw.parse_ihex(":00000001FF\n:0300300002337A1E\n")


def test_ihex_segment_address_record():
    text = fw._ihex_line(0, 0x02, b"\x10\x00") + "\n" + fw._ihex_line(4, 0x00, b"\x01\x02") + "\n:00000001FF\n"
    assert fw.parse_ihex(text) == [(0x10004, b"\x01\x02")]


# --- S-records ---
@pytest.mark.parametrize("top,kind", [(0xFFF0, "S1"), (0x12340, "S2"), (0x01000000, "S3")])
def test_srec_round_trip_picks_the_address_width(top, kind):
    segs = [(0, b"\x00\x01\x02"), (top, bytes(range(16)))]
    text = fw.write_srec(segs, header="synthetic")
    assert any(line.startswith(kind) for line in text.splitlines())
    assert text.splitlines()[0].startswith("S0")
    segments, header = fw.parse_srec(text)
    assert segments == fw.merge(segs) and header == "synthetic"


def test_srec_known_record_and_errors():
    line = "S1137AF00A0A0D0000000000000000000000000061"     # a common example record (checksum 61)
    assert fw.parse_srec(line)[0] == [(0x7AF0, bytes.fromhex("0A0A0D00000000000000000000000000"))]
    with pytest.raises(ValueError, match="checksum"):
        fw.parse_srec(line[:-2] + "62")
    with pytest.raises(ValueError, match="count record"):
        fw.parse_srec(line + "\n" + fw._srec_line("5", 2, 2, b""))


def test_overlapping_data_is_refused():
    with pytest.raises(ValueError, match="overlaps"):
        fw.merge([(0, b"abcd"), (2, b"xy")])


# --- binary, ranges ---
def test_to_binary_fills_gaps_and_clip_takes_ranges():
    segs = [(0x100, b"\x01\x02"), (0x104, b"\x03")]
    assert fw.to_binary(segs) == (0x100, b"\x01\x02\xff\xff\x03")
    assert fw.to_binary(segs, 0x00)[1] == b"\x01\x02\x00\x00\x03"
    assert fw.clip(segs, [(0x101, 0x104)]) == [(0x101, b"\x02"), (0x104, b"\x03")]
    assert fw.parse_range("0x8000-FFFF") == (0x8000, 0xFFFF)
    for bad in ("8000", "FFFF-8000", "zz-10"):
        with pytest.raises(ValueError):
            fw.parse_range(bad)


# --- detection ---
def test_detect_formats(tmp_path):
    img = bytes(synthetic_image())
    assert fw.detect(img).kind == "raw"
    assert fw.detect(fw.write_ihex([(0, img[:64])]).encode()).kind == "ihex"
    assert fw.detect(fw.write_srec([(0, img[:64])]).encode()).kind == "srec"
    assert fw.detect(b"PK\x03\x04rest").kind == "zip"
    assert fw.detect(b"\x1f\x8b\x08rest").kind == "gzip"
    odx = b'<?xml version="1.0"?>\n<ODX VERSION="2.2.0"><FLASH ID="f"/></ODX>'
    assert fw.detect(odx).kind == "odx" and "ODX-F" in fw.detect(odx).description
    frf = fw.detect(os.urandom(64), "synthetic.frf")
    assert frf.kind == "frf" and "encrypted" in frf.notes[0]
    assert fw.detect(b"anything", "synthetic.SGO").kind == "sgo"


SYNTH_ODX = """<?xml version="1.0" encoding="UTF-8"?>
<!-- synthetic: made up for the tests, not from any vehicle or maker -->
<ODX xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" MODEL-VERSION="2.2.0">
 <FLASH ID="FL_SYNTH"><SHORT-NAME>synthetic</SHORT-NAME><ECU-MEMS><ECU-MEM ID="M"><MEM><FLASHDATAS>
  <FLASHDATA xsi:type="INTERN-FLASHDATA" ID="FD_PLAIN"><SHORT-NAME>plain</SHORT-NAME>
   <DATAFORMAT SELECTION="BINARY"/><DATA>DEADBEEF 0102</DATA></FLASHDATA>
  <FLASHDATA xsi:type="INTERN-FLASHDATA" ID="FD_HEX"><SHORT-NAME>hexblock</SHORT-NAME>
   <DATAFORMAT SELECTION="INTEL-HEX"/><DATA>:0300300002337A1E
:00000001FF</DATA></FLASHDATA>
  <FLASHDATA xsi:type="INTERN-FLASHDATA" ID="FD_ENC"><SHORT-NAME>secret</SHORT-NAME>
   <DATAFORMAT SELECTION="BINARY"/><ENCRYPT-COMPRESS-METHOD TYPE="A_BYTEFIELD">11</ENCRYPT-COMPRESS-METHOD>
   <DATA>00112233</DATA></FLASHDATA>
  <FLASHDATA xsi:type="EXTERN-FLASHDATA" ID="FD_EXT"><SHORT-NAME>outside</SHORT-NAME>
   <DATAFORMAT SELECTION="BINARY"/><DATAFILE LATEBOUND-DATAFILE="false">x.bin</DATAFILE></FLASHDATA>
 </FLASHDATAS></MEM></ECU-MEM></ECU-MEMS></FLASH>
</ODX>
"""


def test_odx_blocks_plain_are_unpacked_and_the_rest_are_not():
    blocks = {b.id: b for b in fw.odx_blocks(SYNTH_ODX.encode())}
    assert blocks["FD_PLAIN"].plain() and blocks["FD_PLAIN"].image() == [(0, bytes.fromhex("DEADBEEF0102"))]
    assert blocks["FD_HEX"].image() == [(0x30, bytes.fromhex("02337A"))]
    assert not blocks["FD_ENC"].plain() and "not public" in blocks["FD_ENC"].why_not()
    assert blocks["FD_EXT"].kind == "EXTERN-FLASHDATA" and "separate file" in blocks["FD_EXT"].why_not()
    with pytest.raises(ValueError, match="encrypted"):
        blocks["FD_ENC"].image()


def test_odx_info_and_convert(tmp_path, capsys):
    src = tmp_path / "synthetic.odx"
    src.write_text(SYNTH_ODX)
    assert cli.main(["fw", "info", str(src)]) == 0
    out = capsys.readouterr().out
    assert "ODX-F" in out and "FD_PLAIN" in out and "plain" in out and "'11'" in out
    dst = tmp_path / "plain.bin"
    assert cli.main(["fw", "convert", str(src), str(dst), "--odx-block", "plain"]) == 0
    assert dst.read_bytes() == bytes.fromhex("DEADBEEF0102")
    assert cli.main(["fw", "convert", str(src), str(tmp_path / "x.bin"), "--odx-block", "FD_ENC"]) == 2
    assert "not public" in capsys.readouterr().err


def test_frf_is_named_and_not_opened(tmp_path, capsys):
    f = tmp_path / "synthetic.frf"
    f.write_bytes(os.urandom(8192))
    assert cli.main(["fw", "info", str(f)]) == 0
    out = capsys.readouterr().out
    assert "encrypted" in out and "high" in out and "Identifiers" not in out
    assert cli.main(["fw", "convert", str(f), str(tmp_path / "x.bin")]) == 2


# --- entropy ---
def test_entropy_values_and_map():
    assert fw.entropy(b"\x00" * 100) == 0.0
    assert fw.entropy(bytes(range(256))) == pytest.approx(8.0)
    regions = fw.entropy_map(bytes(synthetic_image()), base=0x80000)
    assert [(a, n, c) for a, n, c, _h in regions] == [
        (0x80000, 0x2000, "normal"),                       # strings and fill, then a table: joined
        (0x82000, 0x1000, "high (compressed or encrypted?)"),
        (0x83000, 0x1000, "fill 0xFF")]


# --- strings and identifiers ---
def test_strings_and_identifiers():
    img = bytes(synthetic_image())
    assert (0x100, "SYNTHETIC 0281099999 1037999999 ") in fw.strings(img)
    hits = {(h.kind, h.text): h.offset for h in fw.identifiers(img, known=("ZZCAL-0001",))}
    assert hits[("Bosch hardware number", "0281099999")] == 0x10A
    assert ("Bosch software number", "1037999999") in hits
    assert ("VW/Audi part number", "03L906018ZZ") in hits
    assert ("Bosch ECU family", "EDC17C99") in hits
    assert ("version (generic)", "V1.2.3") in hits
    assert not any(k == "calibration ID from the car" for k, _ in hits)
    # Bosch hardware and software numbers written next to each other, as some files keep them
    joined = {(h.kind, h.text) for h in fw.identifiers(b"\x0002619999991037888888\x00")}
    assert joined == {("Bosch hardware number", "0261999999"), ("Bosch software number", "1037888888")}
    # a calibration ID read from the car, found where it is
    img2 = bytearray(img)
    img2[0x3800:0x3810] = b"ZZCAL-0001\x00\x00\x00\x00\x00\x00"
    found = [h for h in fw.identifiers(bytes(img2), known=("ZZCAL-0001",)) if h.kind.startswith("calibration")]
    assert [(h.offset, h.text) for h in found] == [(0x3800, "ZZCAL-0001")]


def test_numbers_that_are_not_identifiers():
    hits = {(h.kind, h.text) for h in fw.identifiers(b"x 12345678901234 0281 9 v12 x")}
    assert not hits


# --- CRC ---
def test_crc32_check_values():
    assert fw.crc32(b"123456789") == 0xCBF43926                       # CRC-32/ISO-HDLC check value
    assert fw.crc32(b"123456789", xorout=0) == 0x340BC6D9             # CRC-32/JAMCRC check value
    data = bytes(synthetic_image(0x800, seed=3))
    assert fw.crc32(data) == zlib.crc32(data)
    for init in (0, 0xFADECAFE, 0x12345678):
        assert fw.crc32(data, init) == bitwise_crc32(data, init, 0xFFFFFFFF)


def test_cvn_matches_whole_image_and_ranges():
    data = bytes(synthetic_image())
    whole = f"{fw.crc32(data):08X}"
    part = fw.crc32(data[0x1000:0x2000])
    swapped = f"{int.from_bytes(part.to_bytes(4, 'big'), 'little'):08X}"
    lines = fw.cvn_matches({"all": data, "1000-1FFF": data[0x1000:0x2000]}, [whole, swapped, "00000000"])
    assert any(whole in ln and "over all" in ln and "unverified" in ln for ln in lines)
    assert any(swapped in ln and "bytes reversed" in ln and "1000-1FFF" in ln for ln in lines)
    assert not any("00000000" in ln for ln in lines)


def test_info_with_a_snapshot_cvn_and_range(tmp_path, capsys):
    img = synthetic_image()
    img[0x3800:0x3810] = b"ZZCAL-0001\x00\x00\x00\x00\x00\x00"
    src = tmp_path / "synthetic.hex"
    src.write_text(fw.write_ihex([(0x80000, bytes(img))]))
    cvn = f"{fw.crc32(bytes(img[0x1000:0x2000])):08X}"
    snap = tmp_path / "snap.json"
    snap.write_text(json.dumps({"kind": "ecu-identity", "source": "synthetic",
                                "ecus": [{"can_id": "7E8", "calibration_ids": ["ZZCAL-0001", "ZZCAL-0002"],
                                          "cvns": [cvn, "0BADF00D"]}]}))
    assert cli.main(["fw", "info", str(src), "--snapshot", str(snap), "--range", "81000-81FFF"]) == 0
    out = capsys.readouterr().out
    assert "Intel HEX" in out and "0x00080000-0x00083FFF (16384 bytes)" in out
    assert "SHA-256" in out and "MD5" in out
    assert "0x00083800  calibration ID from the car" in out
    assert "'ZZCAL-0002' from the car: not in this file" in out
    assert f"CVN {cvn} = CRC-32 over 0x00081000-0x00081FFF" in out
    assert "CVN 0BADF00D: no match" in out
    assert cli.main(["fw", "info", str(src), "--range", "90000-90FFF"]) == 2


# --- compare ---
def test_diff_regions_and_gap():
    a = bytes(1000)
    b = bytearray(a)
    b[10] = 1
    b[20] = 1            # 10 apart: joined with the default gap
    b[500:504] = b"\x01\x02\x03\x04"
    assert fw.diff_regions(a, bytes(b)) == [(10, 21), (500, 504)]
    assert fw.diff_regions(a, bytes(b), gap=1) == [(10, 11), (20, 21), (500, 504)]
    assert fw.diff_regions(a, a) == []


def test_compare_command(tmp_path, capsys):
    a = synthetic_image()
    b = bytearray(a)
    b[0x200:0x20B] = b"03L906018YY"
    b[0x1100:0x1104] = b"\x00\x00\x00\x00"
    fa, fb = tmp_path / "a.bin", tmp_path / "b.bin"
    fa.write_bytes(bytes(a))
    fb.write_bytes(bytes(b) + b"\x00" * 16)
    assert cli.main(["fw", "compare", str(fa), str(fb)]) == 0
    out = capsys.readouterr().out
    assert "Lengths differ: 16384 and 16400" in out
    assert "2 region(s)" in out
    assert "0x00000209-0x0000020A" in out and "0x00001100-0x00001103" in out
    assert "  - 0x00000200  03L906018ZZ EDC17C99 " in out and "  + 0x00000200  03L906018YY EDC17C99 " in out
    assert "\n  A 00000200  30 33 4C" in out
    fb.write_bytes(bytes(a))
    assert cli.main(["fw", "compare", str(fa), str(fb)]) == 0
    assert "Identical images." in capsys.readouterr().out


# --- convert ---
def test_convert_round_trips(tmp_path, capsys):
    img = bytes(synthetic_image())
    raw = tmp_path / "a.bin"
    raw.write_bytes(img)
    hexf, srec, back = tmp_path / "a.hex", tmp_path / "a.s37", tmp_path / "back.bin"
    assert cli.main(["fw", "convert", str(raw), str(hexf), "--base", "1000000"]) == 0
    assert fw.parse_ihex(hexf.read_text()) == [(0x1000000, img)]
    assert cli.main(["fw", "convert", str(hexf), str(srec)]) == 0
    assert fw.parse_srec(srec.read_text())[0] == [(0x1000000, img)]
    assert cli.main(["fw", "convert", str(srec), str(back)]) == 0
    assert back.read_bytes() == img
    out = capsys.readouterr().out
    assert "0x01000000-0x01003FFF (16384 bytes)" in out and "first byte is address 0x01000000" in out
    # a range, and refusing to overwrite
    part = tmp_path / "part.bin"
    assert cli.main(["fw", "convert", str(hexf), str(part), "--range", "1001000-1001FFF"]) == 0
    assert part.read_bytes() == img[0x1000:0x2000]
    assert cli.main(["fw", "convert", str(hexf), str(part)]) == 2
    assert "exists" in capsys.readouterr().err
    assert cli.main(["fw", "convert", str(hexf), str(tmp_path / "x.dat")]) == 2


def test_convert_hex_with_gaps_to_binary_fills(tmp_path):
    src = tmp_path / "g.hex"
    src.write_text(fw.write_ihex([(0x10, b"\x01"), (0x14, b"\x02")]))
    dst = tmp_path / "g.bin"
    assert cli.main(["fw", "convert", str(src), str(dst), "--fill", "00"]) == 0
    assert dst.read_bytes() == b"\x01\x00\x00\x00\x02"
