# ADR-0006: Tests replay ELM327 transcripts; fixtures are synthetic or VIN-redacted
Date: 2026-12-02   Status: Accepted (the owner, 2026-12-02)

## Context
Tests must run without a car or an adapter, in CI and in the container. The repo is public: a VIN, or a log
with location, must never be committed. Facts about the owner's vehicles must not be invented.

## Decision
- A fake ELM327 (`transport/fake.py`) replays a transcript: a JSON list of commands and the adapter's answer
  lines. Commands never recorded get the real adapter's answers (`?` for AT, `NO DATA` for OBD).
- `--record FILE` records a real session. The VIN in the 09 02 answer is rewritten to `REDACTED000000000`,
  byte for byte inside the CAN frames, before the file is written.
- Each fixture's `source` says what it is: `synthetic ...` (invented values, built by
  `tests/fixtures/make_synthetic.py`) or `recorded, VIN redacted` (from a car, with which car named in its
  description). `tests/test_fixtures.py` fails if any fixture replays a VIN other than the redacted one.
- Logs (`log` command) go under `~/.local/share/obd2tool/logs`, never into the repo; `*.jsonl` and
  `recordings/` are ignored by git.

## Consequences
- Until the adapter arrives (2026-12-03), every fixture is synthetic: tests prove the code matches the ELM327
  datasheet and SAE J1979 formats, not any real car.
- A recording is reviewed by a person before it is committed (it may hold other identifiers, e.g. calibration
  IDs, that are harmless but should be a conscious choice).
