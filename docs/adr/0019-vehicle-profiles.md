# ADR-0019: Vehicle profiles: one TOML file per vehicle, every row with its source
Date: 2026-12-02   Status: Accepted (the owner, 2026-12-02: asked to build it); amended by ADR-0022; amended by ADR-0039 (`sweep`, `backup_dids` on `[[module]]`)

## Context
`write-did`, `io-control` and `routine` send an identifier the tool knows nothing about (ADR-0014,
ADR-0015): which identifier means what is per vehicle and module. What is learned at a car (module
addresses, identifiers, outputs, routines) had no place to land except prose in docs/vehicles.md.
ADR-0004 and ADR-0007 section 1 already name vehicle profiles (`data/vehicles/*.toml`), and ADR-0011 puts
the per-module security access decision in the profile. The repo is public, and its rule is that no fact
about a vehicle is invented.

## Decision
- **One file per vehicle**, `src/obd2tool/data/vehicles/<slug>.toml`, packaged with the other data. The
  file name is the profile's `slug`.
- **Tables:**

  | Table | Keys | Optional |
  |---|---|---|
  | `[vehicle]` | `slug`, `name`, `make`, `model`, `year` | `notes` |
  | `[[fact]]` | `about`, `text` (a general fact: engine, protocol, gateway) | |
  | `[[module]]` | `id` (the short name other rows use), `name`, `protocol` (`obd`, `uds`, `kwp-tp20`), and `tx` (`obd`, `uds`) or `address` (`kwp-tp20`) | `rx`, `notes` |
  | `[[identifier]]` | `module`, `did`, `name`, `meaning` | `values` |
  | `[[output]]` | `module`, `did`, `name`, `does` | `safe_state`, `duration` |
  | `[[routine]]` | `module`, `rid`, `name`, `does` | `safe_state`, `duration` |
  | `[[security_access]]` | `module`, `method` | `owner_ok = "YYYY-MM-DD"` |

  Numbers are TOML integers (`0x7E0`, `0x0600`).
- **Every table and row carries `source` and `verified`.** `source` is the car and the date, the owner and
  the date, or a citation. `verified` is true only if the fact was read from the car or confirmed by the
  owner. The loader rejects a row without either, an unknown key or table, and a row that names a module
  the profile doesn't have.
- **No VIN, ever.** The loader rejects a key named `vin` anywhere and any value holding 17 characters of
  the VIN alphabet. Plates, locations and other personal data don't go in a profile either; that part is
  on the person who reads the file before it is committed.
- **Security access:** an entry without `owner_ok` is not usable: `Profile.security()` does not return it.
  Nothing sends `27` today; this only fixes where the owner's per-module OK is recorded (ADR-0011).
- **A profile describes; it doesn't permit.** `profiles.py` is offline and never touches the adapter.
  What may be sent stays in `safety.py`. `--vehicle NAME` on `did`, `write-did`, `io-control` and `routine`
  prints what the profile says the identifier, output or routine is, with its source and whether it is
  verified, or "not in the profile (meaning unknown)". The requests sent are the same with or without it.
- **Commands, offline:** `profile list`, `profile show NAME`, `profile check [FILE...]` (exit 1 if any
  profile is not valid).
- **Starter profiles** for the five vehicles hold only what docs/vehicles.md stated on 2026-12-02, marked
  verified or not as that page does. No modules, identifiers, outputs, routines or security access: none
  has been read from a car yet.
- **Manufacturer modules (`makes/*`, ADR-0007 section 1) are not introduced yet.** A profile holds facts
  about one vehicle; nothing is shared per make until there is something verified to share.

## Consequences
- `[[fact]]` is in addition to what the owner listed: it is where docs/vehicles.md's general facts go, so
  each has its own `source` and `verified`.
- docs/vehicles.md stays the page a person reads; the profiles are what the tool reads. A fact learned at
  the car goes in both until one is generated from the other.
- The loader can check that `source` and `verified` are present, not that they are true.
- The VIN check is by shape: a 17-character part number in upper case would be refused too. Reword it.
- `--vehicle` matches a module by its request id (`--tx`). It is not checked against the connected car:
  the wrong profile name prints the wrong meaning. Binding a profile to the connected vehicle (by the VIN
  hash the approvals use, kept outside the repo) is a later decision.
- A name that is not a profile stops the command before the adapter is opened.
- `[[adaptation]]` and `[[service_reset]]` tables, and identifier decoding (scaling, bit fields), are not
  part of this; adding a table is a schema change and a new ADR. KWP2000 commands don't take `--vehicle`.
- `tests/test_profiles.py`.
