"""Offline firmware and calibration file analysis (ADR-0042): `fw info`, `fw compare`, `fw convert`.

Works on files only; nothing here talks to a vehicle or an adapter. Firmware files stay outside the repo
(docs/security.md); the tests build synthetic ones.

- Readers and writers for Intel HEX and Motorola S-records, written here (no library).
- Format detection: raw binary, Intel HEX, S-record, ODX (ODX-F flash data listed; blocks that are inline,
  neither encrypted nor compressed, are unpacked), VW/Audi FRF (encrypted: named, not opened), VW/Audi SGO
  (named, not opened), ZIP and gzip.
- Entropy per block, printable strings, identifiers that look like part, hardware and software numbers.
- CRC-32 (the common IEEE 802.3 one) over the image or address ranges, compared with CVNs read from a car.
  A maker's CVN algorithm and the ranges it covers are not public: a match says the method fits, no match
  says nothing.
"""

import hashlib
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass, field
from pathlib import Path

# -- images: segments of (address, bytes) ---------------------------------------------------------------

Segment = tuple[int, bytes]


def merge(segments: list[Segment]) -> list[Segment]:
    """Sorted, with touching segments joined. Overlapping data is refused (two values for one address)."""
    out: list[tuple[int, bytearray]] = []
    for addr, data in sorted((a, d) for a, d in segments if d):
        if out and addr < out[-1][0] + len(out[-1][1]):
            raise ValueError(f"data overlaps at 0x{addr:08X}")
        if out and addr == out[-1][0] + len(out[-1][1]):
            out[-1][1].extend(data)
        else:
            out.append((addr, bytearray(data)))
    return [(a, bytes(d)) for a, d in out]


def ranges_text(segments: list[Segment]) -> list[str]:
    return [f"0x{a:08X}-0x{a + len(d) - 1:08X} ({len(d)} bytes)" for a, d in segments]


def to_binary(segments: list[Segment], fill: int = 0xFF) -> tuple[int, bytes]:
    """The image as one block from the lowest to the highest address, gaps filled. Returns (base, data)."""
    segments = merge(segments)
    if not segments:
        return 0, b""
    base = segments[0][0]
    out = bytearray([fill]) * (segments[-1][0] + len(segments[-1][1]) - base)
    for addr, data in segments:
        out[addr - base: addr - base + len(data)] = data
    return base, bytes(out)


def clip(segments: list[Segment], ranges: list[tuple[int, int]]) -> list[Segment]:
    """Only the bytes inside the inclusive address ranges."""
    out = []
    for addr, data in segments:
        for lo, hi in ranges:
            s, e = max(addr, lo), min(addr + len(data) - 1, hi)
            if s <= e:
                out.append((s, data[s - addr: e - addr + 1]))
    return merge(out)


def parse_range(text: str) -> tuple[int, int]:
    """"8000-FFFF" or "0x8000-0xFFFF": an inclusive address range, hex."""
    lo, sep, hi = text.partition("-")
    try:
        a, b = int(lo, 16), int(hi, 16) if sep else None
    except ValueError:
        raise ValueError(f"not a range: {text!r} (hex START-END, e.g. 8000-FFFF)") from None
    if b is None or b < a:
        raise ValueError(f"not a range: {text!r} (hex START-END, END not below START)")
    return a, b


# -- Intel HEX ------------------------------------------------------------------------------------------
# Record: ':' count(1) address(2) type(1) data(count) checksum(1); the checksum makes the byte sum 0 mod
# 256. Types: 00 data, 01 end, 02 extended segment address (x16), 03 start segment address, 04 extended
# linear address (upper 16 bits), 05 start linear address. Intel, "Hexadecimal Object File Format
# Specification", revision A, 1988.

