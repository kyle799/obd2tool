# Restricted operations

Each operation that is not a plain read, on its own: its class and gate (ADR-0007 section 2), why it's
restricted and what applies. A restriction covers only the operation named; it does not stop work on the
general-purpose code under it. Changing an entry needs the owner's OK. Built so far: RO-1 (clear codes,
ADR-0012), the UDS part of RO-4 (`write-did`, ADR-0014) and the UDS part of RO-2 (`io-control`, `routine`,
ADR-0015) and the UDS part of RO-13 (`service-reset`, ADR-0030). Updated 2026-12-03.

The table says what the tool's own commands do and the constraints they keep. The owner can also send any
of these operations by hand with `send` under the `raw` approval (ADR-0031): stopped vehicle, shown and
logged, no other gate, programming included. The Never list below is the owner's policy for this project,
by hand or not.

"Can be authorized" means: for W1, once its capability ADR is accepted and the owner has approved that
capability on that vehicle for the session (ADR-0011); for W2, once its capability ADR, a hashed plan and a
confirmed run are all given (ADR-0007 section 3, ADR-0009). Every run saves what it changes first and never
happens while the vehicle moves.

Gates: **Auth** explicit authorization; **Auth + review** also needs a regulatory review in its ADR;
**X** prohibited.

## Can be authorized, run by run

| ID | Operation | Class | Gate | Why restricted | Constraints |
|---|---|---|---|---|---|
| RO-1 | Clear trouble codes (OBD 04, UDS 14, KWP 14) | W1 | Auth | Also erases freeze frames and resets readiness monitors: the car can fail an inspection until its drive cycles complete, and the evidence of a fault is gone | Codes saved first; engine off unless `--idle`. Built: `clear-codes` (ADR-0012) |
| RO-2 | Active tests and routines (OBD 08, UDS 2F, UDS 31) | W1 | Auth | Moves actuators (fans, valves, injectors) or runs procedures | Parked; engine off unless the plan is approved for idle; the plan names the stop condition |
| RO-3 | Programming sessions and security access (UDS 10 02, 27; KWP 10 85/86, 27) | W1 | Auth, per module | Unlocks services that can change the module | Standard and extended sessions (UDS 10 01/03, KWP 10 89) are reads (ADR-0010). Security access is decided per module: the vehicle profile names the method and its source and the owner OKs the entry (ADR-0011). Brute force, keys taken from firmware and exploits are X2 |
| RO-4 | Coding and adaptations (UDS 2E; KWP 2E, 3B; VW long coding) | W1 | Auth | Changes how a module behaves | Every byte written has its meaning stated from a cited source; old value backed up; read back after. Not an emissions target (X1) |
| RO-5 | Coding out a removed module | W1 | Auth, in a project ADR | Other modules stop expecting it; faults in it are no longer reported | **None authorized now** (the owner, 2026-12-02). Discovery, dependency analysis and research are R. Emissions-related modules: X1. Safety-critical systems (airbag, ABS/ESC, steering, brakes): case by case in a vehicle or swap project ADR |
| RO-6 | Initializing a replacement module with the recipient vehicle's VIN | W1 | Auth | The module's identity changes | Only the recipient vehicle's assigned VIN, read from that vehicle. The donor module's provenance (part number, serial, software, old VIN, mileage and hours it reports) is recorded first, outside the repo. Any other VIN: X4 |
| RO-7 | Full firmware or calibration read (backup) | W1 if it needs RO-3, else R | Auth (if W1) | Needs session change or security access on most modules | As RO-3; read twice, hashes must match; stored outside the repo |
| RO-8 | Writing firmware or a calibration | W2 | Auth; + review unless the source is the manufacturer's release for that module or the module's own backup | A failed write can leave a module that won't start; a calibration can change emissions | Verified full backup first; recovery shown on a simulator and a bench ECU of that type; stable supply. Other sources need an ADR with a regulatory review (for example a CARB Executive Order for that vehicle) and nothing on the X list |
| RO-9 | Engine swap integration | W1/W2 by step | Auth + review | Combines coding, gateway or CAN translation, and calibrations across two vehicles' systems | One ADR per swap. At least the installed engine's certified emissions controls and monitors, plus the vehicle's own, complete and working. Immobilizer pairing only through the manufacturer's procedure. An open regulatory question blocks the physical operations it affects. This repo has verified no swap's legal requirements |
| RO-10 | Writes to a bench ECU | As the operation | As the operation | Real hardware: it can be damaged | Same plan and approval as on a vehicle; preconditions read the bench supply |
| RO-11 | Adapter configuration writes (ELM327 EEPROM, programmable parameters, baud rate) | W1 | Auth | Can leave the adapter unusable or behaving differently | The tool's own commands send only listed adapter commands. By hand: `send --at` under the `raw` approval (ADR-0032) |
| RO-12 | Initializing a replacement module's mileage or hours | W1 | Auth; + review if the value can't be established | It is a distance or hours record | Only to the **authoritative** value (ADR-0007 section 4): stated by the owner with evidence from dated documents and from modules whose provenance is original to the vehicle. Donor and unknown-provenance readings never count for the vehicle. The tool lists conflicts; an unexplained conflict blocks it. Not established: nothing is initialized |
| RO-13 | Resetting a service counter (oil change, inspection interval) | W1 | Auth | Changes a maintenance reminder | Only service counters; never chassis mileage, engine mileage or hours. Built for UDS: `service-reset` does what the counter's profile row says (ADR-0030) |

## Never (X)

Sources: **Law** and **Policy** (the owner's project policy).

| ID | Operation | Sources | Notes |
|---|---|---|---|
| X1 | Disabling, removing or defeating emissions controls or monitors on **any vehicle**: EGR, DPF, catalyst, NOx/SCR/DEF, O2 sensors, evaporative system, monitors, readiness spoofing, coding out an emissions-related module | Policy (ADR-0002); overlaps Law for certified vehicles (42 U.S.C. 7522(a)(3)) but doesn't rest on it | Not subject to regulatory review: review can add requirements, never grant an exception. Replacing an engine together with its own controls is not by itself X1 |
| X2 | Defeating a module's own protection: brute-forcing seeds, extracting keys from firmware, exploits, immobilizer emulators or deletes, key programming outside the manufacturer's procedure. On every access method | Policy (ADR-0002); can overlap Law | A gateway bypass cable on the owner's vehicle is an access method, not X2 (the owner, 2026-12-02; docs/access-methods.md) |
| X3 | Writing or running an active test while the vehicle is moving | Policy (ADR-0002) | |
| X4 | Setting chassis mileage, engine mileage or engine hours to anything but the true value; writing a VIN other than the recipient vehicle's assigned VIN | Policy (the owner, 2026-12-02); Law for the odometer (49 U.S.C. 32703) | Rebuild and maintenance counters are kept by the tool instead |
