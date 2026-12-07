# Vehicles

Only facts from the owner, from the car or from a cited source. Everything else is marked **unverified**
or **unknown**. Update this page with what `info` and `pids` show at each car (no VINs: the page is public).

The same facts, in the form the tool reads, are the vehicle profiles in `src/obd2tool/data/vehicles/*.toml`
(ADR-0019): `profile list`, `profile show NAME`, `profile check`.

**Local first, repo later (ADR-0022).** What is learned at a car (module addresses, identifiers, measuring
block field names, outputs, routines) goes first into a private file outside the repo,
`~/.local/share/obd2tool/vehicles/NAME.toml`, written by `profile add-module`, `name-field`, `name-did`, `add-service` and `add-regen`
(docs/operations.md) and laid over the profile here; every row has its `source` and `verified`.
`profile show NAME` marks each row `repo` or `local`.

Moving findings into the repo is done by hand: copy the rows from the local file into
`src/obd2tool/data/vehicles/NAME.toml`, read them (no VIN, serial numbers, plates or places), run
`profile check` and `make test`, commit, then delete those rows from the local file. Keep this page in step.

| Vehicle | Known (source) | Unverified / unknown | OBD-II with the vLinker FS |
|---|---|---|---|
| 1987 Ford Bronco II, manual | Ford EEC-IV, no OBD-II port; currently doesn't start (fuel pressure good, likely no spark) (owner). Planned: the 2013 Jetta's 2.0 TDI and its engine computer go in (owner, 2026-12-03; ADR-0045) | Engine: 2.9 L V6, fuel injected (public sources, below; not read from the truck) | No. EEC-IV has its own self-test: `eec4` (ADR-0041), below |
| 2009 Audi Q7 (4L) | Factory immobilizer (owner) | Engine and options unknown: read from the car (VIN via `info`, door label). Protocol: unverified (expected ISO 15765-4 CAN if US-market MY2008+; check with `info`). Which modules use KWP2000 over VW TP2.0 vs UDS: unknown | Generic OBD-II expected; verify on 2026-12-03 or later |
| 2011 Audi Q5 | Model (owner, 2026-12-02) | Engine, protocol per module: unverified | Generic OBD-II expected; verify |
| 2013 VW Jetta TDI: totaled, still together and mostly working (profile `vw-jetta-tdi-2013`) | Diesel; tested as a whole car first, then its engine and engine computer (spares on hand) go into the Bronco II (owner, 2026-12-03; ADR-0045) | Engine code CJAA, UDS engine computer, service part, Bosch variant: public sources, unverified (section below). Protocol: unverified | Over the bench harness's OBD socket: to be tried (docs/operations.md "Bench") |
| 2022 Ram 2500 | 6.7 L Cummins diesel; has a security gateway; the owner plans to buy a gateway bypass cable (owner, 2026-12-02) | Protocol and ECUs answering: unverified. From public sources, unverified on the truck (see the profile `ram-2500-2022` for each source): the gateway passes reads and silently blocks anything that asks a module to act; it sits behind the instrument cluster; module request ids 7E0, 742, 744, 747, 753, 761 with body modules answering on request id - 0x280; identification reads F132 and F195; oil life in the engine computer (section below) | Generic OBD-II reads expected; module reads expected to pass the gateway; clears, tests and writes need the bypass cable or an authorized unlock |

## Bus message definitions from opendbc (2026-12-03, published, all unverified on the owner's vehicles)

Imported with `bus import-dbc` (ADR-0037) into `src/obd2tool/data/bus/*-opendbc.toml`, every row
`verified = false`. opendbc commit 8bbfd0aadb05de414e01632c0378d71f822ae69f, MIT. "Lists" means what opendbc's
`opendbc/car/*/values.py` says the file is for.