def parse_ihex(text: str) -> list[Segment]:
    segments, upper, ended = [], 0, False
    for n, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        if ended:
            raise ValueError(f"Intel HEX line {n}: data after the end record")
        if not line.startswith(":"):
            raise ValueError(f"Intel HEX line {n}: does not start with ':'")
        try:
            rec = bytes.fromhex(line[1:])
        except ValueError:
            raise ValueError(f"Intel HEX line {n}: not hex") from None
        if len(rec) < 5 or len(rec) != rec[0] + 5:
            raise ValueError(f"Intel HEX line {n}: length does not match its count byte")
        if sum(rec) & 0xFF:
            raise ValueError(f"Intel HEX line {n}: checksum wrong")
        count, offset, rtype, data = rec[0], int.from_bytes(rec[1:3], "big"), rec[3], rec[4:-1]
        if rtype == 0x00:
            segments.append((upper + offset, data))
        elif rtype == 0x01:
            ended = True
        elif rtype == 0x02 and count == 2:
            upper = int.from_bytes(data, "big") << 4
        elif rtype == 0x04 and count == 2:
            upper = int.from_bytes(data, "big") << 16
        elif rtype in (0x03, 0x05):
            pass                                      # start address: not part of the image
        else:
            raise ValueError(f"Intel HEX line {n}: unknown record type {rtype:02X}")
    return merge(segments)


def _ihex_line(offset: int, rtype: int, data: bytes) -> str:
    rec = bytes([len(data)]) + offset.to_bytes(2, "big") + bytes([rtype]) + data
    return ":" + (rec + bytes([-sum(rec) & 0xFF])).hex().upper()


def write_ihex(segments: list[Segment], width: int = 16) -> str:
    lines, upper = [], 0
    for addr, data in merge(segments):
        if addr + len(data) > 1 << 32:
            raise ValueError("Intel HEX addresses stop at 0xFFFFFFFF")
        pos = 0
        while pos < len(data):
            a = addr + pos
            if a >> 16 != upper:
                upper = a >> 16
                lines.append(_ihex_line(0, 0x04, upper.to_bytes(2, "big")))
            n = min(width, len(data) - pos, 0x10000 - (a & 0xFFFF))
            lines.append(_ihex_line(a & 0xFFFF, 0x00, data[pos: pos + n]))
            pos += n
    lines.append(":00000001FF")
    return "\n".join(lines) + "\n"


# -- Motorola S-records ---------------------------------------------------------------------------------
# Record: 'S' type count(1) address(2/3/4) data checksum(1); count covers address, data and checksum; the
# checksum is the ones' complement of the low byte of the sum of count, address and data. S0 header, S1/S2/S3
# data with 16/24/32-bit addresses, S5/S6 record count, S7/S8/S9 start address and end. Motorola M68000
# Family Programmer's Reference Manual, appendix C.

_SREC_ADDR = {"0": 2, "1": 2, "2": 3, "3": 4, "5": 2, "6": 3, "7": 4, "8": 3, "9": 2}


def parse_srec(text: str) -> tuple[list[Segment], str]:
    """The image, and the S0 header as text."""
    segments, header, count = [], "", 0
    for n, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        if len(line) < 4 or line[0] != "S" or line[1] not in _SREC_ADDR:
            raise ValueError(f"S-record line {n}: not an S0-S3 or S5-S9 record")
        try:
            rec = bytes.fromhex(line[2:])
        except ValueError:
            raise ValueError(f"S-record line {n}: not hex") from None
        alen = _SREC_ADDR[line[1]]
        if len(rec) != rec[0] + 1 or rec[0] < alen + 1:
            raise ValueError(f"S-record line {n}: length does not match its count byte")
        if (sum(rec[:-1]) & 0xFF) ^ 0xFF != rec[-1]:
            raise ValueError(f"S-record line {n}: checksum wrong")
        addr, data = int.from_bytes(rec[1: 1 + alen], "big"), rec[1 + alen: -1]
        if line[1] == "0":
            header = "".join(chr(b) for b in data if 0x20 <= b < 0x7F)
        elif line[1] in "123":
            segments.append((addr, data))
            count += 1
        elif line[1] in "56" and addr != count:
            raise ValueError(f"S-record line {n}: count record says {addr} data records, there are {count}")
    return merge(segments), header


def _srec_line(t: str, addr: int, alen: int, data: bytes) -> str:
    body = addr.to_bytes(alen, "big") + data
    rec = bytes([len(body) + 1]) + body
    return f"S{t}" + (rec + bytes([(sum(rec) & 0xFF) ^ 0xFF])).hex().upper()


