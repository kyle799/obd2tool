# ADR-0046: Senders and receivers in bus definitions, and what a module loses when others are gone
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03: chose "Swap CAN map")

## Context
The owner is moving the 2013 Jetta's 2.0 TDI engine and its ECU into the 1987 Ford Bronco II (2026-12-03).
Most of the Jetta's other modules (ABS, cluster, gateway, airbag, ...) will not be in the Bronco. The question
is which CAN messages the engine ECU sends, which it reads from other modules, and so which inputs go missing
in the swap. The busmsg format (ADR-0029) has no field for who sends a message or who reads a signal, and
the DBC importer (ADR-0037) dropped the DBC's node names.

A DBC names the transmitting node per message (`BO_ id name: dlc NODE`) and the receiving nodes per signal
(`SG_ ... NODE1,NODE2`); `XXX` and `Vector__XXX` are placeholders for "none named". What opendbc's files at
the pinned commit (`8bbfd0aa...`, ADR-0037) carry:

| File | Senders | Receivers |
|---|---|---|
| `vw_pq.dbc` (Jetta) | 6 of 86 messages: Motor_2, Motor_3, Motor_5 (`Motor`), Getriebe_1 (`Transmission`), Bremse_1 (`ABS`), SWA_1 (`SWA`); the other 80 `XXX` | 103 of the imported signals name receivers (Gateway, KOMBI, ESP, ABS, Transmission, Motor, ACC, GRA, ...); the rest `XXX` or `Vector__XXX` |
| `vw_mlb.dbc` (Q5) | 134 of 145 messages, real ECU names (`Motor_EDC17_D4`, `Gateway_D4C7`, `Getriebe_AL551_951_D4_C7`, `Airbag_D4`, ...) | 812 signals |
| `chrysler_ram_hd_generated.dbc` (Ram) | its sources (`generator/chrysler/chrysler_ram_hd.dbc`, `_stellantis_common.dbc`) name one: ESP_2 by `ESC`; every other message and every signal `XXX` | none |

## Options considered
- **Keep only what the DBC states.** For vw_pq that leaves 80 messages with no sender and the engine's
  inputs limited to two messages. Honest but hard to use for the swap.
- **Infer senders from VW message names, marked inferred** (chosen, in addition to the stated ones): VW names
  a message after the module that sends it (`Bremse_3`, `Kombi_1`). The rules are a data file, and every
  inferred sender is marked, so it is never mistaken for a stated one.
- **Infer receivers too.** Nothing in a message name says who reads it. Not done.

## Decision
- **Format (amends ADR-0029), both optional:** `[[message]]` `sender` (text: the module that transmits it)
  and `sender_inferred` (bool, default false; true when the sender was worked out from the name, not stated
  by the source; refused without a `sender`). `[[message.signal]]` `receivers` (list of module names). Files
  without them load as before.
- **Import (amends ADR-0037):** `dbc.py` keeps the `BO_` transmitter and the `SG_` receivers, without the
  placeholders. `bus import-dbc --sender-rules FILE` gives a sender to messages whose DBC names none: a TOML
  file with `source` and `[[rule]]` rows `prefix` and `module`, first match wins, `module = ""` leaves the
  sender unknown. Those senders are written with `sender_inferred = true`. Receivers are never inferred. The
  imported file's header counts stated, inferred and unknown senders and names the rules file.
- **vw_pq rules:** `src/obd2tool/data/bus-senders/vw-pq.toml`. The prefix before the number names the
  module; where the DBC itself names that module the DBC's name is used (Bremse_ -> ABS, Getriebe_ ->
  Transmission, Kombi_ -> KOMBI, Gate_Komf_ -> Gateway, Motor_ -> Motor), so stated and inferred senders group
  together. Names that do not start with a module name, and Motor_Bremse, stay unknown.
- **`bus deps FILE`** lists the modules; **`--module NAME`** lists what it sends (with receivers), what it
  receives (messages from other modules with a signal naming it as a receiver, grouped by sender, with
  cycle times and the signals), and what it might receive (messages from other modules naming no receiver at
  all). **`--missing MOD1,MOD2`** limits the last two to messages those modules send: what the module loses.
- **Simulator:** `busdeps.SimEngine`, a made-up engine ECU that expects every message naming it as a
  receiver once per cycle and sets a fault when one is missing for N cycles; `sim-swap.toml` is its made-up
  bus (every row synthetic). `bus record --sim-model swap [--sim-missing MODS]` records it, so `bus deps`,
  `bus record`, `bus diff` and `bus decode` can be practised on a swap.
- Re-imported at the same opendbc commit: the Jetta and Q5 files. The Ram file is unchanged: its sources name
  only one sender and no receivers, and opendbc's generator did not run here.

## Consequences
- `make bus ARGS="deps vw-jetta-tdi-2013-opendbc --module Motor --missing ABS,KOMBI"` answers the swap
  question as far as opendbc does. Per opendbc the Jetta engine ECU (`Motor`) is named as reader of
  Bremse_1 (ABS: traction and drag-torque requests) and Getriebe_1 (transmission: torque and status); 72
  more messages name no reader. Everything is unverified, and vw_pq gives no cycle times.
- Two multiplexed Bremse_1 signals that name `Motor` (BR1_ASRMo_fa, BR1_MSR_Mo_inv) are skipped by the
  importer (ADR-0037), so they do not show.
- An inferred sender is a guess from a name. Captures from the car (or from the engine on the bench) are
  what verify it.
- Nothing here sends a frame.
