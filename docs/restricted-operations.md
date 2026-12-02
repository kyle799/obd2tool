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
| RO-5 | Coding out a removed module | W1 | Other modules stop expecting it; faults in it are no longer reported | The module is physically removed. Not an emissions-related module (X1). Safety systems (airbag, ABS/ESC): open with the owner, not allowed until decided |
| RO-6 | Writing the vehicle's own VIN into a replacement module | W1 | The module's identity changes | The VIN read from this vehicle; the plan shows the module's old VIN. Another vehicle's VIN: proposed X4 |
| RO-7 | Full firmware or calibration read (backup) | W1 if it needs RO-3, else R | Needs session change or security access on most modules | As RO-3; the backup is read twice and the hashes must match; stored outside the repo |
| RO-8 | Writing firmware or a calibration | W2 | A failed write can leave a module that won't start (bricked); a calibration can change emissions | Verified full backup first; recovery shown on a simulator and a bench ECU of that type; stable supply. Allowed sources: the manufacturer's released update for that module; this module's own backup (restore); a calibration whose legal status for that vehicle is documented (for example a CARB Executive Order). Anything else needs its own ADR saying why it is lawful and that it changes nothing on the X list |
| RO-9 | Engine swap integration | W1/W2 by step | Combines coding, gateway or CAN translation, and calibrations across two vehicles' systems | The donor engine keeps its emissions controls, OBD and monitors complete and working. Immobilizer pairing only through the manufacturer's procedure. The legal requirements for the swap (EPA engine-switching policy, state rules) are checked by the owner for each project and cited in its ADR; this repo has not verified them |
| RO-10 | Writes to a bench ECU | W1/W2 as the operation | Real hardware: it can be damaged | Same plan and approval as on a vehicle; preconditions read the bench supply instead of engine and road speed |
| RO-11 | Adapter configuration writes (ELM327 EEPROM, programmable parameters, baud rate) | W1 | Can leave the adapter unusable or behaving differently next session | Refused by `safety.py` today; would need its own ADR |

## Never (X)

| ID | Operation | Why |
|---|---|---|
| X1 | Disabling, removing or defeating emissions controls on any road vehicle: EGR, DPF, catalyst, NOx/SCR/DEF, O2 sensors, emissions monitors, readiness spoofing, or coding out an emissions-related module | Owner's rule (ADR-0002); unlawful tampering for road vehicles |
| X2 | Circumventing immobilizers, keys or security access: brute-forcing seeds, extracting keys from firmware, exploits, immobilizer emulators or deletes | Owner's rule (ADR-0002). Open: whether a Ram gateway bypass cable counts (status F7); treated as X2 until the owner decides |
| X3 | Writing or running an active test while the vehicle is moving | Owner's rule (ADR-0002) |
| X4 (proposed) | Changing an odometer or mileage record; writing another vehicle's VIN | Proposed 2026-12-02 for the owner to confirm. Odometer tampering is illegal in the US (49 U.S.C. 32703); VIN alteration is a crime when done to disguise a vehicle |
