# ADR-0038: VW TP2.0 recovery: setup retries, retransmission, reopening for reads, a report of what it took
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03: chose "TP2.0 reliability (F25)")

## Context
TP2.0 on the 2009 Audi Q7 was not reliable on the first visit (2026-12-03, vLinker FS reporting
`ELM327 v2.3`; docs/status.md F25). Five recordings of `modules --tp20` exist on the owner's machine,
outside the repo. They hold the commands and the adapter's answers, not times, so the windows below are
the adapter's `ATST` settings, not measured times. What they show:

| # | What happened | Recording |
|---|---|---|
| 1 | Every channel setup got `NO DATA` with frames padded to 8 bytes | scan 1 (fixed by `ATV1`, ADR-0024) |
| 2 | With a 200 ms listen window the module sent its setup answer 11 times, and the parameters request (A0) that followed got no answer: it left too late | scan 3 (03, 05, 07, 1F, 20) |
| 3 | With a 200 ms window during data, a frame waiting for our ACK came three times (the original and two repeats), then the module closed the channel (A8). The module's T1 from our A0 is 100 ms | scan 4 (03, 05, 07) |
| 4 | Frames of an answer never reached the tool: frames 4 and 5 of 6 (03), frames 0 to 5 of 7 (05), everything after frame 1 (34, 52). They arrived while the adapter was between two commands; the module asks for an ACK only at the last frame, so it never repeats them | scan 5, 40 ms window |
| 5 | Slow answers: "response pending" (`7F 1A 78`) only after four or five channel tests (20, 21, 31, 3C), up to eight pendings in a row; 31 then closed the channel without an answer, 3C answered after the eighth | scan 5 |
| 6 | A second message started in the answer to our ACK (2A, 3F) | scan 5 (kept since 2026-12-03, commit 7fa2318) |
| 7 | Addresses 01 (engine) and 02 (transmission) never answered a setup | all scans |

Every module answered its parameters with `A1 0F 8A FF 4A FF`: block size 15, T1 100 ms, T3 10 ms.

The public TP2.0 description used for tp20.py (jazdw.net/tp20) defines the parameters (block size; T1
"time to wait for ACK"; T3 "interval between two packets"; A0 for the module's side, A1 for ours), the ACK
(`B` ready, `9` not ready) and the channel test, but says nothing about missing ACKs, retransmission,
retries or keep-alive timing. OVMS3's TP2.0 poller (MIT, `vehicle_poller_vwtp.cpp`, read as a reference,
no code copied) aborts a transfer on an out-of-sequence frame and closes the channel on timeouts.

Until now one failure anywhere ended the request; only `sweep` reopened a closed channel itself.

## Options considered
- **Tune the timing again and nothing else.** Item 4 cannot be fixed by timing through an ELM327: it
  listens only while a command runs, and frames that need no ACK are never repeated.
- **Leave recovery to each command** (as `sweep` did). Every command would repeat the same logic, and
  most commands have none.
- **Recovery inside the channel, reads only, counted.** Chosen.
- **Also resend changes.** Rejected: a change whose channel failed may have been carried out; sending it
  again could do it twice.

## Decision
- `tp20.Timing` holds every TP2.0 time and count (docs/configuration.md). The block size, T1 and T3 of the
  module's A1 answer replace the defaults for the channel: T1 is how long we wait for the module's ACK,
  T3 the least gap between two data frames of one message of ours. The adapter's listen window stays
  inside the T1 our A0 gave the module (8A, 100 ms).
- Channel setup is tried twice (`setup_tries`). A refusal (D6-D8) is not repeated. A setup that answered
  but whose parameters did not gets a disconnect (A8) before the next try.
- A block of ours without its ACK: up to `ack_retries` (2, as the Q7's modules did) channel tests while
  waiting about T1, then the block is sent again with the same sequence numbers, from the frame the ACK
  names if it names one inside the block. Data frames from the module count as the ACK. Only for reads.
- A sequence gap (lost frames), a disconnect from the module, a module silent after `polls` channel tests,
  or no ACK after every retransmission ends the channel (A8). A request that passes the read lists on its
  own (`safety.check_kwp_request` / `check_uds_request` without a grant) is then sent again once
  (`read_resends`) on a new channel, after the session request the module had accepted on the old one
  (`10 89`, ADR-0010).
- A change (any request that needs a grant) is never sent twice, neither as a block nor as a request. If
  any of its frames left before the channel failed, `UnknownOutcome` says the change was sent and its
  outcome is unknown; if none left, the error says it was not sent. A change does not reopen a closed
  channel.
- Keep-alive: a channel test after `keepalive_s` without traffic; no A1 after `keepalive_tries` tests, or
  an A8, ends the channel, and the next read opens a new one.
- `tp20.Report` counts per module what each recovery took (setup retries, retransmissions, repeats ACKed
  again, lost frames, disconnects, silences, reopens, reads sent again, recovered, given up, unknown
  outcomes) with timed events. When anything happened, the run prints it on stderr, writes it to
  `logs/...-tp20.jsonl`, and `--record` adds it to the recording as `tp20`. Recordings also get `ms` and
  `took_ms` per exchange, so the next visit has times.
- The simulator injects each fault on purpose, seeded and deterministic (`sim.Faults`), on the ELM327 path
  and the simulated CAN bus; its modules repeat an unacknowledged frame twice and then close, as the Q7's
  did. `tests/test_tp20_faults.py` covers each fault, the recovery, giving up, and that a change is not
  sent again.

## Consequences
- More frames can leave per request: repeated setups, channel tests while waiting for an ACK, a read's
  block again, a disconnect, a new channel and the read again. All are frames `tp20.check_frame` already
  allowed; nothing new is sent, and the guard is unchanged.
- A scan tries every silent address twice: about twice as long over addresses where nothing answers.
- `sweep` counts the channel's own reopens in its `reopened`.
- A change that fails mid-way now says its outcome is unknown instead of a plain link error.
- Item 4 is recovered, not prevented: a read whose frames are lost twice still fails, and says so.
- Unverified on a car: how a real module takes a retransmitted block or an ACK that names an earlier
  frame (the description does not say), whether the timings suit other adapters, and why 01 and 02 do not
  answer (the second setup try is the only thing added for them).