def write_srec(segments: list[Segment], width: int = 16, header: str = "") -> str:
    segments = merge(segments)
    top = max((a + len(d) - 1 for a, d in segments), default=0)
    if top >= 1 << 32:
        raise ValueError("S-record addresses stop at 0xFFFFFFFF")
    t, alen, end = ("1", 2, "9") if top < 1 << 16 else ("2", 3, "8") if top < 1 << 24 else ("3", 4, "7")
    lines = [_srec_line("0", 0, 2, header.encode("ascii", "replace")[:60])]
    count = 0
    for addr, data in segments:
        for pos in range(0, len(data), width):
            lines.append(_srec_line(t, addr + pos, alen, data[pos: pos + width]))
            count += 1
    if count <= 0xFFFF:
        lines.append(_srec_line("5", count, 2, b""))
    elif count <= 0xFFFFFF:
        lines.append(_srec_line("6", count, 3, b""))
    lines.append(_srec_line(end, 0, {"9": 2, "8": 3, "7": 4}[end], b""))
    return "\n".join(lines) + "\n"


# -- ODX (ASAM MCD-2D, ISO 22901-1) -----------------------------------------------------------------------
# An ODX file is XML. Flash data (ODX-F) sits in FLASHDATA elements: inline (INTERN-FLASHDATA, a DATA
# element) or in a separate file (EXTERN-FLASHDATA, DATAFILE); DATAFORMAT SELECTION says BINARY (the DATA
# text is hex), INTEL-HEX, MOTOROLA-S or USER-DEFINED; ENCRYPT-COMPRESS-METHOD names the maker's encryption
# or compression, which is not public. Element names as the standard's public descriptions give them; not
# yet checked against a real VW/Audi file.

@dataclass
class OdxBlock:
    id: str
    name: str
    kind: str                 # INTERN-FLASHDATA, EXTERN-FLASHDATA, or the tag's type
    dataformat: str
    method: str | None        # ENCRYPT-COMPRESS-METHOD, None when absent
    data: str | None          # inline DATA text
    datafile: str | None

    def plain(self) -> bool:
        return self.method is None and self.data is not None and self.dataformat in ("BINARY", "INTEL-HEX",
                                                                                     "MOTOROLA-S")

    def image(self) -> list[Segment]:
        if not self.plain():
            raise ValueError(f"ODX block {self.id}: " + self.why_not())
        if self.dataformat == "BINARY":
            return [(0, bytes.fromhex("".join(self.data.split())))]
        if self.dataformat == "INTEL-HEX":
            return parse_ihex(self.data)
        return parse_srec(self.data)[0]

    def why_not(self) -> str:
        if self.method is not None:
            return f"encrypted or compressed (ENCRYPT-COMPRESS-METHOD {self.method!r}, not public): not unpacked"
        if self.data is None:
            return f"data in a separate file ({self.datafile or 'not named'}): not unpacked"
        return f"data format {self.dataformat!r}: not unpacked"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def odx_blocks(data: bytes) -> list[OdxBlock]:
    root = ET.fromstring(data)
    out = []
    for el in root.iter():
        if _local(el.tag) != "FLASHDATA":
            continue
        kids = {_local(k.tag): k for k in el}
        kind = next((v for k, v in el.attrib.items() if _local(k) == "type"), "FLASHDATA")
        fmt = kids.get("DATAFORMAT")
        ecm = kids.get("ENCRYPT-COMPRESS-METHOD")
        out.append(OdxBlock(
            id=el.get("ID", "?"), name=(kids["SHORT-NAME"].text or "").strip() if "SHORT-NAME" in kids else "",
            kind=kind, dataformat=(fmt.get("SELECTION") if fmt is not None else None) or "BINARY",
            method=None if ecm is None else (ecm.text or "").strip(),
            data=kids["DATA"].text or "" if "DATA" in kids else None,
            datafile=(kids["DATAFILE"].text or "").strip() if "DATAFILE" in kids else None))
    return out


# -- format detection -----------------------------------------------------------------------------------

@dataclass
class Format:
    kind: str                 # raw, ihex, srec, odx, frf, sgo, zip, gzip
    description: str
    notes: list[str] = field(default_factory=list)


def _text_lines(data: bytes) -> list[str] | None:
    if not data or len(data) > 256 << 20:
        return None
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError:
        return None
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


