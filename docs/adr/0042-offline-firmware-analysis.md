# ADR-0042: Offline firmware and calibration file analysis: `fw info`, `fw compare`, `fw convert`
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03: chose "Offline file analysis (ph. 4)")

## Context
Roadmap phase 4 includes offline firmware, configuration and calibration analysis. Phases 8 and 9 (RO-7
firmware backups, RO-8 calibration writes) will produce and consume such files, and `ecus` already reads
each emissions ECU's calibration IDs and CVNs (service 09 infotypes 04 and 06). Before any of that runs, the
owner wants to look at files with no car connected: what a file is, whether it is plain or encrypted, which
part and software numbers it carries, whether its checksum fits the CVN the car reports, and what changed
between two files. The owner chose this on 2026-12-03 ("Offline file analysis (ph. 4)").

Facts used, with their sources:
- **Intel HEX**: Intel, "Hexadecimal Object File Format Specification", revision A (1988): record types 00
  to 05, the two's-complement checksum.
- **Motorola S-records**: Motorola, M68000 Family Programmer's Reference Manual, appendix C: S0 to S9, the
  ones'-complement checksum.
- **CRC-32**: the IEEE 802.3 / zlib CRC (reflected polynomial EDB88320, start FFFFFFFF, final XOR
  FFFFFFFF; check value of "123456789" CBF43926), as Greg Cook's CRC catalogue (reveng.sourceforge.io)
  lists it under CRC-32/ISO-HDLC.
- **CVN**: SAE J1979 / ISO 15031-5 service 09 infotype 06 gives 4 bytes per calibration ID (Wikipedia,
  "OBD-II PIDs"); the algorithm is the maker's and is not public. ConnorHowell/medc17-checksum-tool (MIT)
  describes the Bosch MED17/EDC17 CVN as a CRC-32 over regions found in the file, without parameters.
- **Identifier shapes**: Bosch ECU hardware numbers are 10 digits starting 0261 or 0281 (Bosch's repair
  service, bosch-repair-service.com, engine control unit page); software numbers 1037, 1039 or 1277 plus 6
  to 10 digits, the VW/Audi part number shape (3 characters, 3 digits, 3 digits, up to 2 letters, e.g.
  03L906018) and the Bosch family names (EDC17, MED17, ME7, ...) from OpenRemap
  (v-arapidis/openremap-core, MIT, commit 6c6ba85, `manufacturers/bosch/me7` and `edc17` `patterns.py`).
  The expressions are written here from those descriptions; no code is copied. No public pattern was found
  for Cummins calibration IDs: for the Ram (and any car) the calibration IDs `ecus` read are searched for
  as they are.
- **ODX**: ASAM MCD-2D, ISO 22901-1. Flash data sits in `FLASHDATA` elements (inline `DATA`, or a
  `DATAFILE`), with `DATAFORMAT SELECTION` (BINARY, INTEL-HEX, MOTOROLA-S, USER-DEFINED) and, when the
  maker encrypts or compresses, `ENCRYPT-COMPRESS-METHOD`. Element names from the standard's public
  descriptions; no real VW/Audi file has been read yet.
- **FRF and SGO**: VW/Audi flash containers (ODIS `.frf`, the older VAS `.sgo`). FRF is encrypted; no public
  description of either format is used here.

## Options considered
| Option | For | Against |
|---|---|---|
| `intelhex` (BSD) and `bincopy` (MIT) libraries | Mature readers | A pinned dependency in the image and in ADR-0005 for about 150 lines of well-specified parsing |
| Our own readers and writers (chosen) | No dependency; the formats are short, public specifications; tested round-trip | We carry the edge cases (segment records, S5/S6 counts) ourselves |
| Unpack FRF / SGO | The files VW/Audi ship | Encrypted or undocumented; out of scope |

## Decision
- **`fw info FILE`**: size, SHA-256, MD5; the format (raw, Intel HEX, S-record, ODX, FRF, SGO, ZIP, gzip;
  FRF and SGO by file name, named and not opened); for HEX and S-record the address ranges and the image's
  own SHA-256; entropy per block (`--block`, default 4096 bytes) as runs of `fill 0xNN`, `normal` or
  `high (compressed or encrypted?)` (7.5 bits per byte and up); identifiers (Bosch hardware and software
  numbers, Bosch family, VW/Audi part number, generic `V1.2.3` versions), `--strings` for every printable
  string; CRC-32 over the image and over each `--range START-END`, also byte-reversed and without the final
  XOR, `--crc-init` for another start value. `--cvn HEX`, `--calid TEXT` and `--snapshot FILE` (an
  `ecus --save` snapshot: only its calibration IDs and CVNs are read) say which CVN a CRC matches and where
  each calibration ID sits. A match is printed as unverified; no match is printed as saying nothing about
  the file.
- **ODX**: `fw info` lists each `FLASHDATA` block with its format and whether it is encrypted or
  compressed. A block that is inline, has no `ENCRYPT-COMPRESS-METHOD` and is BINARY, INTEL-HEX or
  MOTOROLA-S comes out with `fw convert FILE.odx OUT --odx-block ID`; nothing else is unpacked.
- **`fw compare A B`**: both as images (HEX and S-record by address, raw from 0); same length or not; the
  differing byte ranges, joined when less than `--gap` bytes apart (default 16); a hex view of the first
  `--regions` regions (A and B rows); the printable strings only in A and only in B.
- **`fw convert SRC DST`**: Intel HEX, S-record and raw binary in any direction, the output format from
  `--to` or DST's extension; `--base` for a raw input's address, `--range` (repeatable) to keep part,
  `--fill` for gaps in a binary output; prints the address ranges in and out; refuses to overwrite without
  `--force`. S-record output picks S1, S2 or S3 from the highest address.
- All in `src/obd2tool/fw.py`; offline, never opens an adapter. `make fw ARGS=...` mounts the data
  directory; firmware files are kept in `~/.local/share/obd2tool/firmware/`.
- **Firmware files stay out of the repo**: `.gitignore` lists `*.bin *.hex *.ihex *.s19 *.s28 *.s37 *.srec
  *.mot *.frf *.odx *.pdx *.sgo`; the tests build synthetic files in temporary folders and say so.

## Consequences
- Files from RO-7 backups (phase 8) and the owner's own files can be checked, compared and converted today;
  the CVN check gives a first hint whether a read is complete and unaltered, but only where the maker uses
  a plain CRC-32 over a range the owner can name.
- The CVN algorithm per maker stays open: Bosch MED17/EDC17 regions and parameters, Cummins, VW/Audi
  (status F34).
- The identifier patterns are shapes, not checks: a number of the right shape is listed whether or not it
  is a part number.
- ODX handling follows the standard's element names and has not met a real file; FRF and SGO are only
  named.
- No new dependency; ADR-0005's table is unchanged. OpenRemap and medc17-checksum-tool are thanked in the
  README as sources of facts.
