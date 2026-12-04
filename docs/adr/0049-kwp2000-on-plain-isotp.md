# ADR-0049: KWP2000 on plain ISO-TP (`--kwp-tx`) and `probe`
Date: 2026-12-04   Status: Accepted (the owner, 2026-12-04)

## Context
The owner (2026-12-04): "I won't be able to get to the Jetta for a while we'll get as much as we can from
this, first", meaning the 2009 Q7, and "full sweep and maybe even test and see what and if we communicate
with". On the Q7 (2026-12-03) 25 modules answered a TP2.0 channel setup, but the engine computer at 01 did
not; the engine answers OBD-II at 7E8. Which protocol it speaks on its physical ids (7E0/7E8) is not known.
Some engine computers of the TP2.0 years answer KWP2000 (ISO 14230-3) carried by plain ISO-TP rather than
through a TP2.0 channel. The tool could send KWP2000 only inside TP2.0 (ADR-0008), and UDS only on ISO-TP.

Public sources (docs/vehicles.md, 2026-12-04) give this engine as a Bosch MED9.1 that speaks KWP2000
over TP2.0 at 01, as VCDS reaches it. On every Q7 scan, 01 and 02 were the first two setups and got no
answer while 03 answered at once, so the setup itself (the first frames, or the 40 ms listen window) is
as likely a cause as the protocol.

## Decision
- `ObdLink.kwp(target, payload)` sends one KWP2000 request on plain ISO-TP to one module, after
  `safety.check_kwp_request`: the same KWP2000 read list as inside TP2.0 (ADR-0002, ADR-0010, ADR-0016).
  No list changes.
- `KwpIsoTp` (`kwpisotp.py`) has the shape of an open TP2.0 channel, so the KWP2000 reads in kwp.py
  (identification, codes, measuring blocks, supported functions) work on it unchanged. A change through it
  is refused (`request_uds` with any grant).
- `module-dtc`, `blocks` and `module-functions` take `--kwp-tx ID` (and `--kwp-rx`) instead of `--tp20`.
- `probe --tx ID [--tp20 ADDR] [--save]` tries one module every way, identification reads only: UDS
  testerPresent and `22 F187/F189/F191/F197`, KWP2000 `1A 9B` on ISO-TP, and with `--tp20` a channel
  setup, `1A 9B` and UDS `22 F187` inside it. The TP2.0 setup is tried with listen windows of 40, 40, 100
  and 250 ms until one answers, each a single setup frame. It prints each outcome (answered, refused, no answer) and
  which protocols answered.

## Consequences
- The Q7 engine's protocol is settled on the next visit with one command, before anything else is tried.
- What the tool sends changes only by the new commands and options; each request is one already on a read
  list. A refused read still says which protocol the module speaks.
- Writes over plain-ISO-TP KWP2000 are not built; `send` stays the owner's path for anything else
  (ADR-0031).
- Simulator only until the Q7 visit: the simulator's engine can answer KWP2000 on 7E0 (`UdsModule.kwp`).
