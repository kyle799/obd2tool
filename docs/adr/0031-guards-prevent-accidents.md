# ADR-0031: The guards prevent accidents, they do not limit the owner: `send` and the `raw` approval
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03); amended by ADR-0032 (adapter commands); Never list removed by ADR-0033

## Context
Until now a change could only be one of the exact requests a registered capability lists (ADR-0011):
`clear-codes`, `coding` (UDS 2E outside F180-F19F), `active-test` (UDS 2F and 31, outside the airbag and
programming routines). Everything else (security access, ECU reset, KWP coding and adaptation, routines
in the reserved ranges, programming) was refused whatever the owner said, and programming needed a hashed
plan and a runner that does not exist (ADR-0007, ADR-0009). Service resets could only write the value in
the profile row (ADR-0030).

The owner said (2026-12-03): "These guards are supposed to be so you don't accidentally do something, not
so I can't...". Asked how flashing requests should be treated, the owner chose "Same as the rest": the
session approval, no hashed plan and no extra confirmation.

## Decision
- **What a guard is for:** stopping a change nobody meant: a read that turns out to be a write, a change
  without the owner's approval, a change while the vehicle moves, a change nobody can see afterwards. Not
  stopping a change the owner means.
- **`raw` capability:** under the owner's approval of `raw` on a vehicle for a session (as any capability,
  ADR-0011, ADR-0013), every non-empty request on OBD, UDS and KWP2000 passes the guard. Adapter commands
  (RO-11) are not requests to the vehicle and are not covered.
- **`send`** (`send --tx ID | --tp20 ADDR [--uds] | --obd  HEX...`): the owner's own requests, in order, over
  either link (ELM327 or raw CAN). Before anything goes out each request is printed with its service name
  and "read" or "CHANGE"; programming requests (34, 36, 37, 3D, and the erase routine 31 01 FF 00) are also
  marked "PROGRAMMING". Requests that are all reads go at once with no approval. Otherwise: the parked
  check (X3), the `raw` approval, a run log with every request and answer; for a UDS 2E the identifier is
  read first and the old value logged with an undo command.
- **Programming by hand** goes through `send` under `raw`, like everything else (the owner's choice). The
  hashed plan of ADR-0007 section 3 and ADR-0009 stays for a future programming runner, should one be built;
  it is no longer the only way.
- **`service-reset --value HEX`** writes a value the owner chooses instead of the row's.
- **What stays:** reads pass without approval only if they are on the read lists, and adding to those is
  still an ADR (an accident guard: a "read" that writes). The tool's own commands (`clear-codes`,
  `write-did`, `io-control`, `routine`, `service-reset`) keep their exact request lists: those say what each
  command does. Nothing changes while the vehicle moves (X3). An agent sends a change only after the owner
  said so in the current conversation, for that kind of change on that vehicle (ADR-0013): that is the
  guard against the agent's accidents. The Never list (X1, X2, X4) is the owner's policy and is unchanged;
  it says what this project builds and does, and `send` is not a way around it.

## Consequences
- Everything a module accepts can be done from this tool, by the owner, without editing code: security
  access with a key from the manufacturer's procedure, KWP coding and adaptation, resets, flashing.
- A mistyped request under `raw` is sent. The printout before sending and the run log are the protection;
  a failed flash can leave a module that will not start, and nothing in the tool recovers it.
- ADR-0002 and ADR-0011 (exact request lists as the only route for changes), ADR-0007 (the hashed plan as
  the only route for programming) and ADR-0025 (UDS inside TP2.0 for reads only) are amended by this one.
- docs/security.md, docs/restricted-operations.md and CLAUDE.md say the same.