| Vehicle | File | opendbc lists | Not known |
|---|---|---|---|
| 2022 Ram 2500 | `ram-2500-2022-opendbc` from `chrysler_ram_hd_generated.dbc`: 23 messages, 146 signals | "Ram 2500 2020-24", "Ram 3500 2019-22" (RAM_HD_5TH_GEN); no engine named | Whether the truck carries them, on which bus, and whether any reach the OBD-II port past the gateway |
| 2013 VW Jetta TDI | `vw-jetta-tdi-2013-opendbc` from `vw_pq.dbc`: 86 messages, 1244 signals | PQ35/PQ46/NMS; "Volkswagen Jetta 2015-18" (chassis 5K, AJ). Not 2013. Platform PQ35: Claude's assumption in the brief, unverified | Same, and whether the 2013 matches the 2015-18 cars |
| 2011 Audi Q5 | `audi-q5-2011-opendbc` from `vw_mlb.dbc`: 145 messages, 1356 signals | "Audi Q5 2013-17" (chassis 8R), "Porsche Macan 2017-24". Not 2011 | Same; chassis code (VIN positions 7-8) not read |
| 2009 Audi Q7 | none | No Q7, Touareg or PL71 file | Everything |

### The Jetta engine ECU's CAN inputs, for the Bronco II swap (2026-12-03, opendbc, all unverified)

The owner is moving the Jetta's 2.0 TDI and its engine ECU into the 1987 Bronco II (owner, 2026-12-03); most
of the Jetta's other modules will not be there. What opendbc's vw_pq.dbc says about the engine ECU (`Motor`),
as imported (ADR-0046); `make bus ARGS="deps vw-jetta-tdi-2013-opendbc --module Motor"` shows it all. vw_pq
gives no cycle times. Node names: vw_pq names the sender of 6 of its 86 messages and the receivers of 103
signals; the other 36 senders are inferred from the message names (`src/obd2tool/data/bus-senders/vw-pq.toml`),
44 messages have no sender.

| What | Per opendbc | Status |
|---|---|---|
| Sends, sender stated | Motor_2 (288, read by Gateway, ACC, GRA), Motor_3 (380, read by Gateway, Transmission, ESP), Motor_5 (480, read by Gateway, KOMBI) | Unverified |
| Sends, sender inferred from the name | Motor_1 (280), Motor_Momente (384), Motor_6 (488), Motor_Flexia (580), Motor_7 (588), Motor_NOX (704); no reader named | Unverified, inferred |
| Reads, from ABS: Bremse_1 (1A0) | BR1_ASR_Anf (traction control request), BR1_MSR_Anf (drag-torque request), BR1_ASRMo_sl (traction control torque), BR1_MSR_Mo (drag torque); two more multiplexed ones (BR1_ASRMo_fa, BR1_MSR_Mo_inv) are not imported | Unverified |
| Reads, from the transmission: Getriebe_1 (440) | GE1_Sta_Schutz (protection request), GE1_Klimakompr (A/C compressor off), GE1_EGS_Anf (gearbox request), GE1_Soll_Mo (torque request), GE1_Sta_OBD (MIL request), GE1_WaVerl_Mo (torque loss). Whether the owner's Jetta has a transmission module sending it: not known | Unverified |
| Might read: no reader named | 72 messages from other modules or from none named, among them Kombi_1-3 (cluster), Bremse_2-11 (ABS), Airbag_1-2, Lenkwinkel_* (steering angle), Gate_Komf_1-2 (gateway), GRA (cruise lever), ZAS_1 and WFS_1 (ignition switch and immobilizer, by their German names) | Unknown: opendbc does not say who reads them |

