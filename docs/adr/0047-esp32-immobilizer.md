# ADR-0047: The Bronco II's immobilizer is the owner's own, on the ESP32 board; the VW immobilizer is turned off in the swap's engine computer
Date: 2026-12-03   Status: Accepted (the owner, 2026-12-03)

## Context
ADR-0045 left the TDI swap's immobilizer as an open question. The VW engine computer won't run unless the
Jetta's immobilizer answers it; Ross-Tech's general notes put that immobilizer in the cluster with the key
reader (unverified for this car). Two approaches were put to the owner on 2026-12-03:

- **A.** Keep the VW immobilizer (cluster and key reader hidden in the Bronco) and add the ESP32 board on top.
- **B.** Turn the VW immobilizer off in the engine computer and let the ESP32 board be the immobilizer.

The owner had asked for "a custom immobilizer built into the esp that will handle the truck computer and
we'll be able to remotely access and track", then chose: "I think the esp should replace it. I think I can
build a better one."

## Decision
- **B.** The Bronco II's immobilizer is the ESP32 board's. No VW cluster or key reader goes into the Bronco.
- **The engine computer runs without the VW immobilizer.** Its software is changed to not wait for it. This
  is a coding/flash change to the swap's engine computers (RO-5 and RO-8 under ADR-0045). It is done first on
  a spare engine computer on the bench, after that spare's backup (RO-7). The request or file that does it
  comes from the bench work; none is known yet.
- **What the board does** (firmware and wiring in `~/truck_computer`, not changed from here):
  - holds the start: relays on the starter, and on the engine computer's ignition feed or the fuel supply;
  - unlocks the start for the owner: a phone over Bluetooth, with the owner's planned Android key app
    (the owner, 2026-12-03: "Phone over Bluetooth we have an app planned to be an android key");
  - locks from the home server: the lock holds the next start;
  - reports position and status to the home server for remote access and tracking.
- **What this repo holds** (ADR-0026): the decision, the start conditions and engine-running readings the
  board checks (`bus start-check`, the swap's CAN map), a simulator model of the lock and its tests.

## Consequences
- Turning the VW immobilizer off has to work on a spare before the Bronco can start: it waits on backup and
  flash access to this engine computer (ADR-0045 steps 4 to 6).
- Per the research for ADR-0045 (a forum source), an engine computer with the immobilizer off can't learn
  keys again; the backup is what returns a computer to VW behaviour.
- The lock's strength is the board's: its relays and wiring are where it can be bypassed.
- The home server's side is open (status F36). The key app is the owner's own project, outside this repo.
- ADR-0045's open immobilizer question is answered here.
