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
| Bench harness | One ECU on a bench supply, with a CAN interface | Plans for anything not R (it is real hardware) | Some modules won't fully wake without the others (unverified per module) | Not started (roadmap phase 4). First: the 2013 Jetta's TDI engine computer, for the Bronco II swap (ADR-0045) |
| Simulator | Simulated ECUs in software | None: no hardware | Only as faithful as its definitions | Partly: transcript replay |
| Ford EEC-IV self-test connector (Bronco II) | The EEC-IV engine computer's self-test codes | The owner's OK to read | Not OBD-II: a jumper from STI to signal return, a meter or lamp on STO; the tool decodes what is read, it does not connect | Decoding built 2026-12-03 (`eec4`, ADR-0041); not used on the truck yet |

## Ram security gateway in detail

The owner said (2026-12-02) the 2022 Ram 2500 has a security gateway. Everything else here is **unverified**
until checked on the truck or against a cited source, and is recorded in docs/vehicles.md when it is:

| Question | State |
|---|---|
| Which reads pass the gateway from the OBD port without unlocking | Stellantis STAR case S1708000246 Rev. B (June 2022): "view only" access passes; any message that requests an action or output is blocked, with no fault code and no sign of the block. **Reads verified on the truck 2026-12-03:** the engine (OBD-II and UDS) and seven body modules (740, 742, 744, 747, 74B, 754, 763) answered identification and trouble-code reads through the OBD port. Whether changes are dropped: not tried (a real test is a real change). Tool sellers say clearing codes, including the engine's, is blocked without an unlock ([ALLDATA](https://www.alldata.com/ca/en/diagnostics-article/fca-secure-gateway), [YOUCANIC](https://www.youcanic.com/fca-security-gateway/)) |
| Where the gateway module and its connectors are on this truck | A bypass vendor's guide: behind the instrument cluster, bottom left of the cavity (2019-2024 Ram HD); two connectors. Not a manufacturer document; unverified |
| Which bypass cable fits this truck (connector type, model year range) | Reports disagree. One 2022 Ram 2500 owner was told the 1500's 12+8 cable is not the right one for the HD trucks; another reports a 12+8 cable working but needing to be swapped in each time ([ramforum](https://www.ramforum.com/threads/security-bypass-ram-2500-5th-gen-2022.197575/)). HD-specific bypasses are sold that unplug the gateway's two connectors behind the cluster ([Infotainment.com install guide](https://desk.zoho.com/portal/infotainment/en/kb/articles/how-to-install-2018-fca-security-gateway-module-bypass-in-heavy-duty-rams)). Unverified; check the connectors on the truck against the seller's fitment before buying. The owner decided (2026-12-03) to get one |
| Whether the ELM327 (vLinker FS) works through the cable | AlfaOBD lists the vLinker FS as supported on Stellantis vehicles (middle-speed CAN on pins 3/11). The command that selects that bus is not known. Unverified; reads only first |
| Which networks the cable exposes (one CAN bus or several) | Not found. The private side is CAN C and CAN IHS (STAR case S1708000246) |
| AutoAuth for a home-built tool | About $50 a year per the tool vendors; tools are registered by serial number. Whether an individual's own tool can register: not found |
| What a blocked request looks like | No answer at all (the STAR case: no fault code, no indication). "No answer" from a change on this truck through the OBD port most likely means the gateway, not a missing module |

Rules for the bypass cable:
- Fitted with the ignition off, following the cable maker's instructions; the original gateway connection
  is restored afterward. Each connect and disconnect goes in the run log.
- It removes the gateway from the path. It does not unlock any module: modules that require security access
  still require it.
- Reads through it are R. Changes need the owner's approval as on any other method (ADR-0011).
- A first session through it is reads only (`info`, `ecus`, `dtc`), recorded and checked before anything else.
- With the gateway out of the path, anything plugged into the OBD port reaches every module. Put the
  gateway connectors back when the work is done, or keep the port in sight while the cable is fitted.
