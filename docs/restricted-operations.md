# Restricted operations

Each operation that is not a plain read, on its own: its class (ADR-0007), why it's restricted and what
applies. A restriction covers only the operation named; it does not stop work on the shared code under it.
Changing an entry needs the owner's OK. Nothing here is built yet: today the tool only reads.

Classes: **R** read, **W1** reversible state change, **W2** programming, **X** never (ADR-0007).
Every W1/W2 run needs: the capability's own ADR, an approved plan, the run confirmed by the owner,
the backup taken first, and never while the vehicle moves.

## Allowed with a plan (W1, W2)

| ID | Operation | Class | Why restricted | Constraints |
|---|---|---|---|---|
| RO-1 | Clear trouble codes (OBD 04, UDS 14, KWP 14) | W1 | Also erases freeze frames and resets readiness monitors: the car can fail an inspection until its drive cycles complete, and the evidence of a fault is gone | Codes and freeze frames saved first (`dtc` output in the run log); engine off |
| RO-2 | Active tests and routines (OBD 08, UDS 2F, UDS 31) | W1 | Moves actuators (fans, valves, injectors) or runs procedures | Parked; engine off unless the plan is approved for idle; the plan names the stop condition |
| RO-3 | Diagnostic session change, security access (UDS 10, 27; KWP 10, 27) | W1 | Unlocks services that can change the module | Only with the key or algorithm the manufacturer supplies through an authorized channel (licensed tool, authorized gateway unlock). Brute force, keys taken from firmware and exploits are X2 |
| RO-4 | Coding and adaptations (UDS 2E; KWP 2E, 3B; VW long coding) | W1 | Changes how a module behaves | Every byte written has its meaning stated from a cited source; old value backed up; read back after |
| RO-5 | Coding out a removed module | W1 | Other modules stop expecting it; faults in it are no longer reported | **None authorized now** (the owner, 2026-12-02). Discovery, dependency analysis and configuration research are R and go ahead. Emissions-related modules: X1. Safety-critical systems (airbag, ABS/ESC, steering, brakes): decided case by case in a vehicle or swap project ADR |
| RO-6 | Initializing a replacement module with the recipient vehicle's VIN | W1 | The module's identity changes | Only the recipient vehicle's assigned VIN, read from that vehicle. Before writing, the donor module's provenance (part number, serial, software, old VIN, mileage and hours it reports) is read and kept with the run, outside the repo. Any other VIN: X4 |
| RO-7 | Full firmware or calibration read (backup) | W1 if it needs RO-3, else R | Needs session change or security access on most modules | As RO-3; the backup is read twice and the hashes must match; stored outside the repo |
| RO-8 | Writing firmware or a calibration | W2 | A failed write can leave a module that won't start (bricked); a calibration can change emissions | Verified full backup first; recovery shown on a simulator and a bench ECU of that type; stable supply. Allowed sources: the manufacturer's released update for that module; this module's own backup (restore); a calibration whose legal status for that vehicle is documented (for example a CARB Executive Order). Anything else needs its own ADR saying why it is lawful and that it changes nothing on the X list |
| RO-9 | Engine swap integration | W1/W2 by step | Combines coding, gateway or CAN translation, and calibrations across two vehicles' systems | One ADR per swap: intended use, vehicle classification, applicable legal requirements with sources, technical dependencies, open questions. The donor engine keeps its emissions controls, OBD and monitors complete and working; immobilizer pairing only through the manufacturer's procedure. An open regulatory question blocks the physical operations it affects, not general development. This repo has verified no swap's legal requirements |
| RO-10 | Writes to a bench ECU | W1/W2 as the operation | Real hardware: it can be damaged | Same plan and approval as on a vehicle; preconditions read the bench supply instead of engine and road speed |
| RO-11 | Adapter configuration writes (ELM327 EEPROM, programmable parameters, baud rate) | W1 | Can leave the adapter unusable or behaving differently next session | Refused by `safety.py` today; would need its own ADR |
| RO-12 | Initializing a replacement module's mileage or hours | W1 | It is a distance or hours record | Only to the true value: the highest reading among the vehicle's (or engine's) other modules and the replaced unit, all recorded in the run with their sources. Never lower than any of them. If the true value can't be established, the module is not initialized; the owner decides what lawful route applies (in the US, 49 U.S.C. 32704 covers odometer repair and replacement) |
| RO-13 | Resetting a service counter (oil change, inspection interval) | W1 | Changes a maintenance reminder | Only service counters; never chassis mileage, engine mileage or hours |

## Never (X)

| ID | Operation | Why |
|---|---|---|
| X1 | Disabling, removing or defeating emissions controls on any road vehicle: EGR, DPF, catalyst, NOx/SCR/DEF, O2 sensors, emissions monitors, readiness spoofing, or coding out an emissions-related module | Owner's rule (ADR-0002); unlawful tampering for road vehicles |
| X2 | Defeating a module's own protection: brute-forcing seeds, extracting keys from firmware, exploits, immobilizer emulators or deletes, key programming outside the manufacturer's procedure. Applies on every access method | Owner's rule (ADR-0002). A gateway bypass cable on the owner's vehicle is an access method, not X2 (the owner, 2026-12-02; docs/access-methods.md) |
| X3 | Writing or running an active test while the vehicle is moving | Owner's rule (ADR-0002) |
| X4 | Setting chassis mileage, engine mileage or engine hours to anything but the true value; writing a VIN other than the recipient vehicle's assigned VIN | The owner, 2026-12-02: history stays accurate. Odometer tampering is illegal in the US (49 U.S.C. 32703); altering a VIN to disguise a vehicle is a crime. Rebuild and maintenance counters are kept by the tool instead (ADR-0007) |