What the ECU needs to run without these (immobilizer, missing-message faults) is not in opendbc and not
known here; a bench capture of the ECU is what would show it.
## Bronco II EEC-IV self-test (2026-12-03, public sources, all unverified on the truck)
In `src/obd2tool/data/ford_eec4_codes.toml` with every source (ADR-0041); `eec4 howto`, `eec4 codes`.
| Fact | Source | State |
| Engine: 2.9 L Cologne V6, fuel injected, the Bronco II's engine from 1986 (replaced the carbureted 2.8 L); a 2.3 L turbodiesel was also offered 1986-1987. The owner's truck has EEC-IV, so the petrol V6 | Wikipedia "Ford Bronco II"; workshop-manuals.com files the 1987 manual under V6-177 2.9L | Unverified: check the emissions label or the VIN's engine code at the truck |
| Two-digit codes (not three) | Ford's 1987 light truck Quick Test charts, 2.9L EFI column; the Ranger Station | Unverified |
| Which codes the 2.9L sends in KOEO, KOER and memory | Ford's Quick Test charts (2.9L EFI column) | Unverified |
| Code meanings | The Ranger Station EEC-IV manual and troublecodes.net's EEC-IV list; 16 and 67 differ between them | Unverified |
| Pass 11; one separator pulse between KOEO and memory codes, about 6 s each side | The Ranger Station; troublecodes.net | Unverified |
| Self-test connector on the passenger side of the engine compartment: six-cavity, SIG RTN top row, STO bottom row; STI a separate pigtail. Jumper STI to SIG RTN; meter or lamp from battery positive to STO | The Ranger Station (one source group) | Unverified |
| KOER engine identification: 3 pulses for a six-cylinder | The Ranger Station manual only | Unverified |
| Digit gap: 2 s (troublecodes.net) or 1 s (the Ranger Station); code gap not given as a number by an independent source | Both | Unverified: time it on the truck |
| 86 and 89 are automatic transmission (A4LD) codes; this truck is a manual | The code lists; the owner | Manual: owner (verified) |

## Ram 2500 modules, identification and oil life (2026-12-03, public sources, all unverified on the truck)

In the profile `ram-2500-2022`, each row with its source and rating. Ratings: high (open source, listed
for this model range), medium (the manufacturer or the same source on another model), low (forum).

| Fact | Source | Rating |
|---|---|---|
| Modules (request/answer): engine 7E0/7E8, cluster 742/4C2, airbag 744/4C4, ABS 747/4C7, forward radar 753/4D3, steering 761/4E1. Answer ids of the body modules = request id - 0x280. Same addresses as the rows already in the profile; the engine row gained its answer id 7E8; no conflict | opendbc (MIT) `opendbc/car/chrysler/fingerprints.py`, `RAM_HD_5TH_GEN` (Ram 2500 2020-24, 3500 2019-22); `values.py` `CHRYSLER_RX_OFFSET = -0x280` | High |
| Transmission 7E1/7E9 | opendbc, on other FCA vehicles only | Medium |
| Identification reads: F132 (FCA part number) on those modules; F195 (supplier software number) on the engine and transmission | opendbc `values.py` | High (transmission: medium, its address) |
| Oil life is kept in the engine computer (ECM) on Cummins trucks: "Using Wi-Tech, perform the 'Oil Life Restore' procedure located in the ECM 'Misc Functions'". No identifier or bytes known | Stellantis TSB 18-019-20, 2019 Ram 4500/5500 with the Cummins, static.nhtsa.gov/odi/tsbs/2020/MC-10175533-9999.pdf | Medium (manufacturer, another model) |
| PID 8B carries the regeneration status and the average distance between regenerations; ScanGauge strings `TXD 07E0018B` on a 2019 2500. The regeneration row already reads 8B, and `data/sae_j1979_service01.toml` decodes those fields | hdrams.com/forum/goto/post?id=315450 | Low (forum); the PID is SAE J1979 |
| Enhanced (mode 22) identifiers on 7E0 answer only after a diagnostic session is started: sweep with `--extended` | mopar1973man.com/forums/topic/14597-enhanced-pids-for-mode-22-research (4th gen) | Low (forum, older generation) |

## Ram 2500 factory remote start (2026-12-03, public sources, all unverified on the truck)

The truck has no factory remote start (the owner). Owners of 2019-2024 Ram HD trucks report it is in the truck
and only switched off. Rows in the Ram profile, facts "remote start: ...".

