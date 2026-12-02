# ADR-0020: VW/Audi measuring block formulas as data, from public sources
Date: 2026-12-02   Status: Accepted (the owner, 2026-12-02: asked to build it). Later the same day the owner chose to decode ids where most sources agree, marked as disputed in the data file and on screen, and accepted ids 71-181 from the MIT source

## Context
`kwp.read_block` reads a VW/Audi measuring block (KWP2000 readDataByLocalIdentifier `21 nn` over TP2.0,
ADR-0008) and returns its fields raw: a formula id and two data bytes, a and b. The id says how the two
bytes become a value and a unit. The table of ids is not published by the manufacturer; what exists is a
community reverse-engineered table that several projects carry in slightly different versions. The owner
asked (2026-12-02) for the blocks to be decoded so that the 2009 Audi Q7's live data is readable when the
adapter arrives. The package is MIT and takes no GPL code (ADR-0003, ADR-0005); the firmware side needs
the same table from C (ADR-0004).

Sources read on 2026-12-02:

| Key in the data file | Source | License | Has | Use here |
|---|---|---|---|---|
| `kw1281test` | [gmenounos/kw1281test](https://github.com/gmenounos/kw1281test), `Blocks/SensorValue.cs`, commit `e951bf2` | MIT (read from `LICENSE.txt` and the GitHub API) | ids 1 to 181, with gaps | Formulas written from it |
| `blafusel` | Florian Schäffer, [blafusel.de "KW 1281", section "Sensordaten"](https://www.blafusel.de/obd/obd2_kw1281.html#7) | Documentation on a copyrighted site, no open license | ids 1 to 70; says they are unconfirmed except the few it marks as checked | Formulas compared, as facts |
| `nefmoto-list` | "KWP1281 Measuring Block Value Formulas.txt" from the NefMoto forum (topic 22), read from [a gist by mnaberez](https://gist.github.com/mnaberez/453fb349a9a46283ac4f789181b792ac) | None stated | ids 1 to 70 | Formulas compared, as facts |
| `klinekwp1281lib` | [domnulvlad/KLineKWP1281Lib](https://github.com/domnulvlad/KLineKWP1281Lib), `src/KLineKWP1281Lib.cpp`, commit `84f90a9` | GPL-3.0 | ids 1 to 181, with gaps | Reference only: results compared |
| `vag-blocks` | [jazdw/vag-blocks](https://github.com/jazdw/vag-blocks), `kwp2000.cpp`, commit `dd08cd0` (ADR-0005) | GPL-3.0 | 23 ids; the only one that decodes KWP2000 answers over TP2.0 | Reference only: results compared |

OVMS3 (ADR-0005) was not read for this: the sources above already covered the ids. No Ross-Tech page
with the formulas was found.

All five sources describe the table for KWP1281 except VAG Blocks, which applies the same ids to KWP2000
answers. That the Q7's modules use this table is therefore an assumption resting on one project.

## Options considered
| Option | For | Against |
|---|---|---|
| Leave the blocks raw | Nothing to get wrong | The owner reads hex; the request is not met |
| Decode in Python (`kwp.py`), one `if` per id | Quick | The meaning lives in code; the firmware needs a second copy (against ADR-0004) |
| Take the largest table (KLineKWP1281Lib or VAG Blocks) | Most ids | GPL-3.0: not allowed in the package (ADR-0003) |
| One data file, written from the MIT source, each id kept only if every source that has it agrees (chosen) | Data usable from C; permissive; a wrong formula in one source is caught by another | Fewer ids decoded; "agree" is still not "verified" |
| A majority rule (decode when most sources agree) | Would decode about ten more ids, among them air mass (49) | Which source is right is exactly what cannot be told without a car |

## Decision
- The formulas are data: `src/obd2tool/data/vag_measuring_blocks.toml`, one `[[formula]]` per id, with a
  `[source.*]` table per source (name, URL, revision, license, use). The file header is the format
  description.
- Nine fixed forms, each plain arithmetic on the two bytes: `ab` (`a * (b - center) * scale + offset`),
  `word` (the bytes as a 16-bit number, either byte high, signed or not), `linear`
  (`a * ka + b * kb + offset`), `ratio` (`(b - center) * scale / a`), `compare` (one of two texts),
  `ascii`, `bytes` (shown in base 2 or 16), `time` and `raw`. A formula that fits none of them stays
  `raw` rather than adding a form for one id.
- Every formula was written out independently in this form from kw1281test (MIT) and the two
  documentation sources. Nothing was copied from the GPL projects: no code, table layout or comment. They
  were read to compare results, which is the "reference only" use ADR-0005 already gives VAG Blocks.
- An id is decoded only when every source that has it gives the same arithmetic. Where two differ, the
  entry is `raw` with a `reason` that says what each source gives. An id that only a GPL source has gets
  no entry. No formula was made up.
- Where the sources agree on the arithmetic but not on the unit, the value is decoded and the unit left
  empty, with a `note` (ids 31, 34, 51).
- `src/obd2tool/blocks.py` loads the file and decodes fields. `blocks --tp20 ADDR GROUP [GROUP...]
  [--count N] [--interval S]` reads the groups (after `10 89` if the module refuses, ADR-0010) and
  prints each field: decoded with "formula from kw1281test (MIT), unverified on a car", or raw with the
  id and the two bytes.
- No change to `safety.py`: service `21` was already a read (ADR-0008).

State on 2026-12-02: 168 entries. 144 ids decoded. 24 `raw`:

| Ids | Why raw |
|---|---|
| 8, 20, 25, 32, 39, 44, 45, 46, 49, 53, 56, 57, 58, 66, 67, 68, 69, 70, 81, 94 | Two sources give different arithmetic (a scale, a signed or unsigned reading, or another expression). The `reason` of each entry lists the candidates |
| 37 | No source has a formula |
| 72, 127, 164 | The sources agree, but on something none of the nine forms can express |

Ids with no entry (95, 108 to 111, 118, 123, 136, 139 to 141, 147, 160 and 182 to 255) are in no
permissive or documentation source and are shown raw as "no formula known".

## Consequences
- **Nothing is verified on a car.** The table is reverse-engineered, published for KWP1281, and its own
  best-known publisher calls most of it unconfirmed. Agreement between sources mostly shows they share
  an ancestor. The command says so on every decoded line and again at the end. The first run on the Q7
  should compare a few values with something known (coolant temperature on a cold engine, battery
  voltage, engine speed at idle) and record the result in docs/vehicles.md.
- The formula id is not the meaning. `blocks` prints a value and a unit, not "coolant temperature": which
  field of which group is which is per module, and is not in this data. That needs label data per module
  or the car, and is a later decision.
- Several ids a diesel owner will want are among the raw ones (air mass 49, injection quantity 39, mass
  flow 25 and 53) because one source differs from the rest. Each is one entry to change once a car or a
  better source settles it; changing the rule itself (for example to a majority) is the owner's call.
- The C generator (future work, ADR-0004) gets one more table: per id a form number and at most four
  numbers (`scale`, `offset`, `center` or `ka`/`kb`), a few flags and a unit string. A change to the
  forms is a format change and needs a new ADR.
- kw1281test's own comment says its ids 71 to 181 were cross-checked against KLineKWP1281Lib (GPL-3.0).
  This project takes the formulas as facts from the MIT file and expresses them in its own form; no
  expression from either project is carried over. If the owner wants a stricter line, ids 71 to 181 can
  be set to `raw` without touching the code.
- A field is assumed to be three bytes. KLineKWP1281Lib also knows a longer field type for KWP1281; if a
  Q7 module answers `21 nn` with one, `read_block` would misread the rest of that block. Unverified.
- New sources to thank in the README: kw1281test, blafusel.de, the NefMoto forum list, KLineKWP1281Lib
  (VAG Blocks is already there).
