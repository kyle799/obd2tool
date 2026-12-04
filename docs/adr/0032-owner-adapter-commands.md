# ADR-0032: The owner's own ELM327 adapter commands (`send --at`) under the `raw` approval
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03)

## Context
ADR-0031 let the owner send any request to the vehicle, but adapter configuration writes (RO-11: the
ELM327's programmable parameters, baud rate, saved protocol) stayed refused by `safety.check_at_command`.
The owner asked (2026-12-03) to fix what was still kept from them.

## Decision
- `check_at_command` accepts any adapter command under a `raw` grant. Without one, only the session
  settings and queries on its list pass, as before (they keep the tool's own commands from changing the
  adapter by accident).
- **`send --at CMD...`** sends ELM327 commands typed by the owner, with or without the `AT` prefix. Each is
  printed first as "read" or "CHANGE: adapter setting". All reads: sent at once. Any change: the `raw`
  approval, a run log. No parked check: the adapter is not the vehicle.
- Only with the ELM327 link; `--at` cannot be combined with `--tx`, `--tp20` or `--obd`. Afterwards the tool
  says the adapter may no longer be in the state it expects (unplug it, or `ATZ`).

## Consequences
- RO-11 can be done from the tool. A wrong programmable parameter or baud rate can leave the adapter
  unreachable until it is reset to its defaults (the adapter's own procedure, e.g. `ATPP FF OFF` or
  holding the reset input); the tool does not do that for you.
- The tool's own commands still send only listed adapter commands.
