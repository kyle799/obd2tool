# ADR-0007: A modular diagnostic and programming architecture; reads by default, each write only with the owner's approval of the exact change
Date: 2026-12-02   Status: Proposed (amends ADR-0002 if accepted)

Revised 2026-12-02 at the owner's request, before acceptance: the first draft covered only the approval of
writes; this version sets the architecture the writes sit in.

## Context
ADR-0002 makes the tool read-only and says each write capability needs a new ADR. The owner (2026-12-02)
wants a general-purpose tool that grows into:

- identifying and discovering every ECU on a vehicle;
- backups of firmware and configuration, and restoring them;
- manufacturer-specific protocols (Audi/VW KWP2000 over TP2.0 and UDS, the Ram behind its security gateway,
  Ford EEC-IV self-test);
- coding and adaptations the owner authorizes;
- testing against bench-mounted and simulated controllers;
- integrating custom engine swaps;
- managing calibrations for supported, lawful applications;
- explicit authorization, full logging, validation and recovery for every change.

Two things pull against each other. The write path must be hard to reach by accident, and some operations
must never be built at all (ADR-0002: emissions controls, immobilizer and security-access circumvention).
But a restriction on one operation must not stop work on unrelated ones: a UDS client, a simulator or a
backup store is useful whatever is later allowed to be written with them.

## Options considered
1. **Stay read-only.** Safe, but leaves coding, backups and the swap work to other tools.
2. **A separate write tool or repo.** Duplicates the transport and protocol code, and the two drift apart.
3. **Capability flags** (`--allow-coding`). A flag approves a whole class of change, not one exact change;
   the owner asked for the latter.
4. **One modular tool: shared core, protocol and manufacturer modules, and one narrow write path that only
   runs owner-approved plans.** Chosen.

## Decision

### Layers and modules
Vehicle-specific code never goes in the core. Each layer depends only on the ones below it.

| Layer | Holds | Vehicle-specific? |
|---|---|---|
| Transport | Lines or frames to an adapter: serial ELM327, replay, recorder; later SocketCAN, the ESP32 | No |
| Link | ELM327 session, ISO-TP, later VW TP2.0 and raw CAN | No |
| Protocols | SAE J1979 (today's `obd.py`), ISO 14229 UDS client, KWP2000 client | No |
| Guards | Read allowlists (`safety.py`, ADR-0002); the write guard that admits only approved plans | No |
| Plans and runner | Plan format, approval record, preconditions, backup, send, read back, undo, run log | No |
| Store | Snapshots and backups, content-hashed, outside the repo (`$OBD2TOOL_DATA_DIR`) | No |
| Simulators | Simulated ECUs (J1979, UDS, KWP) that answer like a module, for tests and development | No |
| Manufacturer modules | One package per make (`makes/vag`, `makes/stellantis`, `makes/ford`): addressing, module lists, how a make's coding is laid out | Yes, per make |
| Vehicle profiles | One data file per vehicle (`data/vehicles/*.toml`): modules, addresses, what's verified (docs/vehicles.md rules) | Yes, per vehicle |
| Operations | One module per write capability, registered with its class (below) and its ADR | Per capability |

Existing files stay where they are until a move is worth its churn; new code goes in these places.

### Operation classes
Every operation the tool can perform has one class. The class decides what it needs, nothing else does.

| Class | Meaning | Needs |
|---|---|---|
| **R** read | Changes nothing on the vehicle or adapter | On the read allowlists (ADR-0002). Adding to a list: an ADR and the owner's OK, plus a test |
| **W1** state change, reversible | Clears codes, runs an active test, changes a diagnostic session or uses security access, writes coding or adaptations | Its own ADR; then for each run an approved plan (below) with a backup of exactly what changes and an undo |
| **W2** programming | Writes firmware or a calibration | W1's needs plus: a verified full backup of that ECU, a recovery procedure already shown to work on a simulator and on a bench ECU of the same type, stable supply power, and a calibration source allowed by docs/restricted-operations.md |
| **X** prohibited | Never built, never run; no approval changes this | Listed in docs/restricted-operations.md with the reason |

A full firmware **read** that needs a session change or security access is W1: it changes no memory but
does change the ECU's state.

### Restrictions are per operation
- Each restricted operation is written up on its own in **docs/restricted-operations.md**: what it is, its
  class, why it's restricted, the constraints that apply. Changing an entry needs the owner's OK; making
  an X operation buildable is not possible under this ADR.
- A restriction attaches to the **operation**, not to a service, a layer or a make. UDS WriteDataByIdentifier
  writes coding (W1) and could also write an emissions setting (X): the service is built; the prohibited
  targets are refused.
- Prohibited targets are named where they're known: in the vehicle profile (`prohibited = true` on a module,
  DID or coding field, with its source) and in the manufacturer module. A plan that touches one is refused.