def detect(data: bytes, name: str = "") -> Format:
    ext = Path(name).suffix.lower()
    if ext == ".frf":
        return Format("frf", "VW/Audi flash container (.frf, an ODIS flash file)",
                      ["encrypted; the format is not public: not opened (known by its file name only)"])
    if ext == ".sgo":
        return Format("sgo", "VW/Audi flash container (.sgo, the older VAS flash file)",
                      ["no public description of the format: not opened (known by its file name only)"])
    if data[:4] == b"PK\x03\x04":
        return Format("zip", "ZIP archive", ["not opened: unpack it and run `fw info` on what is inside"])
    if data[:2] == b"\x1f\x8b":
        return Format("gzip", "gzip-compressed file", ["not opened: unpack it and run `fw info` on the result"])
    head = data[:4096].lstrip(b"\xef\xbb\xbf \t\r\n")
    if head.startswith(b"<") and re.search(rb"<(?:\w+:)?ODX[\s>]", head):
        return Format("odx", "ODX file (ASAM MCD-2D, ISO 22901-1)" +
                      (", with flash data (ODX-F)" if re.search(rb"<(?:\w+:)?FLASH[\s>]", data) else ""))
    lines = _text_lines(data)
    if lines:
        if all(ln.startswith(":") for ln in lines):
            parse_ihex("\n".join(lines))
            return Format("ihex", "Intel HEX")
        if all(len(ln) > 1 and ln[0] == "S" and ln[1] in _SREC_ADDR for ln in lines):
            return Format("srec", "Motorola S-record")
    return Format("raw", "raw binary (no container recognised)")


def load_image(path: str | Path, base: int = 0) -> tuple[Format, list[Segment], str]:
    """A file as an image. Raw files start at `base`. Returns (format, segments, header or "")."""
    data = Path(path).read_bytes()
    fmt = detect(data, str(path))
    if fmt.kind == "ihex":
        return fmt, parse_ihex(data.decode("ascii")), ""
    if fmt.kind == "srec":
        segs, header = parse_srec(data.decode("ascii"))
        return fmt, segs, header
    if fmt.kind == "raw":
        return fmt, [(base, data)] if data else [], ""
    raise ValueError(f"{path}: {fmt.description}: " + "; ".join(fmt.notes or ["use `fw info` on it"]))


# -- entropy --------------------------------------------------------------------------------------------

HIGH_ENTROPY = 7.5        # bits per byte; compressed and encrypted data sits near 8, code and tables lower


def entropy(data: bytes) -> float:
    if not data:
        return 0.0
    n = len(data)
    return -sum(c / n * math.log2(c / n) for c in (data.count(bytes([b])) for b in set(data)))


def block_class(block: bytes) -> str:
    if block.count(block[:1]) == len(block):
        return f"fill 0x{block[0]:02X}"
    return "high (compressed or encrypted?)" if entropy(block) >= HIGH_ENTROPY else "normal"


def entropy_map(data: bytes, base: int = 0, size: int = 4096) -> list[tuple[int, int, str, float]]:
    """Runs of blocks of the same class: (start address, length, class, mean entropy)."""
    out: list[list] = []
    for off in range(0, len(data), size):
        block = data[off: off + size]
        cls, h = block_class(block), entropy(block)
        if out and out[-1][2] == cls:
            out[-1][1] += len(block)
            out[-1][3].append(h)
        else:
            out.append([base + off, len(block), cls, [h]])
    return [(a, n, c, sum(hs) / len(hs)) for a, n, c, hs in out]


# -- strings and identifiers ----------------------------------------------------------------------------

def strings(data: bytes, min_len: int = 6) -> list[tuple[int, str]]:
    return [(m.start(), m.group().decode("ascii"))
            for m in re.finditer(rb"[\x20-\x7e]{%d,}" % min_len, data)]