| Fact | Source | Rating |
|---|---|---|
| Enabled with JScan or AlfaOBD through a gateway bypass: body computer "VehConfig 1 - Remote Start Present = Yes"; horn chirp in "Cust.Set.Menu 1"; no other module changed; identifier and bit not published | hdrams.com thread "Remote start added to 2020 Tradesman (SOLVED)" | Forum, medium |
| "Beeps once, doesn't start": restore and align the BCM proxi configuration, bus sleep; owners: drive over 30 mph once | Stellantis case S2208000122; hdrams.com | Manufacturer; forum |
| Needs a fob with the remote start button programmed to the RF hub (JScan or a dealer) | hdrams.com | Forum |
| Needs the hood closed; some base trucks lack the hood switch wire (BCM C1 pin 11) | 2022 DJD2 owner's manual; hdrams.com | Manufacturer; forum |
| Diesel: waits for the Wait To Start light; not with Water In Fuel on | 2022 DJD2 owner's manual | Manufacturer |
| The Uconnect app's remote start needs the factory option; may not appear after enabling | 2022 owner's manual; ramforum.com | Manufacturer; forum |

## DPF regeneration (2026-12-03, public sources, all unverified on the owner's vehicles)

In the profiles as `[[regen]]` rows (ADR-0036); `regen --vehicle NAME` shows them with the readings.

| Vehicle | Fact | Source (rating) |
|---|---|---|
| 2022 Ram 2500 | Parked regeneration request: not known. The dealer tool runs a "forced stationary desoot"; if P1451 sets during it, the engine leaves regeneration | Stellantis TSB, static.nhtsa.gov/odi/tsbs/2025/MC-11025642-0001.pdf (manufacturer) |
| 2022 Ram 2500 | Owners report doing it on a 2022 6.7 with AlfaOBD: Active Diagnostics, "Particulate filter regeneration", through a gateway bypass cable; about 20-25 minutes; the idle rises (reports of the rpm disagree) | ramforum.com/threads/successfully-did-a-dpf-regen-on-2022-with-6-7-diesel-wahoo.213559/ (forum) |
| 2022 Ram 2500 | Readings: standard PIDs 8B (aftertreatment status, with the regeneration status), 7C (DPF temperatures), 78 (exhaust gas temperatures bank 1), 7A/7B (DPF pressures). 8B was seen answering on a 2019 truck | SAE J1979 PIDs (already in `data/sae_j1979_service01.toml`); hdrams.com/forum/goto/post?id=315450 (forum) |
| 2022 Ram 2500 | Preconditions: coolant over 60 °C (140 °F), 0 mph, accelerator 0 %, PTO and idle-up off, idling at least 2 minutes. Published for 2010-2012 6.7 trucks | static.nhtsa.gov/odi/tsbs/2015/MC-10217426-9999.pdf (manufacturer) |
| 2022 Ram 2500 | Regeneration while driving on a pickup: none found. A cluster-menu manual regeneration exists on the 2019 3500 and the 4500/5500 chassis cab | static.nhtsa.gov/odi/tsbs/2020/MC-10175533-9999.pdf (manufacturer) |
| 2013 VW Jetta TDI | Engine module at address 01 (TP2.0); KWP2000 or UDS: unconfirmed. Engine code unconfirmed | Ross-Tech wiki (tool vendor) |
| 2013 VW Jetta TDI | "Regeneration while Standing": engine idling, coolant above 70 °C, fuel at least 1/4, Park/Neutral, parking brake on, electrical loads on, hood closed; only at 30-40 g soot; up to 30 minutes. KWP-type ECU: 01 Engine, Security Access 16 with the code shown, Basic Settings 04, "Regeneration while Standing". UDS-type: Basic Settings 04, "Service regeneration of particle filter". Request bytes: not known | wiki.ross-tech.com/index.php/Diesel_Particle_Filter_Emergency_Regeneration (tool vendor) |
| 2013 VW Jetta TDI | "Regeneration while Driving": Security Access 16 with the driving-regeneration code, Adaptation 10, channel "Regeneration while Driving", save 1; then drive above 60 km/h at 2000-2500 rpm in 4th or 5th gear for about 10-15 minutes; above 40 g soot this is the only option. Request bytes: not known | Same page (tool vendor) |
| 2013 VW Jetta TDI | Measuring block 099: field 2 exhaust temperature before the turbo, 3 before the DPF, 4 after the DPF. Block 108: fields 2 and 3 soot mass calculated and measured (block 241 if 108 is empty) | Ross-Tech wiki (tool vendor); vag-coding.net/tutorials-information/vcds-fap-regeneration/ (third party) |

