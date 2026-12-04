# ADR-0007 — Diagnostic and programming architecture

**Status** — Accepted (the owner, 2026-12-02); amended by ADR-0010 (sessions), ADR-0011 (W1 approval), ADR-0026 (scope) and ADR-0031 (raw sends; programming by hand without a plan)
**Date** — 2026-12-02  
**Related decision** — ADR-0002 establishes the read-only baseline. This proposal adds a guarded path for supported hardware state changes.

## Context

The tool needs one platform for ECU discovery and diagnostics, firmware and configuration backup and restore, offline firmware and calibration analysis, supported coding and service operations, and engine swap integration. Vehicle protocols and ECU behavior vary, while transport, validation, audit, and recovery are shared. A wrong target or an unrecoverable write can damage a controller or compromise a vehicle record.

## Decision

### 1. Share the infrastructure and isolate vehicle knowledge

| Area | Responsibility |
| --- | --- |
| Diagnostics | Shared transports and protocol clients, with hardware access through the read allowlist or the guarded operation runner. |
| Firmware analysis | Offline identification, integrity checks, and comparison of firmware images and backups. |
| Configuration and calibration | Offline decoding, snapshots, diffs, versioning, and artifact provenance. Record calibration identity, source, and target compatibility. Apply artifacts through the guarded runner. |
| Programming | Shared plan validation, execution guard, backup and restore, read-back, and run records. |
| Provenance | A local register built from saved observations, including module identity, origin, and the evidence for it. |
| Simulators | Protocol behavior and failure cases for repeatable tests without a live hardware connection. |

Manufacturer modules (`makes/vag`, `makes/stellantis`, `makes/ford`) supply addressing, module discovery, and coding definitions. Vehicle profiles (`data/vehicles/*.toml`) supply verified vehicle-specific facts, compatibility, and target restrictions under the rules in `docs/vehicles.md`. Common code accepts these definitions as inputs. Manufacturer modules may depend on common code. Add a dependency test when `makes/` is introduced. Keep existing files in place until a move has a concrete benefit.

### 2. Keep hardware reads allowlisted and state changes guarded

| Class | Scope | Gate |
| --- | --- | --- |
| R — Read | Operations with no vehicle state change. Adapter state changes are limited to the documented setup for that read. | Use the read allowlist and follow `docs/operations.md`. |
| W1 — State change | Coding, adaptations, active tests, code clearing, and session changes or authorized security access, even when the intended result is only a read. | Confirm the exact run. Capture relevant pre-change state and verify the undo where available. Show lasting effects before confirmation, such as loss of diagnostic history after code clearing. |
| W2 — Programming | Firmware or calibration programming, including restores that write firmware or calibration. | Confirm the exact run, verify a complete recoverable backup, confirm stable supply power, and require a validated recovery procedure. Demonstrate recovery in simulation and on an equivalent bench ECU before vehicle use. For bench validation, require a confirmed plan and a documented safe recovery route. |

Use documented access methods that preserve vehicle gateway and module protections. Apply the same operation checks to every access method, including bench connections. Route every hardware state change through the guarded runner. Enforce existing operation and target restrictions at that boundary, and reject unknown capabilities and arbitrary raw requests. Keep offline analysis and isolated simulators independent of the hardware path.

### 3. Confirm, verify, and recover each hardware run

1. **Prepare.** Build an immutable plan from a supported capability and verified inputs. Include the target, module address and identity, exact requests and their effects, payload hashes, preconditions, backup, expected read-back, and recovery steps. Reject unknown request content and mismatched or unverified artifacts. Compute the plan's SHA-256 digest.
2. **Confirm.** Show the owner the target, exact changes, and lasting effects. Bind one explicit confirmation to the plan digest, target identity, and current execution session. Plan or target changes, expired sessions, new attempts, and recovery writes each require a fresh confirmation.
3. **Validate and execute.** Verify the plan schema and digest, live target identity, compatibility, and operation-specific preconditions. Keep the vehicle secured and stationary throughout writes and active tests. Require engine-off conditions unless the operation calls for stationary idle. Check supply voltage, and verify the backup before changing persistent state. For W2, verify the full backup with matching independent reads or an equivalent documented integrity check. Stop if a prerequisite fails. Send only the confirmed requests.
4. **Verify and recover.** Check read-back against expected values and verify ECU-reported integrity values where available. On an unexpected response, lost precondition, interruption, or verification mismatch, stop at the procedure's safe stop point and record the last confirmed step and any uncertain effects. Use the validated recovery procedure under the same safeguards. Block automatic write retries and rollback.
5. **Log.** Keep the plan, digest, confirmation, live target identity, preconditions, backup references and hashes, requests and responses, read-back, and outcome under `$OBD2TOOL_DATA_DIR/runs/`. Include blocked attempts and recovery. Keep logs outside the repository with restricted access and omit credentials and security secrets.

### 4. Preserve provenance and keep vehicle records distinct

- Keep module identity, first observation, software and calibration identifiers, reported VIN, origin (original, replacement, donor, or unknown), and supporting evidence in the local provenance register. Use `ecus --save`, `compare`, and verified manufacturer reads as inputs. A VIN mismatch is a flag for investigation. Offline comparisons can show a VIN change without displaying the VIN.
- Establish authoritative chassis mileage from dated records and readings from modules verified as original to the vehicle. Donor and unknown-provenance readings describe that module's history only. The owner supplies the value and supporting evidence. The tool reports conflicts and blocks initialization if the value cannot be established or a material conflict remains unexplained.
- Keep engine mileage and hours with the engine. Keep since-rebuild figures in the local store. Keep service counters separate and reset them only after the corresponding service through a supported operation. A replacement module may receive only the authoritative chassis mileage and the VIN assigned to the recipient vehicle, as applicable to the supported repair. Verify that VIN against the recipient vehicle and record donor provenance before any approved initialization.

## Alternatives Considered

| Alternative | Trade-off |
| --- | --- |
| Keep the platform read-only | Simpler hardware boundary. Authorized coding, restoration, and programming would remain outside the platform. |
| Maintain a separate write tool | Stronger process separation, with duplicated transport, target validation, and recovery logic that could drift. |
| Enable writes through a broad capability flag | Simple to operate, with authorization too broad to bind to a specific change and target. |
| Use one modular platform with a guarded runner | Reuses diagnostics and validation while enforcing exact-run authorization at the hardware boundary. This is the proposed design. |

## Assumptions and Open Decisions

- **Baseline.** ADR-0002 and existing operating limits remain in force while this proposal is pending.
- **Design decision pending.** Adopt the shared runner and exact-run confirmation for connected hardware.
- **Evidence pending by target.** Confirm protocol support, compatible firmware and configuration, safe preconditions, and backup and recovery behavior before listing a target as supported for a state-changing operation.

## Consequences

- Manufacturer modules reuse the same plan, validation, and recovery infrastructure. Each supported target still needs its own verified definitions and test evidence.
- Test that altered, replayed, unconfirmed, wrong-target, and blocked operations never reach the adapter. Exercise backup failure, interrupted runs, read-back mismatch, and recovery in simulation and on supported bench hardware as applicable.
- Track verified target coverage in `docs/capabilities.md` and supported connections in `docs/access-methods.md`.