# (kind, pattern, source). The formats come from the sources named; the expressions are written here.
OPENREMAP = "OpenRemap (v-arapidis/openremap-core, MIT), manufacturers/bosch/me7 and edc17 patterns.py"
IDENTIFIERS = [
    ("Bosch hardware number", re.compile(r"(?<!\d)02[68]1\d{6}(?=(?:1037|1039|1277)\d{6,10}(?!\d)|(?!\d))"),
     "Bosch repair service (10 digits from 0261 or 0281 on the unit's label); " + OPENREMAP),
    ("Bosch software number", re.compile(r"(?:(?<!\d)|(?<=02[68]1\d{6}))(?:1037|1039|1277)\d{6,10}(?!\d)"),
     OPENREMAP),
    ("Bosch ECU family", re.compile(r"(?<![A-Z0-9])(?:MEDC17|EDC17|MED17|ME17|MED9|EDC16|EDC15|ME7|MD1)"
                                    r"[A-Z0-9.]*"), OPENREMAP),
    ("VW/Audi part number", re.compile(r"(?<![A-Z0-9])\d[0-9A-Z]{2} ?\d{3} ?\d{3}(?: ?[A-Z]{1,2})?(?![A-Z0-9])"),
     OPENREMAP + " (VAG part number: 3 characters, then 3 and 3 digits, then up to 2 letters, e.g. 03L906018)"),
    ("version (generic)", re.compile(r"(?<![A-Za-z0-9])[Vv]\d+\.\d+(?:\.\d+)*"), "generic pattern, no maker source"),
]


@dataclass
class Hit:
    offset: int
    kind: str
    text: str


def identifiers(data: bytes, min_len: int = 6, known: tuple[str, ...] = ()) -> list[Hit]:
    """Strings that look like identifiers, and every place a `known` string (a calibration ID read from
    the car) occurs."""
    hits = []
    for off, s in strings(data, min(min_len, 4)):
        for kind, rx, _src in IDENTIFIERS:
            hits += [Hit(off + m.start(), kind, m.group().strip()) for m in rx.finditer(s)]
    for k in dict.fromkeys(k for k in known if k):
        hits += [Hit(m.start(), "calibration ID from the car", k) for m in re.finditer(re.escape(k.encode()), data)]
    return sorted(hits, key=lambda h: (h.offset, h.kind))


# -- CRC-32 and CVNs ------------------------------------------------------------------------------------
# CRC-32 as in IEEE 802.3, zlib and PKZIP: polynomial 04C11DB7 reflected (EDB88320), register starts at
# FFFFFFFF, result XORed with FFFFFFFF; check value of "123456789" is CBF43926 (Greg Cook's CRC catalogue,
# reveng.sourceforge.io, "CRC-32/ISO-HDLC"). The CVN (SAE J1979 / ISO 15031-5 service 09 infotype 06) is 4
# bytes per calibration; the standard leaves its algorithm to the maker. Bosch MED17/EDC17 tools describe
# it as a CRC-32 over regions found in the file (ConnorHowell/medc17-checksum-tool, MIT), with no public
# parameters: so a match here is unverified, and no match proves nothing.

def crc32(data: bytes, init: int = 0xFFFFFFFF, xorout: int = 0xFFFFFFFF) -> int:
    reg = zlib.crc32(data, init ^ 0xFFFFFFFF) ^ 0xFFFFFFFF
    return reg ^ xorout


def crc_candidates(data: bytes, init: int = 0xFFFFFFFF) -> dict[str, int]:
    v = crc32(data, init)
    return {"CRC-32": v, "CRC-32 bytes reversed": int.from_bytes(v.to_bytes(4, "big"), "little"),
            "CRC-32 without the final XOR": v ^ 0xFFFFFFFF}


def cvn_matches(regions: dict[str, bytes], cvns: list[str], init: int = 0xFFFFFFFF) -> list[str]:
    out = []
    wanted = {c.upper().replace(" ", ""): c for c in cvns}
    for where, data in regions.items():
        for method, v in crc_candidates(data, init).items():
            if f"{v:08X}" in wanted:
                out.append(f"CVN {v:08X} = {method} over {where} (unverified: the maker's method is not public)")
    return out


def snapshot_ids(path: str | Path) -> tuple[list[str], list[str]]:
    """Calibration IDs and CVNs from an `ecus --save` snapshot. Nothing else is read from it."""
    doc = json.loads(Path(path).read_text())
    if not isinstance(doc, dict) or doc.get("kind") != "ecu-identity":
        raise ValueError(f"{path} is not an `ecus --save` snapshot")
    cals = [c for e in doc.get("ecus", []) for c in (e.get("calibration_ids") or [])]
    cvns = [c for e in doc.get("ecus", []) for c in (e.get("cvns") or [])]
    return cals, cvns


# -- compare --------------------------------------------------------------------------------------------

