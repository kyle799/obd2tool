# Vehicles

Only facts from the owner, from the car or from a cited source. Everything else is marked **unverified**
or **unknown**. Update this page with what `info` and `pids` show at each car (no VINs: the page is public).

The same facts, in the form the tool reads, are the vehicle profiles in `src/obd2tool/data/vehicles/*.toml`
(ADR-0019): `profile list`, `profile show NAME`, `profile check`. Module addresses, identifiers, outputs and
routines learned at a car go there, each row with its `source` and `verified`; keep this page in step.

| Vehicle | Known (source) | Unverified / unknown | OBD-II with the vLinker FS |
|---|---|---|---|
| 1987 Ford Bronco II, manual | Ford EEC-IV, no OBD-II port; currently doesn't start (fuel pressure good, likely no spark) (owner) | | No. EEC-IV has its own self-test connector that flashes codes; a later, separate feature |
| 2009 Audi Q7 (4L) | Factory immobilizer (owner) | Engine and options unknown: read from the car (VIN via `info`, door label). Protocol: unverified (expected ISO 15765-4 CAN if US-market MY2008+; check with `info`). Which modules use KWP2000 over VW TP2.0 vs UDS: unknown | Generic OBD-II expected; verify on 2026-12-03 or later |
| 2011 Audi Q5 | Model (owner, 2026-12-02) | Engine, protocol per module: unverified | Generic OBD-II expected; verify |
| 2013 VW Jetta TDI | Diesel (owner) | Engine code, protocol per module: unverified | Generic OBD-II expected; verify |
| 2022 Ram 2500 | 6.7 L Cummins diesel; has a security gateway; the owner plans to buy a gateway bypass cable (owner, 2026-12-02) | Protocol and ECUs answering: unverified. From public sources, unverified on the truck (see the profile `ram-2500-2022` for each source): the gateway passes reads and silently blocks anything that asks a module to act; it sits behind the instrument cluster; module request ids 7E0, 742, 744, 747, 753, 761 with body modules answering on request id - 0x280 | Generic OBD-II reads expected; module reads expected to pass the gateway; clears, tests and writes need the bypass cable or an authorized unlock |

## Readings log

| Date | Vehicle | Protocol (`info`) | ECUs answering | Notes |
|---|---|---|---|---|
| | | | | (none yet) |
