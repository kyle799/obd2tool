# ADR-0023: Supported-field flags for multi-field PIDs; the diesel and aftertreatment PIDs
Date: 2026-12-02   Status: Accepted (the owner, 2026-12-02: asked to build it)

## Context
The owner asked (2026-12-02) for the standard SAE J1979 service 01 diesel and aftertreatment PIDs, so
that a 2022 Ram 2500 6.7L Cummins and the 2013 VW Jetta TDI can be troubleshot with reads that need no
manufacturer access: EGR, boost and VGT control, exhaust pressure and temperatures, the particulate
filter, NOx sensors, the reagent (DEF) system.

Most of these PIDs are not one value. The answer has a fixed length; its first data byte (A) is a
bitmap that says which of the following values the ECU has, and the bytes of a value it does not have
are still sent and mean nothing. PID 78 is nine bytes: A, then four 2-byte temperatures, with A0..A3
saying which of the four sensors exist.

The data format (ADR-0004, ADR-0017) has two ways to come close, and neither is enough:

- Several `[[pid]]` entries with the same `pid` and their own `start`. PID 7F was done this way, with
  "valid if bit 0 of byte A is set" in the description: a counter the ECU does not have was shown as a
  number.
- `present_bit` of ADR-0017 belongs to a field of a `bits` entry, and a field is never scaled. A `bits`
  entry is also at most four bytes; these answers are up to thirteen.

Two more things came up in the layouts: the particulate filter delta pressure (PID 7A, 7B) is a signed
16-bit value, and the NOx sensor PIDs (83, A1) have a second set of flags in byte A, "this sensor has no
result at the moment", with FF FF in the value.

## Options considered
| Option | For | Against |
|---|---|---|
| Decode these PIDs in Python | No format change | The meaning lives in code again; the firmware needs a second copy (against ADR-0004) |
| Leave it to descriptions, as PID 7F did | No format change | A sensor that does not exist is shown as a number. On an exhaust temperature that is a wrong reading someone may act on |
| A `bits` entry over the whole answer, with scaled fields | One entry per PID | Up to 104 bits against a 32-bit limit; scaling inside bit fields, which ADR-0017 ruled out; one long line per PID in `live` |
| `present_bit` on the entry, pointing at byte A (chosen) | One small integer per entry; every value keeps its own name, unit and log record; the same idea and the same word as ADR-0017 | The flag byte is always byte A; a PID that keeps its flags elsewhere needs a new key |

## Decision
- Three optional keys on a `[[pid]]` entry, of any `kind`. Entries without them are unchanged.

  | Key | Meaning |
  |---|---|
  | `present_bit` | Bit 0 to 7 of byte A (the first data byte of the answer, whatever the entry's `start`). The value exists only when the bit is 1. When it is 0 the value decodes to the text `not supported` and its own bytes are not looked at |
  | `no_data_bit` | Bit 0 to 7 of byte A. When it is 1 the sensor has no result at the moment and the value decodes to the text `no data`. `not supported` comes first |
  | `signed` | `true`: the entry's bytes are a two's complement integer. `linear` only |

- A multi-field PID is several entries with the same `pid`, one per value, each with its `start`,
  `bytes`, scaling and `present_bit`. A status inside such a PID (PID 8B byte B, PID 70 byte J) is a
  `bits` entry with one field and the entry's `present_bit`, so each state can be `not supported` on
  its own. `present_bit` inside a `bits` layout (ADR-0017) keeps its meaning: a bit of the entry's own
  integer; a field it rules out is left out of the mapping.
- `live` prints the text in place of the value; `log` writes it as `value`, with `raw` unchanged.
- The loader refuses a flag bit outside 0 to 7, the same bit for both flags, and `signed` on an entry
  that is not `linear`.
- `Catalog.select(key)`: a hex PID gives every entry of that PID, a name gives that entry. `live` and
  `log` use it, so `--pids 78` shows all four sensors. `lookup` is unchanged.
- **`live --pids diesel` and `log --pids diesel`**: a preset, the entries of PIDs 5C, 5E, 61-63, 69, 6B,
  6D, 70, 71, 73-79, 7A-7C, 83, 85, 88, 8B, 9B, A1 and A4 that the car lists in its supported-PID
  bitmaps. It can be mixed with names and hex PIDs. The default preset is unchanged.
- Service 01 is a read on the allowlist already. `safety.py` is not changed.
- **Sources.** Nothing was invented and nothing was copied as text or table:

  | Source | License | Used for |
  |---|---|---|
  | Wikipedia, "OBD-II PIDs" (revision 1374011962, 2026-09-09) | CC BY-SA 4.0 | Which PIDs exist, their lengths, and the formulas it has: 5C, 5E, 61-63, 78/79 (its own section), 7F, the tank levels of 85 and 9B, the ratio of A4. Already the data file's reference |
  | OBDb, `SAEJ1979` signal set (github.com/OBDb/SAEJ1979, commit 1abdef6, 2026-11-27) | CC BY-SA 4.0 | The byte and bit layout of every multi-field PID; the only licensed source for 69, 6B, 6D, 71, 73-77, 7A, 7B, 83, 88, 8B, A1 and most of 70, 7C, 85, 9B, A4 |
  | A third public transcription of the J1979 tables (github.com/ctrlfrmb/opensource, commit be3720b), no license stated | none | Compared only, as a check that the two above were read correctly. It agrees on every layout used. Nothing is taken from it |

  Each entry's comment in the data file says which of these its layout rests on. Facts (which byte,
  which scale) are written in this file's own form.
