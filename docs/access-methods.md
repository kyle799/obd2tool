# Access methods

How the tool reaches a vehicle's modules (ADR-0007). An access method decides what can be **reached**;
it never decides what may be **sent**. Every write still needs its capability's ADR and an approved plan
(docs/restricted-operations.md), on every method. Owning or connecting hardware authorizes nothing.

Facts follow the docs/vehicles.md rule: from the owner, the car or a cited source, otherwise marked
**unverified**. Updated 2026-12-02.

## Methods

| Method | Reaches | Authorization needed | Technical limits | State |
|---|---|---|---|---|
| OBD-II port, generic (ELM327) | Emissions-related ECUs over SAE J1979 | None beyond the owner's OK to read | CAN only today (status F1); ELM327 clones vary | Built; first car run from 2026-12-03 |
| OBD-II port, manufacturer diagnostics | Modules the vehicle's gateway passes through (Audi/VW gateway, others) | ADR adding addressing commands to the read lists; plans for anything not R | ELM327 header and filter commands; TP2.0 needs its own link layer | Not started (roadmap phase 3) |
| Ram security gateway: authorized unlock (AutoAuth) | Modules behind the gateway, through the OBD port, after the tool or account is authorized by the manufacturer's service | A registered account and a tool the service accepts (unverified: which tools, cost) | Needs a network connection at run time (unverified); this tool has no AutoAuth client | Not started |
| Ram security gateway: bypass cable | The vehicle networks behind the gateway, wired around it | The owner's decision to use it on the owner's vehicle (2026-12-02); plans for anything not R, as on every method | See the next section | The owner plans to buy one; nothing verified yet |
| Bench harness | One ECU on a bench supply, with a CAN interface | Plans for anything not R (it is real hardware) | Some modules won't fully wake without the others (unverified per module) | Not started (roadmap phase 4) |
| Simulator | Simulated ECUs in software | None: no hardware | Only as faithful as its definitions | Partly: transcript replay |
| Ford EEC-IV self-test connector (Bronco II) | The EEC-IV engine computer's self-test codes | The owner's OK to read | Not OBD-II; separate hardware and link | Not started |

## Ram security gateway in detail

The owner said (2026-12-02) the 2022 Ram 2500 has a security gateway. Everything else here is **unverified**
until checked on the truck or against a cited source, and is recorded in docs/vehicles.md when it is:

| Question | State |
|---|---|
| Which reads pass the gateway from the OBD port without unlocking | Stellantis STAR case S1708000246 Rev. B (June 2022): "view only" access passes; any message that requests an action or output is blocked, with no fault code and no sign of the block. Unverified on the truck; check with `baseline`, then `modules --uds11 740-76F --rx-offset=-280` |
| Where the gateway module and its connectors are on this truck | A bypass vendor's guide: behind the instrument cluster, bottom left of the cavity (2019-2024 Ram HD); two connectors. Not a manufacturer document; unverified |
| Which bypass cable fits this truck (connector type, model year range) | Forum reports only: a 12+8 two-connector cable on a 2022 Ram 2500. Unverified; from the seller's fitment data and the truck |
| Whether the ELM327 (vLinker FS) works through the cable | AlfaOBD lists the vLinker FS as supported on Stellantis vehicles (middle-speed CAN on pins 3/11). The command that selects that bus is not known. Unverified; reads only first |
| Which networks the cable exposes (one CAN bus or several) | Not found. The private side is CAN C and CAN IHS (STAR case S1708000246) |
| AutoAuth for a home-built tool | About $50 a year per the tool vendors; tools are registered by serial number. Whether an individual's own tool can register: not found |
| What a blocked request looks like | No answer at all (the STAR case: no fault code, no indication). "No answer" from a change on this truck through the OBD port most likely means the gateway, not a missing module |

Rules for the bypass cable:
- Fitted with the ignition off, following the cable maker's instructions; the original gateway connection
  is restored afterward. Each connect and disconnect goes in the run log.
- It removes the gateway from the path. It does not unlock any module: modules that require security access
  still require it, through the manufacturer's means only (X2 applies on every method).
- Reads through it are R. Anything else is a plan, approved as on any other method.
- A first session through it is reads only (`info`, `ecus`, `dtc`), recorded and checked before anything else.