## Brake procedures (2026-12-03, public sources, all unverified on the owner's vehicles)

In the profiles as `[[procedure]]` rows and facts (ADR-0040); `procedure --vehicle NAME` shows them. No
source gives the request bytes for any of them.

| Vehicle | Fact | Source (rating) |
|---|---|---|
| 2009 Audi Q7 (4L) | Foot-operated (pedal) parking brake, not electro-mechanical: no parking brake module (53), no electronic step for a rear pad change | Audi Q7 2007 repair manual index: "Free Play Of Foot Operated Parking Brake, Checking", "Pedal Parking Brake" (manufacturer, manualslib.com/manual/3050838); wiki.ross-tech.com Audi Q7 (4L) module list, no 53 (tool vendor); parts listings for the 4L pedal 7L0721797 (third party) |
| 2009 Audi Q7 (4L) | ABS bleed with a scan tool: no 4L source found. Brake Electronics (03) basic settings are for sensors: G85 group 060, G200 063, G201 066, G251 069, after Security Access 16 with 40168 | wiki.ross-tech.com/wiki/index.php/Audi_Q7_(4L)_Brake_Electronics (tool vendor); audizine.com threads 713912, 775745 give ABS bleed groups 001 or 002 for other Audis and disagree (forum) |
| 2011 Audi Q5 (8R) | Electro-mechanical parking brake, module at address 53 (Parking Brake), KWP2000 | wiki.ross-tech.com/wiki/index.php/Working_on_the_Electro-Mechanical_Parking_Brake_(EPB) lists the Q5 (8R) (tool vendor); carport-obd.com/en/wiki/kwp2000-epb-service lists the Q5 8R, "addressed via the KWP2000 protocol" (tool vendor) |
| 2011 Audi Q5 (8R) | Pad change: 53, Basic Settings 04, group 007 opens the rear calipers; after the pads (both sides) group 006 closes them; group 010 is a function test (open and close 3 times). Wait 30 s after the calipers stop moving. Preconditions: P, parking brake released (cycle ON then OFF; Basic Settings are refused with it on), ignition on and engine off, battery charger (at least 12.0 V), codes checked first; not while the brakes are apart | vag-coding.net/audi/q5-8r/q5-8r-deactivate-activate-electric-handbrake-for-rear-brake-pad-change (third party); wiki.ross-tech.com Audi_Q5_(8R)_Parking_Brake shows the Audi A5 (8T) page (tool vendor); Ross-Tech's EPB page (30 s, OFF); CarPort's wiki (12.0 V, 007/006/010) |
| 2011 Audi Q5 (8R) | OBDeleven staff give channels 7 (open) and 6 (close) for a Passat B6; a user there reported the channels differed on a 2014 Q5 TDI | forum.obdeleven.com/thread/233 (tool vendor staff post; user report: forum) |
| 2022 Ram 2500 | ABS bleed: base brake bleed, the scan tool's ABS bleed (ECU VIEW, ABS MISCELLANEOUS FUNCTIONS; the tool cycles the hydraulic control unit's pump and valves, someone works the pedal), base bleed again. The HCU can't be bled without a scan tool; wiTECH and AlfaOBD do it | ramforum.com threads 222539 and 217992 (forum; read from search result summaries, the site refused the page fetch) |
| 2022 Ram 2500 | A dealer, after replacing an HCU and ABS module: "performed base bleed, ABS bleed and base bleed once again. Performed ABS initialization" (on a 2018 Ram 3500) | static.nhtsa.gov/odi/inv/2022/INRD-PE22012-10693P1.pdf (manufacturer case record in an NHTSA file) |
| 2022 Ram 2500 | "ABS Initialization Routine" under the ABS tab in "Miscellaneous Functions" of wiTECH: initializes the module and clears offsets; above 10 °C, level ground, wheels straight; without it the ABS lamp flashes. Published for 2019-2022 Ram 3500 and 4500/5500 with ESC, not the 2500 | Stellantis TSB 08-222-24, static.nhtsa.gov/odi/tsbs/2024/MC-11008917-0001.pdf (manufacturer) |
| 2022 Ram 2500 | The ABS module's request id 747 is from opendbc (already in the profile); the gateway drops non-read requests at the OBD port | Profile `ram-2500-2022` (open source; manufacturer, see docs/access-methods.md) |

