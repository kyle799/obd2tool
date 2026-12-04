# ADR-0041: Ford EEC-IV self-test codes for the Bronco II: a code table as data, `eec4` decode, codes, howto
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03: chose "Bronco II EEC-IV codes")

## Context
The 1987 Ford Bronco II has no OBD-II port. Its engine computer, Ford EEC-IV, reports trouble codes only
through its self-test: with the self-test input (STI) joined to signal return, it sends codes as pulses on
the self-test output (STO), read as needle sweeps on an analog voltmeter or flashes of a lamp. There are
three readings: key on engine off (KOEO, on-demand codes, a separator pulse, then the continuous memory
codes), key on engine running (KOER: an engine identification, a "goose" pulse for the dynamic response
test, then codes), and the memory codes. The truck does not start today (docs/vehicles.md), so KOEO and
memory codes are what can be read now. The roadmap had this as a side track; the owner chose it on
2026-12-03.

What the public sources say, read 2026-12-03 (details and URLs in the data file's `[source.*]` tables):

| Question | Answer | Sources |
|---|---|---|
| Engine | The 2.9 L Cologne V6, fuel injected, from 1986 (a 2.3 L turbodiesel was also offered 1986-1987; the owner's truck has EEC-IV, so the petrol V6). Not checked on the truck | Wikipedia "Ford Bronco II"; workshop-manuals.com files the 1987 manual under V6-177 2.9L |
| Code format | Two-digit. Ford's 1987 light truck Quick Test charts use two-digit service codes for every engine, the 2.9L EFI included | Ford shop manual charts (via workshop-manuals.com); the Ranger Station |
| Which codes on this engine, in which test | Ford's KOEO, engine running and continuous memory charts, 2.9L EFI column | Ford shop manual charts |
| Meanings | Two independent general EEC-IV lists; where they name engines, the 2.9L reading is kept | The Ranger Station's EEC-IV manual; troublecodes.net's EEC-IV list |
| Timing | Half-second separator flash, 2 s between digits (troublecodes.net) or 1 s (the Ranger Station), 6 s each side of the separator; the code gap is "slightly longer" than the digit gap, no independent number | troublecodes.net; the Ranger Station |
| Connector and steps | STO and SIG RTN in the six-cavity self-test connector, STI a separate pigtail; meter from battery positive to STO; KOEO and KOER steps | The Ranger Station (two pages, one source group); troublecodes.net for the trigger and erase |

## Options considered
| Option | For | Against |
|---|---|---|
| Codes and steps in the docs only | No code | The owner counts and looks up by hand; a logger on STO (truck_computer board) would have nothing to decode with |
| A new vehicle-profile table | One file per vehicle (ADR-0019) | The profile format is for module rows on a diagnostic link; the self-test has its own timing, tests and sequence |
| A separate data file for the EEC-IV self-test, its own loader and an offline command (chosen) | Every row carries its sources and how well they agree; decoding from a pulse recording is testable without the truck | A new data file format (below); not in the C tables |

## Decision
- **New data file format** `src/obd2tool/data/ford_eec4_codes.toml` (covered by the package-data glob),
  loaded by `eec4.py`. It is a new format beside the PID data (ADR-0004) and the service 06 tables
  (ADR-0035); the C generator does not read it.
  - `[vehicle]`: name, engine and code format, each with `*_sources` and a note.
  - `[[code]]`: `code` (10-99), `role` (`code`, `pass` or `separator`; exactly one pass and one
    separator), `meaning`, `tests` (among `KOEO`, `KOER`, `memory`: where the code appears on this
    engine), `sources`, `status`, optional `note`, `applies` (e.g. automatic transmission only) and
    `ford_steps` (the pinpoint step Ford's chart sends the code to, a cross-reference).
  - `status`: `agree` needs sources from at least two independent `group`s; `single` (one group) and
    `differ` (the sources disagree, both readings in the note) need a `note`.
  - `[timing]`: `pulse_s`, `digit_gap_s`, `code_gap_s`, `separator_gap_s`, increasing, each with
    `*_sources` and `*_note`. `[[engine_id]]`: cylinders and KOER pulses. `[[howto]]`: `topic`
    (connector, trigger, reader, koeo, koer, erase), `text`, `sources`, `note`.
  - `[source.KEY]`: `what`, `where`, `group` (two pages of one site are one group), `license`, `read`.
  - The loader refuses unknown keys, tests, roles, statuses or sources, duplicates, codes outside 10-99
    or ending in 0 (other than the separator), the status rules above, and timing out of order.
- **Content**: the codes Ford's charts list for the 2.9L EFI, in the tests they list them for, plus 86
  (named for the 2.9L by both lists, not in Ford's KOEO chart): 37 codes, plus 11 (pass) and 10 (the
  separator, this tool's notation for the single pulse). Two rows are `differ` (16, 67). The meanings are
  written in the file's own words; facts only from every source. Every row is unverified until seen on
  the truck.
- **Decoding** (`eec4.py`):
  - A code sequence: KOEO splits at the first separator (10, or 1 for a single pulse) into on-demand and
    memory codes; KOER takes a leading single digit as the engine identification (3 expected) and a
    following 1 or 10 as the goose pulse; `memory` takes every number as a memory code. A code not in
    the table is printed "unknown"; one listed for another test is flagged.
  - Pulses: from on/off durations, or from `timestamp,level` samples (a CSV from a logger on STO; a
    pulse is the low level by default, since both published hookups go to battery positive, which is an
    inference). Spikes and dropouts shorter than `--glitch` (0.08 s) are removed, pulses shorter than
    `--min-pulse` (0.15 s: bounce and the fast codes) dropped. A gap over 1.6 times the recording's
    median pulse starts a new digit (no source gives the gap inside a digit; this sits below both
    published digit gaps, 1 s and 2 s); a gap over the midpoint of the published digit and code gaps,
    scaled by the pulse length, starts a new code. Both can be set with `--digit-gap`, `--code-gap`.
- **Command** `eec4` (offline, nothing is sent; `make eec4 ARGS=...`):
  `decode TEST [CODES...] | --pulses FILE | --durations LIST`, `codes [--test T]` (the table with
  sources), `howto` (connector, trigger, reader, KOEO, KOER, erase, timing, each with sources).
- `safety.py` is not changed: nothing here talks to a vehicle.

## Consequences
- The owner can read the codes with a meter or lamp and decode them here; a later logger on the STO pin
  (the truck_computer board, or any logic analyser) writes the CSV `--pulses` reads.
- Unverified until the truck: the engine (VIN or emissions label), the connector's location and pins,
  the timing (pulse, the gap inside a digit, the code gap), whether codes repeat, the engine ID count,
  and the meaning of 67 on a manual transmission. The first KOEO reading on the truck settles most of them.
- Three-digit EEC-IV codes (about 1991 on) and the other engines' codes are not in the file; another
  EEC-IV vehicle is a new data file or new rows with their own sources.
- Clearing memory codes is done on the truck by removing the jumper during KOEO (the `howto` text); the
  tool has nothing to send, so no capability or approval is involved.
