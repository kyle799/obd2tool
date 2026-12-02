# ADR-0015: Active tests (RO-2): UDS output control and routines
Date: 2026-12-02   Status: Accepted (the owner, 2026-12-02: asked to build active tests)

## Context
Troubleshooting needs to drive an output (a fan, a valve, a pump) and run a module's own test routines.
On UDS modules these are InputOutputControlByIdentifier (`2F`) and RoutineControl (`31`). Which identifier
drives what is per make and module and not known here yet.

## Decision
- Capability `active-test` in `safety.WRITE_CAPABILITIES`, to one module:
  - `2F` + identifier + control parameter 00-03 (return control, reset to default, freeze, short-term
    adjustment) + state bytes;
  - `31` + 01/02/03 (start, stop, results) + routine identifier + option bytes.
- **Left out of the routine list:** E200-E2FF (ISO 14229-1 DeployLoopRoutineID and safety system routines:
  airbag deployment) and FF00-FFFF (eraseMemory, checkProgrammingDependencies, eraseMirrorMemoryDTCs:
  programming, which is W2). Names as in python-udsoncan v1.26.1.
- `io-control --tx ID DID STATE [--seconds N]`: holds the output for N seconds (default 3, at most 30)
  with TesterPresent every 2 s, then sends return-control. Return-control is sent whatever happens in
  between, including Ctrl-C and errors.
- `routine --tx ID start|stop|results RID [--data HEX]`: one request, the answer printed raw.
- Both start an extended session first (`10 03`, ADR-0010) unless `--no-session`, check the vehicle is
  parked (engine off unless `--idle`), take the session approval and write a run log.

## Consequences
- Tested on the simulator only. No output or routine identifier is known for any of the cars; they come
  from the car or a cited source and go in docs/vehicles.md with what they do.
- If the adapter or the cable fails during a hold, return-control can't be sent. A module then normally
  drops tester control itself when its session times out; unverified per module.
- A routine's effect is whatever the module does: some relearn or reset values. The tool prints the
  request before the approval; knowing what a routine does is on the owner and the cited source.
- Not covered: OBD service 08, KWP2000 output tests (`30`) and routines over TP2.0 (VW/Audi), which need
  requests from a cited source.