## 2013 Jetta 2.0 TDI on the bench, for the Bronco II (2026-12-03, ADR-0045)

The owner, 2026-12-03: the Jetta is totaled but still together and mostly working; it is tested as a whole
car first, then its engine and engine computer go into the 1987 Bronco II. The owner has spare engine computers. Public sources, all unverified on the
bench engine; in the profile `vw-jetta-tdi-2013`.

| Fact | Source | State |
|---|---|---|
| Engine code CJAA for 2010-2014 Golf and Jetta 2.0 TDI | VW bulletin hosted by NHTSA, static.nhtsa.gov/odi/tsbs/2012/MC-10157648-9999.pdf (manufacturer) | Unverified: engine label, ECU identification |
| These engines have "UDS protocol" engine computers (ECMs). The profile's module row says KWP2000 over TP2.0 (Ross-Tech wiki); which one: the bench read | Same bulletin (manufacturer) | Unverified |
| Service part 03L997030M; supersedes 03L906019EG, 03L906019HD, 03L906019HH, 03L906019KC | parts.vw.com, 2013 Jetta 2.0 TDI, Engine Control Module (manufacturer) | Unverified against the bench ECU's label |
| Bosch variant: sellers tie 03L906019EH and 03L906019CL to EDC17CP14 | Forum and reseller listings | Unverified, low |
| Bosch lists EDC17C46, 0 281 017 285, as 03L906018GH for the Jetta 2.0 TDI 10/2010-07/2014 | bosch-repair-service.com/en/engine-control-unit/bosch/edc17c46-0281017285001/ (tool vendor) | Unverified |
| Engine computer connector pinout | Not found public; the owner's wiring diagram | Open |

Bench ECU labels (Bosch number, VW part number, hardware and software numbers), one row per ECU, once read:

| ECU | Bosch number | VW part number | Hardware | Software | Read |
|---|---|---|---|---|---|
| | | | | | (none yet) |

## 2009 Q7 engine and transmission computers (2026-12-04, public sources, all unverified on the car)

Read from the car (readings log): six cylinders, spark ignition; OBD at 7E8 and 7E9; no TP2.0 answer at
01 or 02, which were the first two setups of every scan (03 answered at once).

| Fact | Source | Rating |
|---|---|---|
| The only six-cylinder petrol in the US 2009 Q7 is the 3.6 FSI VR6, engine code BHK | seriouswheels.com/2009-audi-q7.htm (quotes the Audi release), kbb.com 2009 Q7 specs; australiancar.reviews/?p=53050 | Secondary, medium |
| Engine computer Bosch MED9.1, part family 03H906032 (CA = 0261S02529, Q7 3.6 FSI 4LB 03/2007-05/2010; BG = 0261S02437; CL = 0261S02528) | bosch-repair-service.com MED9.1 pages | Manufacturer repair service, medium |
| Owners' VCDS scans of US Q7 3.6: "Address 01: Engine (BHK)", software 03H 906 032 CA / BG / L, hardware 03H 906 032 G | audiworld.com threads 2917241 and 2770801; forums.ross-tech.com thread 13515 | Forum (tool output), medium |
| MED9.1 is a Freescale MPC562/MPC564 (PowerPC); tool vendors list OBD read and write and a plug-side bench mode; some variants only a partial ("virtual") OBD read | autotuner.com MED9.1x page and blog | Tool vendor, medium |
| Ross-Tech lists 01 Engine and 02 Auto Trans on the Q7 (4L) as CAN (in VCDS terms KWP2000 over TP2.0 for this era: inference) | ross-tech.com/vag-com/cars/applications/q5q7.html | Tool vendor, medium |
| Transmission: ZF 6HP19 (code 0AT) with the 3.6 FSI; scans show software 4L0 910 156 A/B/C, hardware 0AT 927 156 | sites.google.com/view/pumapowertuning/automatic; the scans above | Forum and wiki, low |
| Open source: dspl1236/VAGFlasher (MIT) lists MED9.1 over TP2.0, read-only and provisional, never tested on an engine computer; bri3d/VW_Flash (BSD-2) does not cover MED9; no open MED9.1 3.6 definitions found | github.com | Open source, low |