def diff_regions(a: bytes, b: bytes, gap: int = 16) -> list[tuple[int, int]]:
    """Differing byte ranges (start, end exclusive) over the common length; ranges less than `gap` apart are
    joined. Bytes past the shorter file are not included: say that separately."""
    n, out, step = min(len(a), len(b)), [], 256
    for off in range(0, n, step):
        if a[off: off + step] == b[off: off + step]:
            continue
        for i in range(off, min(off + step, n)):
            if a[i] != b[i]:
                if out and i - out[-1][1] < gap:
                    out[-1][1] = i + 1
                else:
                    out.append([i, i + 1])
    return [(s, e) for s, e in out]


def hex_rows(data: bytes, start: int, end: int, base: int = 0) -> list[str]:
    rows = []
    for row in range(start - start % 16, end, 16):
        chunk = data[row: row + 16]
        text = "".join(chr(c) if 0x20 <= c < 0x7F else "." for c in chunk)
        rows.append(f"{base + row:08X}  {chunk.hex(' ').upper():<47}  |{text}|")
    return rows


def changed_strings(a: bytes, b: bytes, min_len: int = 6) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    """Strings only in A (removed) and only in B (added), by text."""
    sa, sb = strings(a, min_len), strings(b, min_len)
    ta, tb = {t for _, t in sa}, {t for _, t in sb}
    return [(o, t) for o, t in sa if t not in tb], [(o, t) for o, t in sb if t not in ta]


# -- the `fw` command -----------------------------------------------------------------------------------

def add_parser(sub):
    """The `fw` parser; returns its subparsers so `fw read` (flash.py, ADR-0043: the one that talks to a
    module) can be added next to the offline actions here."""
    p = sub.add_parser("fw", help="firmware and calibration files: info, compare, convert (offline); read "
                       "(a module's memory)")
    a = p.add_subparsers(dest="action", required=True)
    i = a.add_parser("info", help="size, hashes, format, entropy per block, identifiers, CRC-32 against CVNs")
    i.add_argument("file")
    i.add_argument("--base", default="0", metavar="HEX", help="load address of a raw file (default 0)")
    i.add_argument("--block", type=int, default=4096, help="entropy block size in bytes (default 4096)")
    i.add_argument("--min-len", type=int, default=6, help="shortest printable string (default 6)")
    i.add_argument("--strings", action="store_true", help="list every printable string, not only identifiers")
    i.add_argument("--range", action="append", default=[], metavar="START-END",
                   help="also a CRC-32 over this address range, hex, inclusive (repeatable)")
    i.add_argument("--crc-init", default="FFFFFFFF", metavar="HEX", help="CRC-32 start value (default FFFFFFFF)")
    i.add_argument("--cvn", action="append", default=[], metavar="HEX", help="a CVN to look for (repeatable)")
    i.add_argument("--calid", action="append", default=[], metavar="TEXT",
                   help="a calibration ID to look for in the file (repeatable)")
    i.add_argument("--snapshot", metavar="FILE", help="an `ecus --save` snapshot: its calibration IDs and CVNs")
    c = a.add_parser("compare", help="two files: length, differing regions, a hex view, strings that changed")
    c.add_argument("a")
    c.add_argument("b")
    c.add_argument("--regions", type=int, default=10, help="regions shown in hex (default 10)")
    c.add_argument("--rows", type=int, default=4, help="hex rows per region at most (default 4)")
    c.add_argument("--gap", type=int, default=16, help="join differences closer than this many bytes (default 16)")
    c.add_argument("--min-len", type=int, default=6, help="shortest printable string (default 6)")
    v = a.add_parser("convert", help="Intel HEX or S-record to raw binary and back, or a plain ODX block out")
    v.add_argument("src")
    v.add_argument("dst")
    v.add_argument("--to", choices=("bin", "ihex", "srec"), help="output format (default: from DST's extension)")
    v.add_argument("--base", default="0", metavar="HEX", help="load address of a raw input (default 0)")
    v.add_argument("--range", action="append", default=[], metavar="START-END",
                   help="only this address range, hex, inclusive (repeatable)")
    v.add_argument("--fill", default="FF", metavar="HEX", help="byte for gaps in a binary output (default FF)")
    v.add_argument("--odx-block", metavar="ID", help="with an ODX input: the FLASHDATA block to take out")
    v.add_argument("--force", action="store_true", help="overwrite DST")
    return a


