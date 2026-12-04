# ADR-0009: Plan format: canonical JSON, a SHA-256 digest, and a confirmation bound to plan, target and session
Date: 2026-12-02   Status: Accepted (the owner, 2026-12-03: "Yes, accept and build"); amended by ADR-0043 (format 2 for programming runs, `programming` registered, confirmation by the plan's SHA-256 too)

Scope since ADR-0011 (2026-12-02): plans are for W2 (firmware and calibration programming) only. W1
changes use the session approval instead.

## Context
ADR-0007 section 3 says every hardware state change runs from an immutable plan: the target and its
identity, the exact requests and their effects, payload hashes, preconditions, backup, expected read-back
and recovery steps, with a SHA-256 digest, and one confirmation bound to the digest, the target identity
and the execution session. Roadmap phase 5 (write infrastructure, simulator only) needs the file format
before the guard, runner and run log can be built.

## Options considered
1. **TOML**, like the parameter data (ADR-0004). Readable, but it has no single canonical form to hash, and
   plans are produced by tools more than written by hand.
2. **JSON, hashed as canonical JSON.** Chosen. Snapshots and transcripts are already JSON; the standard
   library reads and writes it; sorted keys and fixed separators give one byte string per content.
3. **Hash the file's bytes.** Simpler, but re-saving or re-indenting a plan would void a confirmation
   without any change to what is sent.

## Decision
- **A plan is one JSON object, format 1** (`src/obd2tool/plan.py` holds the field list):
  `kind`, `format`, `name`, `capability`, `class` (W1 or W2), `target` (vehicle, access method, protocol,
  address, identity fields the live module must report), `preconditions` (engine off or idle, stationary,
  minimum voltage), `backup` (reads saved first), `steps` (request, expected answer, effect, lasting
  effect, artifact), `artifacts` (name, SHA-256, size), `readback`, `recovery`, optional `notes`.
- **Validation is strict.** Unknown fields are errors at every level. A plan with no backup, no read-back
  or no recovery steps is invalid; `stationary` must be true; a W2 plan must name a hashed artifact and
  every listed artifact must be used by a step.
- **Requests are checked against lists, never free-form.** `backup` and `readback` requests must pass the
  read allowlist in `safety.py` for the plan's protocol. A step's service must belong to the plan's
  capability, or be a read. Capabilities live in `plan.CAPABILITIES`, which is **empty**: each entry is
  added by that operation's own ADR. Until then no plan validates and none can be confirmed.
- **Digest:** SHA-256 over the plan as JSON with sorted keys, `,` and `:` separators, UTF-8. Formatting
  and key order don't change it; any content change does.
- **Confirmation:** given only for a valid plan, after the live module's identity matches every identity
  field in the plan, by typing the plan's name exactly. It records the plan digest, a SHA-256 of the live
  identity, the session id and the time. `check_confirmation` rejects a changed plan, a different or
  changed module, another session, and a confirmation older than 15 minutes
  (`CONFIRMATION_MAX_AGE_S`). Mismatch messages name the fields, never the values (a value may be a VIN).
- **Where plans live:** `$OBD2TOOL_DATA_DIR/plans/`, outside the repo: identity fields can identify a
  vehicle. Test plans are synthetic.
- **`obd2tool plan FILE`** shows a plan as it would be shown for confirmation, its digest, and every
  validation error. Offline: it opens no adapter.
- **Not in this ADR:** the write guard, the runner, single use of a confirmation, the run log and the
  backup store. They are the rest of phase 5 and get their own ADR. `plan.py` imports no link or transport.

## Consequences
- `tests/test_plan.py` covers the format, the digest, each rejection, and that no capability is registered
  and the module has no path to the adapter.
- `safety.py` and its allowlists are unchanged. Nothing new can be sent to a vehicle or an adapter.
- Floats in a plan (the minimum voltage) are hashed in Python's JSON form. Another implementation (the
  ESP32, an app) must produce the same form or treat the digest as opaque.
- A format change is format 2 and a new ADR; confirmations never carry over between formats.