## 2019 Volvo XC90 T5 (2026-12-04, public sources, all unverified on the car)

The owner's: a T5, with a check engine light, rough idle or misfire, power loss and hard starts
(2026-12-04). The XC90 from 2016 on is Volvo's SPA platform.

The owner's own measurement, before this tool (reported 2026-12-04): **0 compression on cylinder 4**; it
"misses really bad". Earlier issues were fixed by the owner. The next visit starts fresh: whether it runs,
then the readings.

| Fact | Source | Rating |
|---|---|---|
| US 2019 engines: T5 (2.0 turbo, 250 hp), T6 (turbo and supercharger, 316 hp), T8 plug-in hybrid; all 8-speed automatic | kbb.com 2019 XC90 specs; carvana.com | Retailer, medium |
| Generic OBD-II on CAN pins 6/14 at 500 kbit/s, 11-bit ids: 7DF and 7E0, answers 7E8; captured from 2016 and 2017 XC90s with ELM327-class adapters | github.com/OBDb/Volvo-XC90 (test cases, command_support.yaml) | Open source, medium |
| Volvo module reads on 29-bit ids, tester 0x0E80: request `1C000000 \| 0E80 << 13 \| module`, answer `1C000000 \| module << 13 \| 0E80`; set with `ATCP1D` and a 3-byte `ATSH` (ADR-0050) | OBDb Volvo-XC90 (every row fits); meatpiHQ/wican-fw Volvo XC60 profile; python-doipclient issue 2 (tester 0E80 on SPA over DoIP) | Open source, medium |
| Engine (ECM) 0x1630 (1DD01630 / 1EC60E80), also 7E0/7E8; transmission 0x1632 (answer 1EC64E80), also 7E1; 0x1631 probably the brakes (wheel speeds); 0x1801 the cluster; 0x1A01 the central module (CEM); 0x1A11 climate | OBDb Volvo-XC90; martti/polestar-diag (CEM 0x1A01 on the Polestar 2, another platform) | Open source, medium; module names partly inference |
| Volvo's own diagnostics (VIDA) on SPA run over Ethernet on pins 3/11/12/13 (DoIP) with the VOE adapter; service functions need it | Volvo bulletins SMB 00-337 (2017) and TJ 34165 (2018) on static.nhtsa.gov; volvotechinfo.com/vida | Manufacturer |
| No security gateway on the OBD port found for 2019; one forum post says a firewall came in 2022 | forum.d5t5.com post 948; diag.net | Forum, low |

## Readings log