def command(args) -> int:
    try:
        return {"info": _info, "compare": _compare, "convert": _convert}[args.action](args)
    except (OSError, ValueError, ET.ParseError) as e:
        print(f"obd2tool: {e}", file=sys.stderr)
        return 2


def _hex(text: str) -> int:
    return int(text, 16)


def _info(args) -> int:
    path = Path(args.file)
    raw = path.read_bytes()
    print(f"File     {path.name}")
    print(f"Size     {len(raw)} bytes (0x{len(raw):X})")
    print(f"SHA-256  {hashlib.sha256(raw).hexdigest()}")
    print(f"MD5      {hashlib.md5(raw).hexdigest()}")
    fmt = detect(raw, str(path))
    print(f"Format   {fmt.description}")
    for note in fmt.notes:
        print(f"         {note}")
    if fmt.kind == "odx":
        return _odx_info(raw)
    if fmt.kind not in ("raw", "ihex", "srec"):
        _entropy_lines(raw, 0, args.block)
        return 0
    _, segments, header = load_image(path, _hex(args.base))
    if header:
        print(f"Header   {header!r}")
    if fmt.kind != "raw":
        print("Ranges   " + "\n         ".join(ranges_text(segments) or ["(no data)"]))
    base, image = to_binary(segments)
    if fmt.kind != "raw":
        print(f"Image    {len(image)} bytes from 0x{base:08X}, gaps filled with FF; "
              f"SHA-256 {hashlib.sha256(image).hexdigest()}")
    _entropy_lines(image, base, args.block)

    cals, cvns = list(args.calid), list(args.cvn)
    if args.snapshot:
        s_cals, s_cvns = snapshot_ids(args.snapshot)
        cals, cvns = cals + s_cals, cvns + s_cvns
    hits = identifiers(image, args.min_len, tuple(cals))
    print("\nIdentifiers" + ("" if hits else ": none found"))
    for h in hits:
        print(f"  0x{base + h.offset:08X}  {h.kind:28} {h.text}")
    for c in dict.fromkeys(cals):
        if not any(h.text == c and h.kind.startswith("calibration") for h in hits):
            print(f"  calibration ID {c!r} from the car: not in this file")
    if args.strings:
        print("\nStrings")
        for off, s in strings(image, args.min_len):
            print(f"  0x{base + off:08X}  {s}")

    init = _hex(args.crc_init)
    regions = {"the whole image": image}
    for r in args.range:
        lo, hi = parse_range(r)
        part = clip(segments, [(lo, hi)])
        if not part:
            raise ValueError(f"range {r}: no data there")
        regions[f"0x{lo:08X}-0x{hi:08X}"] = to_binary(part)[1]
    print(f"\nCRC-32 (IEEE 802.3, start 0x{init:08X})")
    for where, data in regions.items():
        print(f"  {where:28} " + "  ".join(f"{m} {v:08X}" for m, v in crc_candidates(data, init).items()))
    if cvns:
        found = cvn_matches(regions, cvns, init)
        for line in found:
            print(f"  {line}")
        hit = {line.split()[1] for line in found}
        for c in dict.fromkeys(cvns):
            if c.upper() not in hit:
                print(f"  CVN {c}: no match (the maker's algorithm or ranges may differ; not public)")
    return 0


def _entropy_lines(data: bytes, base: int, size: int) -> None:
    print(f"\nEntropy per {size}-byte block (bits per byte; {HIGH_ENTROPY}+ is high)")
    for addr, n, cls, h in entropy_map(data, base, size):
        print(f"  0x{addr:08X}-0x{addr + n - 1:08X}  {h:4.2f}  {cls}")


def _odx_info(raw: bytes) -> int:
    blocks = odx_blocks(raw)
    print(f"\nFlash data blocks: {len(blocks) or 'none'}")
    for b in blocks:
        size = f"{len(''.join(b.data.split())) // 2} bytes as hex text" if b.data is not None else "no inline data"
        state = "plain: `fw convert --odx-block` takes it out" if b.plain() else b.why_not()
        print(f"  {b.id} {b.name!r}: {b.kind}, {b.dataformat}, {size}; {state}")
    return 0


