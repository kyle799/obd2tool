# Restricted operations

Each operation that is not a plain read, on its own: its class and gate (ADR-0007 section 2), why it's
restricted and what applies. A restriction covers only the operation named; it does not stop work on the
general-purpose code under it. Changing an entry needs the owner's OK. Built so far: RO-1 (clear codes,
ADR-0012), the UDS part of RO-4 (`write-did`, ADR-0014) and the UDS part of RO-2 (`io-control`, `routine`,
ADR-0015; `procedure`, ADR-0040) and the UDS part of RO-13 (`service-reset`, ADR-0030), and RO-14 (`regen`, ADR-0036); on the simulator, RO-7 (`fw read`) and RO-8 (`flash`), with RO-3 inside them (ADR-0043). Updated 2026-12-03 (RO-5 and RO-9: the TDI swap, ADR-0045).

The table says what the tool's own commands do and the constraints they keep. The owner can also send any
of these operations by hand with `send` under the `raw` approval (ADR-0031): stopped vehicle, shown and
logged, no other gate, programming included.

"Can be authorized" means: for W1, once its capability ADR is accepted and the owner has approved that
capability on that vehicle for the session (ADR-0011); for W2, once its capability ADR, a hashed plan and a
confirmed run are all given (ADR-0007 section 3, ADR-0009). Every run saves what it changes first and never
happens while the vehicle moves, with one exception: RO-14's driving regeneration (ADR-0036).

Gates: **Auth** explicit authorization (the owner's approval).

## Can be authorized, run by run

| ID | Operation | Class | Gate | Why restricted | Constraints |
|---|---|---|---|---|---|
| RO-1 | Clear trouble codes (OBD 04, UDS 14, KWP 14) | W1 | Auth | Also erases freeze frames and resets readiness monitors: the car can fail an inspection until its drive cycles complete, and the evidence of a fault is gone | Codes saved first; engine off unless `--idle`. Built: `clear-codes` (ADR-0012) |
| RO-2 | Active tests and routines (OBD 08, UDS 2F, UDS 31) | W1 | Auth | Moves actuators (fans, valves, injectors) or runs procedures | Parked; engine off unless the plan is approved for idle; the plan names the stop condition. Maintenance procedures (parking brake service position, ABS bleed): `procedure` sends only the steps of the vehicle's `[[procedure]]` row, in order, under the capability that covers them; parked check before every step that sends; a refused step stops it (ADR-0040) |
| RO-3 | Programming sessions and security access (UDS 10 02, 27; KWP 10 85/86, 27) | W1 | Auth, per module | Unlocks services that can change the module | Standard and extended sessions (UDS 10 01/03, KWP 10 89) are reads (ADR-0010). Security access is decided per module: the vehicle profile names the method and its source and the owner OKs the entry (ADR-0011). In a programming run or a firmware read: the plan (or `fw read --algorithm`) names a key algorithm in `keys.py`, and the hashed plan is confirmed (ADR-0043); only the made-up `sim` exists |
| RO-4 | Coding and adaptations (UDS 2E; KWP 2E, 3B; VW long coding) | W1 | Auth | Changes how a module behaves | Every byte written has its meaning stated from a cited source; old value backed up; read back after |
| RO-5 | Coding out a removed module | W1 | Auth, in a project ADR | Other modules stop expecting it; faults in it are no longer reported | **Authorized for the TDI swap project's engine computers** (the bench ECU and its spares; ADR-0045, the owner, 2026-12-03). Other vehicles and projects: none authorized (the owner, 2026-12-02). Discovery, dependency analysis and research are R. Safety-critical systems (airbag, ABS/ESC, steering, brakes): case by case in a vehicle or swap project ADR |
| RO-6 | Initializing a replacement module with the recipient vehicle's VIN | W1 | Auth | The module's identity changes | The VIN is read from the recipient vehicle. The donor module's provenance (part number, serial, software, old VIN, mileage and hours it reports) is recorded first, outside the repo |
| RO-7 | Full firmware or calibration read (backup) | W1 if it needs RO-3, else R | Auth (if W1) | Needs session change or security access on most modules | As RO-3; read twice, hashes must match; stored outside the repo. Built on the simulator (2026-12-03, ADR-0043): `fw read` under the `programming` approval, parked; RequestUpload or ReadMemoryByAddress; stored in `firmware/backups/` with a sidecar only when both reads match |
| RO-8 | Writing firmware or a calibration | W2 | Auth | A failed write can leave a module that won't start | Verified full backup first; stable supply; recovery tried on a simulator or a bench ECU of that type where one exists. Built on the simulator (2026-12-03, ADR-0043): `flash` from a hashed plan (format 2) under the `programming` approval and the plan's confirmation; a stored backup matching the module's identity (else `--force`); parked, engine off; supply voltage where measured; stops and reports where, never retries. Interruption and a re-run tried on the simulator; no module or bench ECU yet (status F37). By hand: `send` (ADR-0031) |
| RO-9 | Engine swap integration | W1/W2 by step | Auth | Combines coding, gateway or CAN translation, and calibrations across two vehicles' systems | One project ADR per swap. The 2013 Jetta 2.0 TDI into the 1987 Bronco II: ADR-0045 |
| RO-10 | Writes to a bench ECU | As the operation | As the operation | Real hardware: it can be damaged | Same plan and approval as on a vehicle; preconditions read the bench supply |
| RO-11 | Adapter configuration writes (ELM327 EEPROM, programmable parameters, baud rate) | W1 | Auth | Can leave the adapter unusable or behaving differently | The tool's own commands send only listed adapter commands. By hand: `send --at` under the `raw` approval (ADR-0032) |
| RO-12 | Initializing a replacement module's mileage or hours | W1 | Auth | It is a distance or hours record | The tool lists what each module reports, and any conflicts, first |
| RO-13 | Resetting a service counter (oil change, inspection interval) | W1 | Auth | Changes a maintenance reminder | Built for UDS: `service-reset` does what the counter's profile row says (ADR-0030) |
| RO-14 | Starting a DPF regeneration (parked, or while driving) | W1 | Auth | The engine computer burns off the filter's soot: the exhaust and filter get very hot, for up to half an hour per the sources | `regen` sends only the start and stop requests of the vehicle's `[[regen]]` row, under the capability that covers them; conditions checked from live readings (`--force` overrides); readings live, Ctrl-C sends the stop. Parked rows: vehicle stopped, engine idling. **The only change allowed while moving:** a row with `mode = "driving"` (ADR-0036). Outdoors, away from anything that burns. No start request is known for any car yet (status F33) |

