# ADR-0037: Bus message definitions imported from opendbc, unverified
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03: chose "Bus defs from opendbc"); amended by ADR-0046 (senders and receivers kept)

## Context
ADR-0029 set the bus definitions format and shipped only a made-up practice file; no fact about any car's
normal bus traffic is known (status F28). comma.ai's opendbc (github.com/commaai/opendbc) publishes DBC
files, reverse-engineered by its contributors, for many platforms, including the Ram HD trucks and the VW
PQ and MLB platforms. The owner chose (2026-12-03) to import them as sourced, unverified rows, so the
decoder has real published definitions to work from before the first capture.

opendbc at commit `8bbfd0aadb05de414e01632c0378d71f822ae69f` (2026-12-03): `LICENSE` is MIT, Copyright (c)
2020 Comma.ai, Inc. Which files apply, as opendbc itself says (`opendbc/car/*/values.py`):

| Owner's vehicle | opendbc file | What opendbc lists for it | Imported as |
|---|---|---|---|
| 2022 Ram 2500, 6.7 Cummins | `chrysler_ram_hd_generated.dbc` (built by opendbc's generator from `generator/chrysler/chrysler_ram_hd.dbc` and `_stellantis_common.dbc`) | RAM_HD_5TH_GEN: "Ram 2500 2020-24", "Ram 3500 2019-22"; no engine named | `ram-2500-2022-opendbc` |
| 2013 VW Jetta TDI (PQ35, owner) | `vw_pq.dbc` | PQ35/PQ46/NMS; the Jetta listed is "Volkswagen Jetta 2015-18" (Mk6, chassis 5K, AJ); 2013 not listed | `vw-jetta-tdi-2013-opendbc` |
| 2011 Audi Q5 | `vw_mlb.dbc` | AUDI_Q5_MK1: "Audi Q5 2013-17" (chassis 8R); also Porsche Macan 2017-24; 2011 not listed | `audi-q5-2011-opendbc` |
| 2009 Audi Q7 (4L) | none | opendbc has no Q7, no Touareg and no PL71 platform file | not imported |

## Options considered
- **Vendor the .dbc files** next to the TOML: MIT allows it with the notice, ADR-0003 only rules out GPL.
  But the tool cannot read a DBC at run time without the importer anyway, and two copies of the same facts
  drift. Not chosen.
- **Import into the existing format, keep only the facts** (chosen): the generated TOML is what the decoder,
  `bus defs` and a later C generator read; each file names the opendbc file and commit it came from, so it
  can be compared and re-imported.

## Decision
- `src/obd2tool/dbc.py` reads `BO_`, `SG_`, `VAL_`, `CM_ SG_`, `BA_ "GenMsgCycleTime"` and `SIG_VALTYPE_`.
  `bus import-dbc FILE --source TEXT --out FILE [--vehicle NAME] [--bus NAME] [--note LINE ...]` writes a
  busmsg file (ADR-0029) and checks that it loads. It writes messages and signals only: never `[[command]]`
  or `[[start_condition]]` rows.
- Mapping: signal names become `MESSAGE.SIGNAL` (DBC names repeat across messages; busmsg needs them unique
  per file). Little-endian start bits are kept. A big-endian DBC start bit is the most significant bit in
  byte * 8 + bit numbering (bit 0 = least significant), so busmsg's start is byte * 8 + (7 - bit). Signed,
  scale, offset, unit and value tables are kept; `CM_ SG_` becomes the signal's `description`; bit 31 of an
  id (DBC's extended flag) is taken off. The DBC `[min|max]` is not kept (busmsg has no field; opendbc often
  leaves it a placeholder).
- Skipped, each listed in the file header with its reason: multiplexed signals (`m0`, `m1`, ...; the
  multiplexor `M`, or `m` as some files write it, is kept and says so), float signals, signals that do not
  fit their message, messages over 8 bytes (CAN FD).
- Every imported row has `source = "opendbc@<commit> <file>, MIT"` and `verified = false`. Each file's
  header says which vehicles and years opendbc lists for it, and that the owner's vehicle is not claimed.
- The busmsg format is unchanged.
- The `.dbc` files are not vendored: only the generated TOML is committed, with attribution in each file
  header, here and in the README Thanks section.

## Consequences
- `bus decode --defs ram-2500-2022-opendbc` (and the other two) decodes a capture with opendbc's
  definitions as soon as one exists; until the first capture, none of it is known to apply to the owner's
  vehicles (F28). opendbc's files describe the bus where comma's harness connects, not the OBD-II port.
- Multiplexed signals (73 in vw_pq, 86 in vw_mlb) are not available, nor 14 vw_pq signals of
  `Lenkhilfe_1` that opendbc places beyond its 2-byte length. Support for them is a format change
  and a new ADR.
- Updating means re-importing from a newer opendbc commit (docs/operations.md) and updating the counts in
  `tests/test_dbc.py`.
- Amends ADR-0029, whose consequences said "no DBC import".