def _out_kind(args) -> str:
    if args.to:
        return args.to
    ext = Path(args.dst).suffix.lower()
    for kind, exts in (("bin", (".bin",)), ("ihex", (".hex", ".ihex", ".ihx")),
                       ("srec", (".s19", ".s28", ".s37", ".srec", ".mot"))):
        if ext in exts:
            return kind
    raise ValueError(f"can't tell the output format from {args.dst!r}: use --to bin|ihex|srec")


def _convert(args) -> int:
    dst = Path(args.dst)
    if dst.exists() and not args.force:
        raise ValueError(f"{dst} exists (use --force to overwrite)")
    kind = _out_kind(args)
    raw = Path(args.src).read_bytes()
    fmt = detect(raw, args.src)
    if fmt.kind == "odx":
        if not args.odx_block:
            raise ValueError("an ODX input needs --odx-block ID (see `fw info`)")
        block = next((b for b in odx_blocks(raw) if args.odx_block in (b.id, b.name)), None)
        if block is None:
            raise ValueError(f"no FLASHDATA block {args.odx_block!r}")
        segments = merge([(a + _hex(args.base), d) for a, d in block.image()])
    else:
        _, segments, _ = load_image(args.src, _hex(args.base))
    if args.range:
        segments = clip(segments, [parse_range(r) for r in args.range])
    if not segments:
        raise ValueError("no data to write")
    print(f"From  {fmt.description}: " + ", ".join(ranges_text(segments)))
    if kind == "bin":
        base, data = to_binary(segments, _hex(args.fill))
        dst.write_bytes(data)
        print(f"To    raw binary {dst}: {len(data)} bytes; its first byte is address 0x{base:08X}"
              + (f"; gaps filled with {args.fill.upper()}" if len(segments) > 1 else ""))
    else:
        dst.write_text(write_ihex(segments) if kind == "ihex" else write_srec(segments))
        print(f"To    {'Intel HEX' if kind == 'ihex' else 'Motorola S-record'} {dst}: "
              + ", ".join(ranges_text(segments)))
    return 0


def _compare(args) -> int:
    pa, pb = Path(args.a), Path(args.b)
    fa, sa, _ = load_image(pa)
    fb, sb, _ = load_image(pb)
    ba, a = to_binary(sa)
    bb, b = to_binary(sb)
    print(f"A  {pa.name}: {fa.description}, {len(a)} bytes from 0x{ba:08X}, SHA-256 {hashlib.sha256(a).hexdigest()}")
    print(f"B  {pb.name}: {fb.description}, {len(b)} bytes from 0x{bb:08X}, SHA-256 {hashlib.sha256(b).hexdigest()}")
    if ba != bb:
        print("The images start at different addresses; compared by offset from each start")
    if a == b:
        print("Identical images.")
        return 0
    print("Same length." if len(a) == len(b) else
          f"Lengths differ: {len(a)} and {len(b)}; the last {abs(len(a) - len(b))} bytes of the longer one "
          "are not compared")
    regions = diff_regions(a, b, args.gap)
    changed = sum(1 for s, e in regions for i in range(s, e) if a[i] != b[i])
    print(f"{changed} bytes differ, in {len(regions)} region(s) (differences under {args.gap} bytes apart joined)")
    for n, (s, e) in enumerate(regions, 1):
        print(f"  {n:4}  0x{ba + s:08X}-0x{ba + e - 1:08X}  {e - s} bytes")
        if n >= 200 and len(regions) > 200:
            print(f"  ... {len(regions) - 200} more")
            break
    for n, (s, e) in enumerate(regions[: args.regions], 1):
        print(f"\nRegion {n}: 0x{ba + s:08X}-0x{ba + e - 1:08X}")
        ra, rb = hex_rows(a, s, e, ba), hex_rows(b, s, e, ba)
        for x, y in list(zip(ra, rb))[: args.rows]:
            print(f"  A {x}\n  B {y}")
        if len(ra) > args.rows:
            print(f"  ... {len(ra) - args.rows} more rows")
    gone, new = changed_strings(a, b, args.min_len)
    print("\nStrings that changed" + ("" if gone or new else ": none"))
    for off, t in gone:
        print(f"  - 0x{ba + off:08X}  {t}")
    for off, t in new:
        print(f"  + 0x{bb + off:08X}  {t}")
    return 0