| Date | Vehicle | Protocol (`info`) | ECUs answering | Notes |
|---|---|---|---|---|
| 2026-12-04 | 2022 Ram 2500 (plain OBD port, through the gateway, no bypass) | 6: ISO 15765-4 CAN 11-bit 500k; 12.4 V key on | `7E0/7E8`; with `--rx-offset=-280`: `740`, `742`, `744`, `747`, `74B`, `754`, `763`, `777`; and `620/504` | Part numbers (`F132`): 740 68535936AB, 742 68525487AB, 744 68428503AA, 747 68530686AC, 754 68413389AC, 763 68519117AA, 777 68213171AE, 620 68526535AC; 74B refuses service 22 (serviceNotSupported). `620/504` (the Jeep JL's body computer address) answered 56 identifiers in the default session, all reads, none refused: `0100-014F` (48) and `0200-0207` (8) between `0000` and `0FFF`, plus `F18C` and `F190`. Hood open and closed: those identifiers unchanged. `bus record --elm` for 10 s, engine running: 0 frames (the port passes no bus traffic) |
| 2026-12-07 | 2022 Ram 2500 (bypass cable, parked, idling) | 6 | `620/504` | **Horn output verified:** `io-control --tx 620 --rx 504 D0AD 01 --seconds 1` (10 03, then `2F D0 AD 03 01`, then `2F D0 AD 00`): both accepted, the horn sounded (the owner). **Bus visible through the bypass:** 366 frames from about 70 ids in 3 s of silent listening. **Cruise buttons, message `23A`** (opendbc `CRUISE_BUTTONS`), 3 bytes: byte 1 the buttons, the high nibble of byte 2 a counter (0-F), byte 3 a checksum; idle `00 x0 cs`. Pressed by the owner while setting high idle parked: cruise on/off `40` (bit 6), set − `08` (bit 3; opendbc gives bit 3 both ACC_Decel and ACC_Resume), + `04` (bit 2, pressed 18 times to raise the idle), cancel `01` (bit 0). Resume not pressed |
| 2026-12-07 | 2022 Ram 2500 (2-pin CAN bypass cable behind the headlight switch) | 6: ISO 15765-4 CAN 11-bit 500k; 11.4 V key on | `7E0/7E8`, `620/504`, `741/753`, `752/753`; with `--rx-offset=-280`: `740`, `742`, `744`, `747`, `74B`, `754`, `763`, `777` | The cable's CAN-H and CAN-L were swapped as delivered: with it the vLinker got no answer and the cluster lit up with warnings; with the wires swapped back everything answered. `741/753` and `752/753` are new (not seen through the gateway); 752, 74B and 777 refuse `19` (serviceNotSupported). Codes, all MIL off: 7E0 U0102 and U0212 confirmed, history P026B P0506 P1451 P202E P203F P207F P242F P2463 P2509; 620 B178E-15 B1609-15 confirmed, B2303-13; 740 C1503-31, B22A9; 742 U0002 U0403 confirmed; 747 U0002 confirmed and 85 history codes (all four wheel speed sensors and lost-communication codes together); 763 U0002 confirmed, B1504-2A. The U0002 and lost-communication codes most likely date from the swapped cable. Generic OBD: no codes, 8 of 8 monitors complete |
| 2026-12-04 | 2009 Audi Q7 | 6: ISO 15765-4 CAN 11-bit 500k; 14.4 V idling | `7E8`, `7E9` | Six cylinders (misfire monitors A2-A7). P0420 and P0430 stored and pending on 7E8, MIL on, 7 of 7 monitors complete. Service 06: catalyst bank 1 2991 and bank 2 2001 against a minimum of 4096 (FAIL); O2 sensors, heaters, misfire, EVAP pass. Freeze frame by P0430: 67 km/h, 1562 rpm, 62.4 % load, 88 °C, LTFT +6.2 % / +4.7 %. Supports PIDs 21, 30, 31, not 4D/4E. Codes cleared by the owner the same day (`clear-codes --idle`) |
| 2026-12-04 | 2009 Audi Q7 (second visit) | 6: ISO 15765-4 CAN 11-bit 500k; 14.5 V idling, 12.1 V key on | `7E8`, `7E9` (broadcast only) | Service 09: 7E8 "ECM-EngineControl", calibration `03H906032DAQ3234`, CVN `1AD98919`; 7E9 "TCM-TransmisCtrl", calibration `4L0910156E  0020`, CVN `F4B183FA`. The engine and transmission answer only OBD broadcasts (7DF): nothing to a physical `01 00`, UDS or KWP2000 at 7E0 (listening on 7XX), and no TP2.0 setup answer at 01 or 02 on any 2XX id with 40-250 ms windows, engine running or off; 03 answered every time. `probe --tx 7E0 --tp20 01`: none |
