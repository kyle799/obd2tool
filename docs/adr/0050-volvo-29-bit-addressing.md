# ADR-0050: Volvo's 29-bit module addressing through the ELM327 (`modules --volvo`)
Date: 2026-12-04   Status: Accepted (the owner, 2026-12-04)

## Context
The owner has a 2019 Volvo XC90 T5 with engine trouble (check engine light, rough idle or misfire, power
loss, hard start) and made it the first job of 2026-12-05. To build this they answered "Accept, build it".

Public sources (docs/vehicles.md, "2019 Volvo XC90"; all unverified on the car) say:
- generic OBD-II on SPA cars runs on 11-bit ids at 500 kbit/s (ELM327 protocol 6): 7DF and 7E0, answers 7E8;
- Volvo's own module reads run on the same pins on 29-bit ids: request `1C000000 | 0E80 << 13 | module`,
  answer `1C000000 | module << 13 | 0E80`, the tester being 0x0E80 and each module a 13-bit number (engine
  0x1630: 1DD01630 / 1EC60E80);
- the published ELM327 examples set those headers with `ATCP1D` and a 3-byte `ATSH`, in protocol 7.

The tool sent a 29-bit header as one 4-byte `ATSH` and never left the protocol the search found, so on an
11-bit car a 29-bit request went out with the wrong id length. Discovery only tried the 18 DA tt F1 form.

## Decision
- Three commands go on the adapter read list in `safety.py`; each changes the adapter's session in RAM:
  - `ATCP00`-`ATCP1F`: the top five bits of a 29-bit header;
  - `ATSH` with three bytes: the rest of a 29-bit header;
  - `ATTP6`-`ATTP9`: switch to another CAN protocol (11 or 29-bit ids, 500 or 250 kbit/s). `ATTP` saves a
    protocol to the adapter's EEPROM only with memory on (datasheet, "TP h"); the link sends it only after
    the adapter accepted `ATM0`, and otherwise stops with a message. `ATSP` with a number stays off the
    list: it writes the EEPROM at once.
- The ELM327 link switches to the protocol with the other id length at the same bit rate when a request
  needs it, and back to the protocol the search found before an OBD-II broadcast. Every 29-bit header is
  sent as `ATCP` plus a 3-byte `ATSH` (also for 18 DA tt F1 and the 18 DB 33 F1 broadcast).
- `Target.volvo(module)` builds the pair; `Target.from_tx` recognises a 1DD0xxxx request id, so `did`,
  `module-dtc`, `sweep` and `backup` take `--tx 1DD01630` as they are.
- `modules --volvo [RANGES]` sends UDS `3E 00` to each module number (default 1600-16FF, 1800-18FF,
  1A00-1AFF, the ranges public sources name) and reads the usual identifiers from each that answers.
- No UDS list changes: the reads are those of every UDS module.
- The practice car gets a made-up Volvo-addressed module at 1630, so the commands can be practised with
  `--sim`.

## Consequences
- Volvo SPA modules can be found and read with the vLinker, no new hardware.
- `canlink.py` (SocketCAN) needs nothing: it already sends any id above 0x7FF as a 29-bit frame.
- Whether the vLinker FS accepts `ATTP` and `ATCP` as the datasheet says is checked at the first visit.
- Volvo's service functions run over Ethernet (DoIP) on SPA cars; those stay out of reach until a DoIP
  transport and cable exist (another ADR).
- The id pattern and the module numbers are from public sources (OBDb's Volvo-XC90 captures, the WiCAN
  firmware's Volvo profiles, polestar-diag, python-doipclient issue 2); only the arithmetic is taken, no
  data rows.
