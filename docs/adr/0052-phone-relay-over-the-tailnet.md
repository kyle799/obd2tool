# ADR-0052: The phone as the adapter's Bluetooth bridge, relayed to the workstation over the tailnet
Date: 2026-12-05   Status: Accepted (the owner, 2026-12-05)

## Context
ADR-0051 leaves this as the next stage. A phone connects to an ELM327 over Bluetooth, and the tool on the
workstation scans the car through it ("hey user login with this, and it will connect you here so we can
remotely scan via your elm327 Bluetooth"). The owner, 2026-12-05: "We can use the tail net to connect until
we need to go over the Internet". They also asked for this ADR ("Yeah that's ok").

Facts this rests on:
- The workstation is on the tailnet as `battlestation` (`tag:station`). Tailscale runs in a container with
  the host's network, so a port the host opens on its tailnet address is a tailnet port (`~/tailscale`).
- The tailnet policy (`~/tailscale/policy.hujson`, `~/tailscale` ADR-0001) currently says "Nothing may
  connect TO the workstation". Its grants let only `autogroup:member` (the owner's own devices) reach dad's
  node.
- The owner's phone runs the Tailscale app.
- Android talks to Bluetooth Classic (SPP) ELM327s, and iPhones only to BLE ones.
- pyserial opens `socket://HOST:PORT` the same way as a serial port (`serial.serial_for_url`).

## Options considered
- **Where the tool runs.** On the workstation, with the phone as a byte pipe (chosen): the guards, approvals
  (including those relayed through an agent, ADR-0013), logs, profiles and local findings stay in one
  place. Running the tool on the phone is impossible: it's Python, and the data lives on the workstation.
- **Who dials whom.** The phone dials the workstation (chosen): the phone's address changes, and it may sit
  behind any network. The workstation dialling the phone would need a listener on the phone.
- **The network.** The tailnet first (chosen by the owner). Its policy decides who can connect, and
  nothing goes on the internet. Cloudflare and our own accounts come later, with their own ADR.

## Decision
1. **`obd2tool relay`** (a new module `relay.py`, a long-running container with Battle Station labels) has
   two listeners:
   - **The phone side**, on the workstation's tailnet address, TCP 8766. One phone at a time. The phone
     sends one JSON line (`{"hello": "obd2tool-phone", "adapter": "NAME"}`), then passes bytes both ways
     between this socket and the ELM327's Bluetooth link without looking at them.
   - **The tool side**, on 127.0.0.1:8767: the adapter as a raw TCP stream. Any byte from the tool goes to
     the phone, and any byte from the phone goes to the tool.
2. **The tool** opens it with `--port socket://127.0.0.1:8767`: `open_serial` uses `serial_for_url` for a URL
   and skips the baud search. No request changes; everything goes through `safety.py` as with a USB adapter.
   `make serve RELAY=1` runs the scan API on that port.
3. **The phone's screen** is the ADR-0051 scan screen against `obd2tool serve` on the workstation. `serve`
   also listens on the tailnet address (TCP 8765) and accepts the workstation's tailnet name and address as
   Host. It still runs only `serve.COMMANDS`; changes stay at a terminal or with an agent (ADR-0013).
4. **The tailnet policy** gets one grant, the owner's devices to the workstation on these two ports only,
   with a new ADR in `~/tailscale` that amends its ADR-0001:
   `{"src": ["autogroup:member"], "dst": ["tag:station"], "ip": ["tcp:8765", "tcp:8766"]}`.
   Being on the tailnet is the login for now. People the owner invites (node sharing, or accounts) come
   with their own ADR.
5. **The phone app** (`apps/obd2tool_app`) gets a bridge screen: pick the adapter, connect, show the bytes
   counted each way and the relay's state, and disconnect. Android first (Bluetooth Classic), with a
   Flutter plugin chosen at build time: its license is checked, its version pinned and it's recorded here.
   iOS (BLE) comes after.

## Consequences
- A scan from the phone runs the tool's own code on the workstation, so the guards, approvals and logs
  don't change.
- Each request crosses the phone and the tailnet: tens to hundreds of milliseconds more per request.
  - Generic OBD-II and UDS reads tolerate that.
  - VW TP2.0 keeps its channel alive from the tool and is timing-sensitive (ADR-0038), so it is unproven
    over the relay and may need longer windows (`tp20.Timing`).
  - `bus record --elm` streams and may overflow.
- If the phone drops in the middle of a request, the tool sees a timeout, as with an unplugged adapter. A
  change in progress is then reported as not confirmed (writes.py reads back).
- The workstation takes connections on two tailnet ports, from the owner's devices only, which changes
  `~/tailscale` ADR-0001's "nothing may connect to the workstation". `serve` still has no login of its own:
  any of the owner's tailnet devices can run the listed reads.
- The laptop can use the same path. With its adapter on the phone, or on the laptop through
  `--port socket://`, it needs no USB adapter of its own.
