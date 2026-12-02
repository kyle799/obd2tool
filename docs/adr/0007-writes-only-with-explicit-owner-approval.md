# ADR-0007: Writes only with the owner's explicit approval of the exact change
Date: 2026-12-02   Status: Proposed (amends ADR-0002 if accepted)

## Context
ADR-0002 makes the tool read-only and says each write capability needs a new ADR. The owner (2026-12-02)
wants the tool to grow into writes (clearing codes, coding, adaptations, coding out removed modules, and
later tuning), with reads as the default and **no change happening without the owner explicitly approving
it, in the form "Yes, X can be done exactly this way".** Approval in general is not enough: the approval is
for one exact change.

## Decision (proposed)
- **Reads stay the default.** The allowlists in `safety.py` are unchanged; every command that only reads
  works as today. Nothing else can reach the adapter outside the write path below.
- **A change exists only as a change plan:** a file under `plans/` naming the vehicle, the module and its
  address, the exact requests (bytes) to send, the preconditions, the backup step (read and save what will
  change, before anything is sent), the check after (read back), and how to undo it. A plan says plainly
  what it changes, in words, next to the bytes.
- **Approval is of that exact plan.** The owner reads the plan and approves it in words ("Yes, <plan> can be
  done exactly this way"). The approval is recorded in the plan with the date and the SHA-256 of the plan's
  content. Any edit to the plan changes the hash and voids the approval.
- **Each run is confirmed again.** At run time the tool checks the hash, prints every request it will send
  and what it changes, checks the preconditions by reading the car (engine speed 0, vehicle speed 0, unless
  the plan is approved for idle), saves the backup, then requires the owner to type the plan's name. Then it
  sends exactly the plan's requests, nothing else, and reads back.
- **Claude never runs a write on its own judgment.** A write runs only after the owner's message in that
  session approves that plan run. Approval in one session, or of another plan, doesn't carry over.
- **Write services are added to the code one at a time**, each with its own ADR stating what it can change
  and with tests that the write path refuses unapproved, edited or unconfirmed plans.
- **Tuning** is a separate per-vehicle project and ADR, always with a verified full backup of the original
  first.
- **Lines that approval doesn't move:** nothing that disables, removes or defeats emissions controls (EGR,
  DPF, catalyst, NOx/SCR/DEF, emissions monitors) on any road vehicle; no immobilizer, key or security-access
  circumvention; nothing writes or runs an active test while the vehicle is moving.

## Consequences
- ADR-0002 stays in force for everything outside an approved plan; its status becomes "Amended by ADR-0007".
- The write path is a second, small route to the adapter; it gets its own tests and its own section in
  docs/security.md.
- Open with the owner: whether the Ram's security gateway is reached only through the authorized unlock
  (AutoAuth) or also through a bypass cable (a security-access question, see the last bullet above).
