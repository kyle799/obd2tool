# ADR-0007: A modular diagnostic and programming architecture; reads by default, each write only with the owner's approval of the exact change
Date: 2026-12-02   Status: Proposed (amends ADR-0002 if accepted)

Revised four times on 2026-12-02 at the owner's request, before acceptance. The first draft covered only
the approval of writes. The second set the architecture. The third recorded the owner's answers on
module removal, the Ram gateway, distance and VIN records, and engine swap ADRs. The fourth separates
approval levels, the sources of each restriction, authoritative mileage, the capability states, and
general-purpose infrastructure from vehicle implementations.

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
are never built (ADR-0002). But a restriction on one operation must not stop work on unrelated ones: a UDS
client, a simulator or a backup store is useful whatever is later allowed to be written with them.

## Options considered
1. **Stay read-only.** Safe, but leaves coding, backups and the swap work to other tools.
2. **A separate write tool or repo.** Duplicates the transport and protocol code, and the two drift apart.
3. **Capability flags** (`--allow-coding`). A flag approves a whole class of change, not one exact change;
   the owner asked for the latter.
4. **One modular tool: vehicle-neutral infrastructure, vehicle knowledge as separate modules and data, and
   one narrow write path that only runs owner-approved plans.** Chosen.

## Decision

### 1. Approval levels: approving the architecture authorizes no physical operation
Four levels, each permitting only what its row says. None implies the next.

| Level | Given by | Permits | Does not permit |
|---|---|---|---|
| Architecture | Accepting this ADR | Building vehicle-neutral software in the structure below; testing it against simulators, transcripts and files | Any physical operation; any addition to the read allowlists; any write capability |
| Capability | Accepting that operation's own ADR | Building that operation and testing it against simulators; registering it | Running it on a bench ECU or a vehicle |
| Plan | The owner's approval in words of one exact plan, bound to its SHA-256 | That plan, on that target, as written | Any other plan; the plan after any edit |
| Run | The owner's message in the session that approves this run, then the owner typing the plan's name | That run, after its checks pass | Later runs; runs in other sessions |

Reads on hardware need what they need today: requests on the read allowlists (ADR-0002) and the owner
present at the car (docs/operations.md). Wherever this ADR or the docs say an operation "can be authorized",
it means: once all four levels are given for it. Nothing in this ADR is itself that authorization.

### 2. General-purpose infrastructure, separate from vehicle implementations
These are built vehicle-neutral. They take vehicle knowledge as input (profiles, manufacturer modules,
files) and contain none of it:

| Area | Contents | Touches hardware? |
|---|---|---|
| Diagnostics | Transports, links (ELM327, ISO-TP, later TP2.0, raw CAN), J1979, UDS and KWP2000 clients | Through the guards only |
| Firmware analysis | Reading images and backups: structure, checksums, CVN computation, comparing two images | No: files only |
| Configuration management | Decoding coding and adaptation data against a definition, diffing, versioning, snapshots and their comparison | No: files only |
| Calibration analysis | Identifying calibrations (calibration ID, CVN), comparing them, recording their source and legal status | No: files only |
| Programming infrastructure | Plan format and checks, write guard, runner, transfer services (UDS 34/36/37), backup and restore, run logs | Through the write guard only |
| Provenance register | Every module seen: identity, origin, readings over time (section 6) | No: built from reads already taken |
| Simulators | Simulated ECUs answering J1979, UDS and KWP like a module | No |

Vehicle knowledge lives only in:
- **manufacturer modules** (`makes/vag`, `makes/stellantis`, `makes/ford`): addressing, module lists, coding
  layouts;
- **vehicle profiles** (`data/vehicles/*.toml`): modules, addresses, what's verified (docs/vehicles.md rules),
  prohibited targets.

Dependency rule: general-purpose code never imports a manufacturer module or reads a profile by name.
Manufacturer modules may use general-purpose code. Once `makes/` exists, a test enforces the direction.
Offline analysis of files has no gate: it changes nothing. A gate applies when a result is to be written
to hardware, by the operation that writes it.

Existing files stay where they are until a move is worth its churn; new code goes in these places.

### 3. Operation classes and gates
Every operation has a class. The class sets its gate:

| Class | Meaning | Gate |
|---|---|---|
| **R** read | Changes nothing on the vehicle or adapter | None beyond the read allowlists (ADR-0002; adding to them needs an ADR and the owner's OK, plus a test) |
| **W1** state change, reversible | Clears codes, runs an active test, changes a diagnostic session or uses security access, writes coding or adaptations | Explicit authorization (section 1), with a backup of exactly what changes and an undo |
| **W2** programming | Writes firmware or a calibration | Explicit authorization, plus a verified full backup, a recovery procedure already shown on a simulator and a bench ECU of the same type, stable supply power |
| **X** prohibited | Never built, never run | None can be given (section 4) |

Some W1/W2 operations also need **regulatory review**: the case-by-case legal check in section 5. These are
marked in docs/restricted-operations.md. A full firmware **read** that needs a session change or security
access is W1: it changes no memory but changes the ECU's state.

docs/capabilities.md records each capability's technical state (supported, unsupported, not researched)
and its gate (none, explicit authorization, regulatory review, prohibited) as separate columns.

### 4. Where each restriction comes from
Three sources. They differ in what they rest on and who can change them, and they are not interchangeable:

| Source | Rests on | Can be changed by |
|---|---|---|
| **Law** | Statutes and rules for a jurisdiction and a vehicle classification. Examples: US Clean Air Act, 42 U.S.C. 7522(a)(3) (removing or rendering inoperative emissions controls on certified vehicles and engines); 49 U.S.C. 32703 (odometer tampering). This repo gives no legal advice; how the law applies to a project is checked in its regulatory review (section 5) | Legislators and regulators. The project only determines the facts and which rules apply |
| **Project policy** | The owner's rules: ADR-0002, this ADR, CLAUDE.md | The owner, by a new ADR that supersedes the old |
| **Agent restriction** | What Claude, the AI assistant working in this repo, will not build or run, whatever the project policy says | Not by this project |

The X list, with its sources:

| X | What | Law | Project policy | Agent restriction |
|---|---|---|---|---|
| X1 | Disabling, removing or defeating emissions controls or monitors | Overlaps it for certified vehicles, but X1 does **not** rest on a legal finding | Yes: ADR-0002, categorical, **any vehicle**, whatever its classification | Yes |
| X2 | Defeating a module's own protection: security access, immobilizer, keys | Can overlap (unverified per case) | Yes: ADR-0002 | Yes |
| X3 | Writes or active tests while the vehicle moves | - | Yes: ADR-0002 | - |
| X4 | Setting chassis mileage, engine mileage or hours to anything but the true value; any VIN but the recipient vehicle's | Yes for the odometer (49 U.S.C. 32703) | Yes: the owner, 2026-12-02 | Yes |

X1 is deliberately broader than the law, so it never waits on a legal question: it is project policy and an
agent restriction at once. Even if the owner changed the policy, the agent restriction would remain.

### 5. Regulatory review, and how it relates to X1
Each engine swap gets its own ADR stating: intended use, the vehicle's classification (road use, model
year, weight class, emissions certification of vehicle and engine), the legal requirements that apply with
their sources, the technical dependencies (modules, networks, immobilizer, gauges, calibrations) and the open
questions. Other operations whose legality depends on classification or jurisdiction (a calibration that
isn't the manufacturer's or the module's own backup, say) get the same review in their ADR.

- **Review asks what the law requires** of a configuration. **X1 is the project's own rule**, outside that
  question. Review can add requirements. It can never grant an exception to X1, X2 or X4.
- **What X1 protects in a swap:** the emissions controls and monitors of the vehicle as configured. That is
  at least every control and monitor the installed engine was certified with, plus every one the vehicle has
  apart from the engine (the evaporative system, for example). Review may require more, never less.
  Taking out the old engine together with its own controls, as part of replacing it, is not by itself X1.
  Running the vehicle without a complete set for the installed engine is.
- **An open regulatory question blocks the physical operations it affects**, until it is answered, and
  nothing else. Protocols, simulators, analysis, CAN translation and research go on.

### 6. Provenance and authoritative records
- **Provenance register** (store, outside the repo): every module the tool has seen, with its identity
  (part number, serial, software, calibration IDs, the VIN it reports), when it was first seen, its origin
  (original to the vehicle, replacement, donor, unknown) and the evidence for that origin. It is fed by
  `ecus --save` snapshots, `compare` and later manufacturer reads. A module whose VIN disagrees with the
  others is flagged (`ecus`).
- **Records kept apart:**

| Record | Where it lives | Rule |
|---|---|---|
| Chassis mileage | Cluster and other body modules; OBD PID A6 where supported | Never set to anything but the true value (X4); a replacement module is initialized only to the authoritative value (RO-12) |
| Engine mileage, engine hours | Engine ECU; PID 7F where supported | Belong to the engine and travel with it in a swap; never falsified (X4) |
| Mileage and hours since rebuild | The tool's own records in the store | Never written to a module |
| Service counters | Cluster or engine ECU | Reset after the service (RO-13); no history changes |

- **Authoritative mileage is established, not selected.** Evidence: dated documents (title or registration
  odometer disclosures, inspection reports, service records) and readings from modules whose provenance is
  **original to this vehicle**. A reading from a donor or unknown-provenance module is evidence of that
  module's own history only, never of the vehicle's, however high or low it is. The owner states the value
  with its evidence. The tool checks the value against the evidence and lists every conflict. It never picks
  a value itself. A conflict that provenance doesn't explain blocks the operation. If the value can't be
  established, nothing is initialized, and the lawful route is a regulatory review question (in the US,
  49 U.S.C. 32704 covers odometer repair and replacement).
- **Replacement-module VIN:** only the recipient vehicle's assigned VIN, read from that vehicle. The donor
  module's provenance is recorded before anything is written (RO-6).

### 7. Module removal
Module discovery, dependency analysis (which modules expect which, what each reports when one is missing)
and configuration research are R and are built. **No module removal is authorized now.** Removing an
emissions-related module is X1. A safety-critical system (airbag, ABS/ESC, steering, brakes) is decided case
by case inside a vehicle or engine swap project ADR, never in general.

### 8. Access methods
How the tool reaches modules is documented per method in docs/access-methods.md: what each reaches, the
authorization it needs, its limits, what's verified. **An access method decides what can be reached, never
what may be sent.** A bypass cable connected by the owner, to the owner's vehicle, is a supported method
(the owner, 2026-12-02; it changes the wiring path and defeats no module's protection). The authorized unlock
(AutoAuth) is too. Owning or connecting hardware authorizes nothing. X2 applies on every method.

### 9. Change plans
- **A change exists only as a plan:** a file naming the target (vehicle and module, a bench ECU, or a
  simulator), the module's address and the identity it must report, the exact requests in bytes and in
  words, the preconditions, the backup step, the read-back and the undo. Every byte written has its meaning
  stated, from a cited source; unknown bytes are not written. A plan touching a prohibited target (named in
  a profile or manufacturer module) is refused.
- **At run time** the tool checks the hash and approval, prints every request and what it changes, reads
  the preconditions (vehicle: engine speed 0, road speed 0 unless approved for idle; bench: supply voltage;
  always: the module's identity matches the plan), takes the backup, requires the owner to type the plan's
  name, sends exactly the plan's requests and reads back.
- **Simulators need no approval**: no hardware changes. **Bench ECUs and vehicles always do.**
- **Claude never runs a write on its own judgment**, and treats acceptance of this ADR or of a capability ADR
  as no authorization to run anything (section 1).

### 10. Logging, validation, recovery
- **Logging:** each run keeps, under `$OBD2TOOL_DATA_DIR/runs/`, the plan, its hash and approval, the identity
  and preconditions read, the backup files with their SHA-256, every request and answer, the read-back and
  the outcome. Never in the repo.
- **Validation before sending:** plan schema; target identity; preconditions; backup read twice with
  matching hashes. **After:** the read-back equals the plan's expected values; for W2, the ECU's checksum or
  CVN matches the calibration written.
- **Abort rules:** stop at the first unexpected answer; no automatic retries of a write; print where it
  stopped and the undo.
- **Recovery:** every plan carries its undo (W1: write the backup back). W2 also carries the module's
  recovery procedure, proven first on a simulator and a bench ECU.

## Consequences
- ADR-0002 stays in force for everything outside an approved plan; its status becomes "Amended by ADR-0007".
  On a bench, "engine off" becomes "not installed in a vehicle, on a bench supply". ADR-0002's
  "circumventing ... security access" is read as X2 above: a gateway bypass cable on the owner's vehicle is
  not covered by it.
- Each write capability still gets its own ADR, and so do new read services (manufacturer reads need
  addressing commands such as `ATSH`).
- The write guard is a second route to the adapter, with its own tests (unapproved, edited, unconfirmed,
  wrong-identity and prohibited-target plans never reach the adapter) and its own section in
  docs/security.md.
- Docs: docs/capabilities.md (technical state and gate per capability), docs/roadmap.md,
  docs/restricted-operations.md, docs/access-methods.md.
- Some swap or tuning paths will be blocked by the X list. They are recorded as blocked, and the rest of the
  work goes ahead.
- Open: the owner's acceptance of this ADR.