- **A plan may only write bytes whose meaning it states, from a cited source.** Unknown bytes are not
  written, so an undocumented emissions or immobilizer setting can't slip through as "unknown".
- Shared infrastructure (protocol clients, simulators, the plan runner, the store) is built and tested
  regardless of what any one operation is allowed to do.

### Reads stay the default
The read allowlists in `safety.py` keep working as today. The only other route to the adapter is the write
guard, and it only admits a plan that passes every check below. Nothing in the protocol or manufacturer
layers can send on its own.

### Change plans and authorization
- **A change exists only as a plan:** a file naming the target (vehicle and module, a bench ECU, or a
  simulator), the module's address and the identity it must report (from `ecus` or a manufacturer read:
  part number, software version, calibration ID), the exact requests in bytes and in words, the
  preconditions, the backup step, the check after (read back) and the undo.
- **Approval is of that exact plan.** The owner reads it and approves it in words ("Yes, <plan> can be done
  exactly this way"). The approval is recorded in the plan with the date and the SHA-256 of the plan's
  content; any edit changes the hash and voids it.
- **Each run is confirmed again.** At run time the tool checks the hash, prints every request and what it
  changes, checks the preconditions by reading the target (on a vehicle: engine speed 0, vehicle speed 0,
  unless the plan is approved for idle; on a bench: supply voltage; always: the module's identity matches
  the plan), takes the backup, then requires the owner to type the plan's name. It sends exactly the plan's
  requests, nothing else, and reads back.
- **Simulators need no approval**: no hardware changes. **Bench ECUs and vehicles do**: both are real
  hardware.
- **Claude never runs a write on its own judgment.** A write on hardware runs only after the owner's message
  in that session approves that plan run. Approval in one session, or of another plan, doesn't carry over.

### Logging, validation, recovery
- **Logging:** every run keeps, under `$OBD2TOOL_DATA_DIR/runs/`, the plan, its hash and approval, the
  identity and preconditions read, the backup files with their SHA-256, every request and answer, the
  read-back and the outcome. Never in the repo (it holds the VIN).
- **Validation before sending:** plan schema; target identity; preconditions; backup read twice with
  matching hashes. **After:** read-back equals the plan's expected values; for W2, the ECU's checksum or
  CVN matches the calibration written.
- **Abort rules:** stop at the first unexpected answer; no automatic retries of a write; print where it
  stopped and the undo.
- **Recovery:** every plan carries its undo (W1: write the backup back). W2 operations also carry the
  module's recovery procedure (bootloader or manufacturer recovery), proven first on a simulator and a
  bench ECU.

### Lines that no approval moves (unchanged from ADR-0002)
Nothing that disables, removes or defeats emissions controls (EGR, DPF, catalyst, NOx/SCR/DEF, emissions
monitors) on any road vehicle; no immobilizer, key or security-access circumvention; nothing writes or runs
an active test while the vehicle is moving. Details and the other restricted operations:
docs/restricted-operations.md.

## Consequences
- ADR-0002 stays in force for everything outside an approved plan; its status becomes "Amended by ADR-0007".
  On a bench, where there is no engine, "engine off" becomes "not installed in a vehicle, on a bench supply".
- Each write capability still gets its own ADR (as ADR-0002 requires); this ADR sets where it lives and what
  it must provide. So do new read services (manufacturer reads need addressing commands such as `ATSH`).
- The write guard is a second route to the adapter. It gets its own tests (unapproved, edited, unconfirmed,
  wrong-identity and prohibited-target plans never reach the adapter) and its own section in docs/security.md.
- New docs: docs/capabilities.md (capability matrix), docs/roadmap.md (phases), docs/restricted-operations.md.
- Some engine-swap or tuning paths will be blocked by the X list (an immobilizer delete, say). Those are
  recorded as blocked; the rest of the swap work goes ahead.
- Open with the owner (status F7): which modules may be coded out once removed; whether the Ram's gateway
  is reached only through the authorized unlock (AutoAuth) or also through a bypass cable; the proposed
  additions to the X list (odometer, another vehicle's VIN).
