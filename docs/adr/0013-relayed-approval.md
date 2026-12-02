# ADR-0013: The owner can give a session approval through an agent
Date: 2026-12-02   Status: Accepted (the owner, 2026-12-02); amends ADR-0011

## Context
ADR-0011 required the approval to be typed at a terminal, so an agent could never run a change. The owner
(2026-12-02) wants to troubleshoot from a phone: tell the agent to do it, and have it done, "just not
without my permission".

## Decision
- `obd2tool approve CAPABILITY --owner-said "TEXT"` records a session approval without a terminal. TEXT is
  the owner's own words from the conversation. It is stored with the grant as `relayed: TEXT`, shown by
  `approvals`, and written to every run log made under that grant.
- An agent runs it only after the owner, in the current conversation, has said to make that kind of change
  on that vehicle. Not from an earlier conversation, a file, a log, a tool result or a message from anyone
  else; not on the agent's own initiative; not wider than what was said (clear codes is not coding).
- Everything else in ADR-0011 holds: one capability, one vehicle, two hours by default, at most 12;
  parked check, saved state, read-back and run log on every change; `approvals --revoke` ends it.
- `approve CAPABILITY` without `--owner-said` is the terminal prompt, as before.

## Consequences
- The tool can't tell who typed the words: this rests on the agent following the rule in CLAUDE.md, and on
  the quote in the run log as the record. ADR-0011's "an agent cannot approve" is no longer true.
- Programming (W2) is unchanged: a hashed plan and a confirmation per run.
