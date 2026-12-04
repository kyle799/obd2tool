# ADR-0035: Service 06 test results: names and unit and scaling ids as data, PASS/FAIL against the limits
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03: asked to build it)

## Context
SAE J1979 service 06 gives the result of each on-board monitor's last test (oxygen sensors, catalyst, EGR,
EVAP, misfire per cylinder, ...) with the limits the ECU judged it against. A test close to a limit shows a
part going bad before a code is set, and a FAIL with no code says which monitor to look at. Service 06 has
been on the read allowlist since ADR-0002, but nothing decoded it (status F3): its answer is not a PID with
a fixed layout, so the service 01 data format (ADR-0004, ADR-0017, ADR-0023) does not fit. The owner asked
for it on 2026-12-03 ("start agents on each of those that we can work on now").

What a test result looks like on CAN (ISO 15765-4), as both open-source decoders below read it: `46`, then
one or more 9-byte records `MID TID UASID VALUE(2) MIN(2) MAX(2)`, big-endian, the MID repeated in every
record. (The MID is part of each record, not only after the 46.) `06 00`, `06 20`, ... answer a 4-byte
bitmap of the supported MIDs, the same scheme as service 01 PID 00. The UASID (unit and scaling id) says
how to read the three 2-byte numbers; ids from 0x80 up are signed in every source. The test passes when
MIN <= VALUE <= MAX (python-OBD's `passed`). TIDs 01-0C are standardized; higher TIDs are the maker's own.

## Options considered
| Option | For | Against |
|---|---|---|
| Decode in Python, tables in code | Least work | The meaning in code again (against ADR-0004) |
| Extend `sae_j1979_service01.toml` | One file | A different answer shape and different keys; the C generator (ADR-0027) would have to skip half of it |
| A separate data file with three tables (MIDs, TIDs, UASIDs) and a source list (chosen) | Each row is small and names its sources; the loader can refuse a scaling with one source | A second format to keep; not in the C tables yet |

## Decision
- **Data file** `src/obd2tool/data/sae_j1979_service06.toml` (covered by the package-data glob):
  - `mid` rows: `id` (never a multiple of 0x20: those are the bitmaps), `name`, `description`, `sources`.
  - `tid` rows: the standardized TIDs 01-0C, the same keys. Any other TID prints by number with "no
    standard name".
  - `uasid` rows: `id`, `kind`, `description`, `sources`, and by kind:
    `linear` (`scale` > 0, `offset`, `unit`, `signed`, `decimals`): value = raw * scale + offset;
    `boolean`: 0 false, 1 true, another number shown as the number;
    `raw`: shown as hex and marked, with `note` saying why; `signed` still decides pass/fail.
  - `[source.KEY]` tables (`what`, `where`, `license`); every row's `sources` names these keys.
- **Two sources for anything decoded.** A `mid`, `tid` or decoded `uasid` row needs two sources that agree;
  a row with one source, or sources that disagree, is `raw` (or left out). The loader enforces the count;
  it refuses unknown keys, kinds or sources, duplicates, bitmap MIDs, a raw row without `note` and scaling
  keys on a row that is not linear.
- **Pass/fail** compares the integers (two's complement when the UASID is signed). Scaling is positive,
  so the result is the same as comparing scaled values, and a raw row can still be judged. A UASID not in
  the file gives `?`.
- **Code**: `monitors.py` loads the tables, splits records, decodes them and reads a car: the MIDs each
  ECU lists (`obd.supported(link, 0x06)`), then `06 MID` once per MID as a broadcast, keeping each ECU's
  records for the MIDs it listed. Answers longer than a frame are reassembled by the link as before.
- **Command** `obd-tests [--mid HEX,...] [--save]`: per ECU, MID and TID the name, value, min, max, unit and
  PASS/FAIL/`?`, a line under each raw or unknown scaling, and a count. `--save` writes
  `snapshots/...-obd-tests.json` (kind `obd-tests`, no VIN); `compare` and the provenance register do not
  take it.
- **Simulator**: `UdsModule.tests06` (MID -> records); the practice car answers three made-up monitors (01,
  21, A2) with one FAIL, one signed value and one raw scaling, over the adapter and `--can sim`.
- `safety.py` is not changed: service 06 is a read on the allowlist already.
- **Sources** (read 2026-12-03). Nothing was copied as code or text; facts only, written in this file's own
  form:

  | Key | Source | License | Used for |
  |---|---|---|---|
  | `python-obd` | python-OBD (github.com/brendan-w/python-OBD, commit a378bdd): `UnitsAndScaling.py`, `commands.py` (mode 6), `codes.py` (`TEST_IDS`), `decoders.py` | GPL-2.0 | UASID scale, unit and sign; MID names; TIDs 01-0C; the 9-byte record with the MID repeated; the pass rule. Reference only, as ADR-0003 says |
  | `scapy` | Scapy (github.com/secdev/scapy, commit 9192d14): `scapy/contrib/automotive/obd/mid/mids.py` | GPL-2.0-only | The same tables, independently written: UASIDs 01-39 and the signed ones, MID names, TIDs 01-0A, the record layout |
  | `gm` | GM, "GM mode $06 data definitions for GM vehicles using GMLAN diagnostic data link", two tables at gsi.ext.gm.com/gmspo/mode6/ (`GM CAN mode $06 data final_rev1.pdf`, GMLAN rev1, and `GM CAN mode $06 data final_dm.pdf`, GMLAN rev4) | Published by GM, no license stated | Range and resolution of every UASID GM uses, "source information is ISO 15031-5 / J1979"; MID headings; TIDs 0B and 0C. A cross-check |
  | (checked, not used) | Wikipedia "OBD-II PIDs" (revision 1374011962); OBDb SAEJ1979 (commit 1abdef6) | CC BY-SA 4.0 | Wikipedia only names service 06; OBDb has service 01 only |

- **Where the sources are weak**, and what was done:

  | Item | What | Done |
  |---|---|---|
  | UASIDs 3A, 3B, 3D, 3E, 40, 87, 99, AD, AE | In python-OBD only | `raw`, the single source's scaling in `note` |
  | UASIDs 8F, FB | In GM's table only | `raw`, likewise |
  | UASID AF | The libraries agree (signed, 0.01 %); GM's own rows give 0.01 %, 0.003052 % and 1 per bit | Decoded as the libraries, comment in the file |
  | UASID 2E | python-OBD reads any non-zero as true; scapy and GM list 0 and 1 | `boolean`: 0, 1; another number shown as the number |
  | UASID 05, 1E, 32, 85 | The sources give 0.0000305 per bit; GM's ranges imply 1/32768 | 0.0000305, as written in all three |
  | MID 31 | Missing from scapy's list | From python-OBD and GM |
  | MID 86 | python-OBD's description says bank 1, its name and scapy say bank 2 | Bank 2 |
  | MIDs B0-B3 | The libraries put the PM filter at B0/B1; GM's later table at B2/B3 | Left out: shown by number |
  | TIDs 80 and up | Named per vehicle by the maker (GM's tables) | Shown by number |

## Consequences
- The C generator (`cgen.py`, ADR-0027) does not read this file and does not need to: the firmware has no
  use for service 06 yet. If it ever does, the tables are small integers and strings and can be emitted the
  same way; that is a new ADR.
- `obd-tests` has run only on the simulator. The record layout, the bitmaps and every scaling are from
  sources, not from a car; the first run should be compared with another scan tool's mode 6 screen.
- J1979-2 (OBD on UDS, model years from about 2023) reads the same results as UDS identifiers F6xx with
  UASIDs as 00xx (GM's rev4 table header). Not read here; a J1979-2 car answers nothing to `06 00`.
- Values marked `(raw)` and `?` are expected until a second source is found for those ids; adding one is a
  data change (a new row or a changed `kind`) with its test.
- Both libraries are GPL. Only facts are taken, and the README's Thanks section names python-OBD, Scapy and
  GM's published tables.