- **Where the sources are weak**, and what was done:

  | PID | What | Done |
  |---|---|---|
  | 70 | The article gives one formula, as a division by 0.03125, beside a maximum of 2047.96875 kPa | Multiplied by 0.03125 (65535 * 0.03125 is that maximum; OBDb divides by 32) |
  | 7C | The article gives one formula with bytes A and B for a 9-byte answer | Scaling as the article, byte positions from OBDb (first value in B and C) |
  | 6B | Bits A4..A7 mark "wide range" sensors. OBDb names the bits and gives no scaling; the 4 °C per bit in the third transcription is a single, unlicensed source | Standard-range sensors decoded. Wide range not decoded; `egr_temp_support` shows byte A as hex so such a sensor is visible |
  | 9B | Fluid type 14 is in OBDb only | Left out of the table: shown as the number |
  | A4 | What gear number 0 means is in the third transcription only | The gear is a plain number |
  | 70, 71 | Control status 0 has no meaning in OBDb's table | Shown as the number |
  | 88 | Bits A4..A6 are not named | Not shown |

## Consequences
- PID 7F changes: `engine_run_time_total` and `engine_run_time_idle` now read `not supported` when
  their bit in byte A is clear, where they used to show a number.
- A value in a log can now be the text `not supported` or `no data` where a number is expected. A reader
  of the logs has to allow for a string in `value` (it already had to, for `raw` entries).
- The C generator (still future work) gets three more small integers per parameter: `present_bit` and
  `no_data_bit` (0 to 7, or none) and `signed`.
- Not covered: flags outside byte A; a scale that depends on a flag (the wide-range sensors of PID 6B);
  values wider than four bytes. Each needs a new ADR.
- Nothing here has been read from a car. Which of these PIDs the Ram and the Jetta list, and whether the
  values agree with something known, is for the first visit; until then the tests are hand-computed
  from the formulas, on made-up bytes (`tests/fixtures/synthetic_diesel.json` says so in its `source`).
- The same multi-field layout is used by PIDs not added here (66-68, 6A, 6C, 6E, 6F, 72, 86, 87, 8C,
  98, 99 and others). They can now be added as data.
- A full `diesel` poll is up to 27 requests, many answered in several frames, so one round takes
  noticeably longer than the default five values. `--interval` is the pause between rounds, as before.
- OBDb and Wikipedia are CC BY-SA. Only facts are used, but both are credited: Wikipedia already is in
  the README's Thanks section, and OBDb needs a line there in the commit that merges this. OBDb's data
  file carries a notice asking anyone who ships a product with its data to contact the project first.
