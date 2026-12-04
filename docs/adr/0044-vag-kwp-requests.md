# ADR-0044: VW/Audi KWP2000 requests as data, unverified, named by `send`
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03: agreed to record the research)

## Context
The owner's list (F17) asks for VW/Audi coding, adaptations, basic settings and output tests over KWP2000
on TP2.0. The research of 2026-12-02 (docs/status.md, "VW/Audi KWP2000 research") found only constants
and one untested source, not enough to build from. Research on 2026-12-03 found complete request and
answer layouts in one open-source tool:

| Source | License, version | Has | Independence |
|---|---|---|---|
| [kw1281test](https://github.com/gmenounos/kw1281test), `Tester.Kwp2000Diag.cs` | MIT, commit e951bf2 | Login (27 03 / 27 04, key = seed + login code), basic settings (31 B8/BA, 32 B8 with selector 00 GROUP), adaptation (selector 01 03: enter, select channel, read, test, save with a workshop code, exit), short coding (3B 9A), output tests (selector 01 02) | Written for Bosch EDC16 diesel engine computers over K-line KWP2000; not confirmed on TP2.0 |
| [OpenHaldex-C6](https://github.com/Forbes-Automotive/OpenHaldex-C6) | MIT, commit a091784 | 27 03 / 27 04 over TP2.0 to a Haldex module, with a different key algorithm | Independent, login only |
| [opentune](https://github.com/ebjerk01/opentune) | GPL-3.0, commit 37323d1 | The same requests as kw1281test | Not independent; read only to compare (ADR-0003) |

None of it has been tried on the owner's cars. The owner agreed on 2026-12-03 to record it as unverified
rows, each with its source and a rating.

## Options considered
| Option | For | Against |
|---|---|---|
| Docs only | No code | `send --tp20` would show "starts a routine" for every step; the owner looks each request up by hand |
| Build commands (`adapt`, `basic-settings`, `kwp-coding`) now | Closer to F17 | Built on one source written for another transport; nothing to check them against until a module answers |
| A data file with a loader and validation; `safety.describe` names the requests; the owner tries them with `send --tp20` (chosen) | Each request is on screen with its function and source before it goes; what works on a car can later become a command with its own ADR | A new data file format (below) |

## Decision
- **New data file format** `src/obd2tool/data/vag_kwp2000_requests.toml`, loaded by `vagkwp.py`, not part
  of the C tables:
  - `[[request]]`: `function` (login, basic-settings, adaptation, coding, output-test), `step`, `request`
    (a template: upper-case hex bytes and `{placeholders}`), optional `answer` (same form; `{rest}`, any
    length, may end it), `does`, `sources`, `rating`, `verified`, optional `note`.
  - `[placeholder.NAME]`: `bytes` (0 only for `{rest}`) and `meaning` (seed, key, group, status, channel,
    value, workshop, software, coding, rest).
  - `[[kw1281]]`: the older K-line protocol's block titles for the same functions (2B, 28, 21/22/2A, 10,
    04), recorded as a note only; obd2tool does not speak KW1281.
  - `[source.KEY]`: `what`, `where`, `license`, optional `file`, `commit`, `note`.
  - The loader refuses unknown keys, functions, placeholders and sources, bad tokens, `{rest}` anywhere
    but the end of an answer, a duplicate function and step, and a non-boolean `verified`.
- **`safety.describe`** names a KWP request that fits a row ("VW/Audi adaptation save (kw1281test;
  unverified, ADR-0044)"), every row when several share the bytes (`31 B8 00 00` is the supported
  functions query of ADR-0016, basic settings of group 00 and kw1281test's first step into adaptation).
  KWP service names added for 27, 31, 32, 33 and 3B. Information only: the guard's lists and capabilities
  are unchanged; these requests go only under `raw` (ADR-0031) with `send --tp20 ADDR`.
- `vagkwp.login_key(seed, code)`: kw1281test's key, for working out the `27 04` bytes.
- docs/operations.md has the requests per function; docs/status.md F17 records the source.

## Consequences
- The requests have one source each (login two), written for EDC16 over K-line; on TP2.0 modules they may
  be refused or mean something else. A row becomes `verified = true` only after it worked on one of the
  owner's cars, with that car and date in its source.
- The workshop code's byte order and the coding write's positive answer are not given by the source.
- Commands built on these requests later (adaptation, basic settings, coding restore) need their own ADR
  and a capability, as F17 says.
