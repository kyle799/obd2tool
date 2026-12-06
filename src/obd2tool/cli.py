"""obd2tool command line. Commands read, except those in WRITE_COMMANDS, which need the owner's approval
of their capability for the session (ADR-0011)."""

import argparse
import dataclasses
import json
import os
import sys
import time

from obd2tool import __version__, approvals, discovery, kwp, obd, plan, profiles, safety, snapshots, uds, writes
from obd2tool import backup, eec4, flash, fw, monitors, procedure, regen, sweep, visit
from obd2tool import blocks, buscli, cgen, provenance, sim, telemetry, tp20
from obd2tool.canbus import SimBus, SocketCanBus
from obd2tool.canlink import CanLink
from obd2tool.elm327 import Elm327Link
from obd2tool.errors import LinkError, Obd2ToolError, WriteBlocked
from obd2tool.link import Target
from obd2tool.kwpisotp import KwpIsoTp
from obd2tool.tp20 import Tp20, UdsOverTp20
from obd2tool.logfile import JsonlLog, data_dir, set_practice
from obd2tool.pids import Catalog, load_catalog
from obd2tool.transport.fake import FakeElm327
from obd2tool.transport.recorder import RecordingTransport
from obd2tool.transport.serial_port import list_ports, open_serial

# SAE J1979 service 09 info types, for the `pids` listing.
SERVICE09_NAMES = {0x02: "vin", 0x04: "calibration_id", 0x06: "calibration_verification_numbers",
                   0x08: "in_use_performance_tracking", 0x0A: "ecu_name"}

DEFAULT_LIVE = ["engine_rpm", "vehicle_speed", "coolant_temp", "engine_load", "module_voltage"]
# `--pids diesel`: the diesel and aftertreatment PIDs of the data file (ADR-0023), those the car supports.
DIESEL_PIDS = (0x5C, 0x5E, 0x61, 0x62, 0x63, 0x69, 0x6B, 0x6D, 0x70, 0x71, 0x73, 0x74, 0x75, 0x76, 0x77, 0x78,
               0x79, 0x7A, 0x7B, 0x7C, 0x83, 0x85, 0x88, 0x8B, 0x9B, 0xA1, 0xA4)


def ecu_name(can_id: int) -> str:
    return f"{can_id:03X}" if can_id <= 0x7FF else f"{can_id:08X}"


class Session:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.recorder = None
        self.catalog = load_catalog()
        self.saved: list = []   # snapshot files written during this run
        if args.can:            # the raw CAN link (ADR-0028); `--sim --can sim` is the practice car on a bus
            if args.sim:
                car = sim.practice_car()
                bus = SimBus(car.uds, car)
            else:
                bus = SocketCanBus(args.can)
            self.link = CanLink(bus, bits29=args.can_29bit)
            return
        if args.sim:
            transport = sim.practice_car()
        elif args.replay:
            transport = FakeElm327.from_file(args.replay)
        else:
            port = args.port or os.environ.get("OBD2TOOL_PORT") or next(iter(list_ports()), None)
            if not port:
                raise Obd2ToolError("No adapter found in /dev/serial/by-id/. Plug it in or pass --port.")
            transport = open_serial(port, args.baud)
        self.recorder = RecordingTransport(transport) if args.record else None
        self.link = Elm327Link(self.recorder or transport)

    def close(self) -> None:
        report = getattr(self.link, "tp20_report", None)
        tp20_report = report.to_dict() if report is not None and report.any() else None
        if tp20_report:      # ADR-0038: what the TP2.0 channels needed, for the next visit
            print("TP2.0 retries and recoveries this run:", file=sys.stderr)
            for line in report.summary():
                print(line, file=sys.stderr)
            log = JsonlLog(data_dir() / "logs" / f"{time.strftime('%Y-%m-%dT%H%M%S')}-tp20.jsonl")
            try:
                for event in tp20_report["events"]:
                    log.write({"tp20": event})
                log.write({"tp20_summary": tp20_report["modules"]})
            finally:
                log.close()
            print(f"TP2.0 log: {log.path}", file=sys.stderr)
        if self.recorder:
            self.recorder.save(self.args.record, f"obd2tool {self.args.command}",
                               {"tp20": tp20_report} if tp20_report else None)
            print(f"Recorded (VIN redacted) to {self.args.record}", file=sys.stderr)
        self.link.close()


def cmd_info(s: Session) -> None:
    for k, v in s.link.describe().items():
        print(f"{k:10} {v}")
    vins = obd.read_vin(s.link)
    for ecu, vin in sorted(vins.items()):
        print(f"{'VIN':10} {vin}  (ECU {ecu_name(ecu)})")
    if not vins:
        print(f"{'VIN':10} (no answer to 09 02)")


def cmd_pids(s: Session) -> None:
    for service, label in ((0x01, "current data (01)"), (0x09, "vehicle information (09)")):
        result = obd.supported(s.link, service)
        print(f"Supported {label}:")
        if not result:
            print("  (no answer)")
        for ecu, pids in sorted(result.items()):
            print(f"  ECU {ecu_name(ecu)}:")
            for pid in sorted(p for p in pids if not obd.is_bitmap_pid(p)):
                if service == 0x01:
                    name = ", ".join(d.name for d in s.catalog.by_pid.get(pid, [])) or "-"
                else:
                    name = SERVICE09_NAMES.get(pid, "-")
                print(f"    {pid:02X}  {name}")


def selected_pids(s: Session) -> list:
    if s.args.pids:
        keys = [k.strip() for k in s.args.pids.split(",") if k.strip()]
        try:
            picked = [d for k in keys if k != "diesel" for d in s.catalog.select(k)]
        except KeyError as e:
            raise Obd2ToolError(str(e.args[0])) from None
        if "diesel" in keys:
            available = set().union(*obd.supported(s.link, 0x01).values() or [set()])
            preset = [d for pid in DIESEL_PIDS if pid in available for d in s.catalog.by_pid[pid]]
            if not preset and not picked:
                raise Obd2ToolError("None of the diesel PIDs is supported by this car (see `pids`).")
            picked += [d for d in preset if d not in picked]
        return picked
    available = set().union(*obd.supported(s.link, 0x01).values() or [set()])
    chosen = [s.catalog.by_name[n] for n in DEFAULT_LIVE if s.catalog.by_name[n].pid in available]
    if not chosen:
        raise Obd2ToolError("None of the default PIDs is supported; pick some with --pids (see `pids`).")
    return chosen


def poll(s: Session, defs: list) -> list[tuple[int, obd.Reading]]:
    out = []
    for pid in dict.fromkeys(d.pid for d in defs):
        for ecu, readings in sorted(obd.read_pid(s.link, s.catalog, pid).items()):
            out += [(ecu, r) for r in readings if r.definition in defs]
    return out


def cmd_live(s: Session) -> None:
    defs = selected_pids(s)
    tty = sys.stdout.isatty()
    n = 0
    while s.args.count == 0 or n < s.args.count:
        rows = poll(s, defs)
        if tty:
            print("\033[H\033[J", end="")
        print(time.strftime("%H:%M:%S"), "(Ctrl-C to stop)" if tty else "")
        for ecu, r in rows:
            print(f"  {ecu_name(ecu)}  {r.definition.name:24} {r.text()}")
        n += 1
        if s.args.count == 0 or n < s.args.count:
            time.sleep(s.args.interval)


def print_readiness(status: dict[int, obd.Readiness]) -> None:
    """Per ECU: each monitor it supports, complete or not (PID 01, ADR-0017)."""
    print("Readiness (monitors since codes were cleared):")
    if not status:
        print("  (no answer)")
    for ecu, st in sorted(status.items()):
        if st.monitors is None:
            print(f"  ECU {ecu_name(ecu)}: (short answer)")
        elif not st.monitors:
            print(f"  ECU {ecu_name(ecu)}: no monitors supported")
        else:
            done = sum(1 for _, _, complete in st.monitors if complete)
            print(f"  ECU {ecu_name(ecu)}: {st.ignition} ignition, {done} of {len(st.monitors)} complete")
            for _, description, complete in st.monitors:
                print(f"    {description:28} {'complete' if complete else 'not complete'}")


def print_since_clear(counters: dict[int, dict[str, str]]) -> None:
    print("Since codes were last cleared:")
    if not counters:
        print("  (no answer)")
    for ecu, values in counters.items():
        print(f"  ECU {ecu_name(ecu)}: " + ", ".join(f"{k} {v}" for k, v in values.items()))


def cmd_dtc(s: Session) -> None:
    status = obd.readiness(s.link, s.catalog)
    for ecu, st in sorted(status.items()):
        print(f"ECU {ecu_name(ecu)}: MIL {'ON' if st.mil_on else 'off'}, {st.dtc_count} stored code(s) reported")
    for service, label in ((0x03, "Stored"), (0x07, "Pending"), (0x0A, "Permanent")):
        result = obd.read_dtcs(s.link, service)
        print(f"{label}:")
        if not result:
            print("  (no answer)")
        for ecu, codes in sorted(result.items()):
            print(f"  ECU {ecu_name(ecu)}: {', '.join(codes) if codes else 'none'}")
    print_since_clear(obd.since_clear(s.link, s.catalog))
    print("Freeze frame 0:")
    frames = obd.freeze_frame(s.link, s.catalog)
    if not frames:
        print("  (none)")
    for ecu, (trigger, readings) in sorted(frames.items()):
        print(f"  ECU {ecu_name(ecu)}: stored by {trigger or 'no code'}")
        for r in readings:
            print(f"    {r.definition.name:24} {r.text()}")
    print_readiness(status)


def _log_truck(s: Session, defs: list) -> None:
    """`log --format truck`: the raw answers as `O` lines of the truck_computer log (ADR-0027)."""
    path = data_dir() / "logs" / f"{time.strftime('%Y-%m-%dT%H%M%S')}-obd.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    print(f"Logging {', '.join(d.name for d in defs)} to {path} (Ctrl-C to stop)", file=sys.stderr)
    start, n = time.monotonic(), 0
    with path.open("a", encoding="utf-8") as f:
        f.write(f"# obd2tool log version={__version__} format=truck\n")
        while s.args.count == 0 or n < s.args.count:
            for pid in dict.fromkeys(d.pid for d in defs):
                for ecu, readings in sorted(obd.read_pid(s.link, s.catalog, pid).items()):
                    line = telemetry.ObdLine(int(time.time()), int((time.monotonic() - start) * 1000), ecu, pid,
                                             readings[0].raw)
                    f.write(line.text() + "\n")
            f.flush()
            n += 1
            if s.args.count == 0 or n < s.args.count:
                time.sleep(s.args.interval)


def cmd_gen_c(args: argparse.Namespace) -> int:
    text = cgen.generate()
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"Wrote {args.out} (data sha256 {cgen.data_digest()[:12]})", file=sys.stderr)
    else:
        sys.stdout.write(text)
    return 0


def cmd_telemetry(args: argparse.Namespace) -> int:
    catalog = load_catalog()
    try:
        with open(args.file, encoding="utf-8") as f:
            for line, name, value, unit in telemetry.decode_file(f, catalog):
                when = "" if line.unix is None else time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(line.unix))
                print(f"{when:20} {line.uptime_ms:>10}  {ecu_name(line.ecu)}  {name:28} "
                      f"{catalog.by_name[name].format(value)}")
    except (OSError, ValueError) as e:
        print(f"obd2tool: {e}", file=sys.stderr)
        return 2
    return 0


def cmd_log(s: Session) -> None:
    defs = selected_pids(s)
    if s.args.format == "truck":
        return _log_truck(s, defs)
    log = JsonlLog()
    print(f"Logging {', '.join(d.name for d in defs)} to {log.path} (Ctrl-C to stop)", file=sys.stderr)
    log.write({"event": "start", "protocol": s.link.describe()["protocol"], "pids": [d.name for d in defs]})
    n = 0
    try:
        while s.args.count == 0 or n < s.args.count:
            for ecu, r in poll(s, defs):
                log.write({"ecu": ecu_name(ecu), "pid": f"{r.definition.pid:02X}", "name": r.definition.name,
                           "raw": r.raw.hex(), "value": r.value, "unit": r.definition.unit})
            n += 1
            if s.args.count == 0 or n < s.args.count:
                time.sleep(s.args.interval)
    finally:
        log.write({"event": "stop", "polls": n})
        log.close()


def cmd_ecus(s: Session) -> None:
    ecus = obd.identify_ecus(s.link)
    if not ecus:
        print("No ECU answered services 01 or 09.")
    odd_vin = obd.vin_disagreements(ecus)
    for e in ecus.values():
        services = ", ".join(x for x, on in (("01", e.service01), ("09", e.service09 is not None)) if on)
        print(f"ECU {ecu_name(e.can_id)}: {e.name or '(no name, 09 0A)'}  [services {services}]")
        cals = e.calibration_ids or []
        cvns = e.cvns or []
        for i in range(max(len(cals), len(cvns))):
            cal = cals[i] if i < len(cals) else "-"
            cvn = cvns[i] if i < len(cvns) else "-"
            print(f"  calibration {cal:18} CVN {cvn}")
        if not cals and not cvns:
            print("  (no calibration ID or CVN reported)")
        if e.can_id in odd_vin:
            print("  VIN differs from the other ECUs: possibly a donor or replacement module (provenance)")
    if s.args.save:
        path = data_dir() / "snapshots" / f"{time.strftime('%Y-%m-%dT%H%M%S')}-ecus.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        snapshot = {
            "kind": "ecu-identity",
            "taken": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "adapter": s.link.describe(),
            "ecus": [{"can_id": ecu_name(e.can_id), "name": e.name, "vin": e.vin,
                      "calibration_ids": e.calibration_ids, "cvns": e.cvns,
                      "service09": sorted(f"{i:02X}" for i in e.service09 or ())} for e in ecus.values()],
        }
        path.write_text(json.dumps(snapshot, indent=1) + "\n")
        s.saved.append(path)
        print(f"Saved to {path} (contains the VIN: keep it out of the repo)", file=sys.stderr)


def cmd_obd_tests(s: Session) -> None:
    """Service 06 test results per ECU, MID and TID, against their limits (ADR-0035)."""
    tables = monitors.load_tables()
    only = None
    if s.args.mid:
        try:
            only = {int(m, 16) for m in s.args.mid.split(",") if m.strip()}
        except ValueError:
            raise Obd2ToolError(f"--mid takes hex MIDs, e.g. 01,21 (got {s.args.mid!r})") from None
    results = monitors.read_tests(s.link, tables, only)
    if not results:
        print("No ECU answered 06 00 (service 06 test results).")
    counts = {"PASS": 0, "FAIL": 0, "?": 0}
    saved = []
    for ecu, mids in sorted(results.items()):
        print(f"ECU {ecu_name(ecu)}: {len(mids)} monitor(s) answered")
        for mid, (tests, extra) in sorted(mids.items()):
            m = tables.mids.get(mid)
            print(f"  MID {mid:02X}  {m.description if m else '(no name in the data file)'}")
            if not tests:
                print("    (no test records)")
            for t in tests:
                tid = tables.tids.get(t.tid)
                name = tid.description if tid else "(no standard name)"
                cells = [monitors.format_value(t, tables, w) for w in ("value", "min", "max")]
                print(f"    TID {t.tid:02X}  {name:46} value {cells[0]:>14}  min {cells[1]:>14}  "
                      f"max {cells[2]:>14}  {t.verdict()}")
                u = tables.uasids.get(t.uasid)
                if u is None:
                    print(f"            UASID {t.uasid:02X} is not in the data file: shown raw, pass/fail unknown")
                elif u.kind == "raw":
                    print(f"            UASID {t.uasid:02X} shown raw: {u.note}")
                counts[t.verdict()] += 1
                saved.append({"ecu": ecu_name(ecu), "mid": f"{mid:02X}", "mid_name": m.name if m else None,
                              "tid": f"{t.tid:02X}", "tid_name": tid.name if tid else None,
                              "uasid": f"{t.uasid:02X}", "raw": t.raw.hex(), "value": cells[0],
                              "min": cells[1], "max": cells[2], "result": t.verdict()})
            if extra:
                print(f"    ({extra} byte(s) left over: not a whole 9-byte record)")
    if results:
        print(f"{sum(counts.values())} test(s): {counts['PASS']} pass, {counts['FAIL']} fail"
              + (f", {counts['?']} unknown" if counts["?"] else ""))
    if s.args.save:
        path = data_dir() / "snapshots" / f"{time.strftime('%Y-%m-%dT%H%M%S')}-obd-tests.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"kind": "obd-tests", "taken": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                                    "adapter": s.link.describe(), "tests": saved}, indent=1) + "\n")
        s.saved.append(path)
        print(f"Saved to {path}", file=sys.stderr)


def _hex_range(text: str) -> range:
    lo, _, hi = text.partition("-")
    return range(int(lo, 16), int(hi or lo, 16) + 1)


def _hex_ranges(text: str) -> list[int]:
    """'1600-16FF,1801' -> every number in the comma-separated ranges."""
    return [n for part in text.split(",") if part for n in _hex_range(part)]


def _target(s: Session) -> Target:
    tx = int(s.args.tx, 16)
    return Target(tx, int(s.args.rx, 16)) if s.args.rx else Target.from_tx(tx)


def _meaning(s: Session, kind: str, number: int) -> None:
    """With `--vehicle NAME`: print what the profile says the identifier, output or routine is (ADR-0019).
    Information only; it changes nothing that is sent."""
    profile = getattr(s.args, "profile", None)
    if profile:
        print(profile.describe(kind, int(s.args.tx, 16), number))


def cmd_modules(s: Session) -> None:
    a = s.args
    dids = [d for d in uds.load_dids() if d.default]
    found: list[discovery.Module] = []
    volvo = getattr(a, "volvo", None)
    if not (a.uds11 or a.uds29 or a.tp20 or volvo):
        print(f"UDS, 11-bit, OBD request ids 7E0-7E7 (wider: --uds11 700-7FF; --uds29; --tp20 for VW/Audi)")
        found += discovery.identify_uds(s.link, discovery.scan_uds11(s.link), dids)
    if a.uds11:
        print(f"UDS, 11-bit, request ids {a.uds11}")
        offset = int(a.rx_offset, 16) if getattr(a, "rx_offset", None) else None
        found += discovery.identify_uds(s.link, discovery.scan_uds11(s.link, _hex_range(a.uds11), offset), dids)
    if a.uds29:
        print(f"UDS, 29-bit, target addresses {a.uds29}")
        found += discovery.identify_uds(s.link, discovery.scan_uds29(s.link, _hex_range(a.uds29)), dids)
    if volvo:
        print(f"Volvo, 29-bit, module numbers {volvo}")
        found += discovery.identify_uds(s.link, discovery.scan_volvo(s.link, _hex_ranges(volvo)), dids)
    if a.tp20:
        print(f"VW TP2.0, addresses {a.tp20}")
        found += discovery.scan_tp20(s.link, _hex_range(a.tp20))
    if not found:
        print("No module answered.")
    vin_names = {d.name for d in dids if d.vin}
    for m in found:
        print(f"{m.address}")
        for k, v in m.ident.items():
            print(f"  {k:24} {'(present, not shown)' if k in vin_names else v}")
        if m.error:
            print(f"  {m.error}")
    if a.save:
        path = data_dir() / "snapshots" / f"{time.strftime('%Y-%m-%dT%H%M%S')}-modules.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        snap = {"kind": "module-scan", "taken": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "adapter": s.link.describe(), "modules": [m.snapshot() for m in found]}
        path.write_text(json.dumps(snap, indent=1) + "\n")
        s.saved.append(path)
        print(f"Saved to {path} (may contain the VIN: keep it out of the repo)", file=sys.stderr)


def _kwp_module(s: Session):
    """(name, channel) of the KWP2000 module the command names: `--tp20 ADDR` (a TP2.0 channel) or
    `--kwp-tx ID` (plain ISO-TP, ADR-0049); None when neither is given."""
    a = s.args
    if getattr(a, "tp20", None):
        return f"tp20 {a.tp20}", Tp20(s.link, int(a.tp20, 16))
    if getattr(a, "kwp_tx", None):
        tx = int(a.kwp_tx, 16)
        target = Target(tx, int(a.kwp_rx, 16)) if a.kwp_rx else Target.from_tx(tx)
        return f"kwp {target}", KwpIsoTp(s.link, target)
    return None


def cmd_module_dtc(s: Session) -> None:
    module = _kwp_module(s)
    if module:
        where, channel = module
        with channel as ch:
            try:
                codes = kwp.with_session(ch, kwp.read_dtcs)
            except kwp.KwpNegative as e:
                if e.code != 0x11:
                    raise
                codes = None  # no KWP: read the codes as UDS inside the channel (ADR-0025)
                uds_codes = uds.read_dtcs(UdsOverTp20(ch), None)
        if codes is None:
            _print_uds_codes(f"{where} (UDS)", uds_codes, s.args.all)
            return
        print(f"{where}: {len(codes)} code(s)")
        for c in codes:
            print(f"  {c.text()}")
        return
    if not s.args.tx:
        raise Obd2ToolError("Give --tx (UDS), --tp20 (VW/Audi) or --kwp-tx (KWP2000 on plain ISO-TP).")
    target = _target(s)
    if s.args.extended:
        uds.extended_session(s.link, target)
    _print_uds_codes(str(target), uds.read_dtcs(s.link, target), s.args.all)


def _print_uds_codes(name: str, codes: list, show_all: bool) -> None:
    """Codes with a failure bit, confirmed ones first. Many modules (the Ram's, 2026-12-03) list every code
    they can set, most with only "not completed" bits: those are hidden unless --all."""
    failed = [c for c in codes if c.failed()]
    confirmed = [c for c in failed if c.status & 0x08]
    print(f"{name}: {len(codes)} code(s) reported, {len(failed)} with a failure bit, {len(confirmed)} confirmed")
    shown = codes if show_all else sorted(failed, key=lambda c: not c.status & 0x08)
    for c in shown:
        print(f"  {c.code}  status 0x{c.status:02X}  {', '.join(c.flags())}")
    hidden = len(codes) - len(shown)
    if hidden:
        print(f"  ({hidden} with only \"not completed\" bits not shown; --all shows them)")


def cmd_module_functions(s: Session) -> None:
    """What one VW/Audi module says it supports (KWP2000 31 B8 00 00, ADR-0016)."""
    where, channel = _need_kwp_module(s)
    with channel as ch:
        data = kwp.with_session(ch, kwp.supported_functions)
    print(f"{where}: {data.hex(' ').upper() or '(empty)'}")
    if len(data) % 2 == 0:
        for i in range(0, len(data), 2):
            code = int.from_bytes(data[i : i + 2], "big")
            print(f"  {code:04X}  {kwp.FUNCTION_NAMES.get(code, '(not named)')}")
    print("The layout and names come from an emulator's source, not a car: compare with what the module does.")


PROBE_DIDS = (0xF187, 0xF189, 0xF191, 0xF197)
PROBE_SETUP_MS = (40, 40, 100, 250)     # TP2.0 setup listen windows, tried in turn until one answers


def _probe_try(read) -> tuple[str, str]:
    """(outcome, detail) of one probe read: answered, refused (it answered with a negative response, so it
    speaks that protocol) or no answer."""
    try:
        value = read()
    except (uds.NegativeResponse, kwp.KwpNegative) as e:
        return "refused", str(e)
    except LinkError as e:
        return "no answer", str(e)
    if value is None:
        return "no answer", ""
    return "answered", value if isinstance(value, str) else json.dumps(value)


def cmd_probe(s: Session) -> None:
    """How one module talks (ADR-0049): UDS on ISO-TP, KWP2000 on ISO-TP, and with --tp20 KWP2000 and UDS
    inside a TP2.0 channel. Identification reads only."""
    a = s.args
    target = _target(s)
    rows: list[tuple[str, str, str]] = []
    rows.append(("UDS testerPresent 3E 00", *_probe_try(
        lambda: None if s.link.uds(target, b"\x3e\x00") is None else "answered")))
    for did in PROBE_DIDS:
        rows.append((f"UDS 22 {did:04X}", *_probe_try(
            lambda did=did: (lambda v: None if v is None else uds.text(v))(uds.read_did(s.link, target, did)))))
    ch = KwpIsoTp(s.link, target)
    rows.append(("KWP2000 1A 9B (identification)", *_probe_try(lambda: kwp.with_session(ch, kwp.identify))))
    if a.tp20:
        name = f"TP2.0 {a.tp20}"
        # On the Q7 (2026-12-03) 01 and 02, always the first two setups of a scan, never answered, and 03
        # answered at once: the setup is tried again, with longer listen windows, before 01 counts as silent.
        for ms in PROBE_SETUP_MS:
            timing = dataclasses.replace(tp20.DEFAULT_TIMING, setup_ms=ms, setup_tries=1)
            try:
                with Tp20(s.link, int(a.tp20, 16), timing=timing) as tp:
                    rows.append((f"{name} channel setup, {ms} ms window", "answered", ""))
                    rows.append((f"{name} KWP2000 1A 9B", *_probe_try(lambda: kwp.with_session(tp, kwp.identify))))
                    rows.append((f"{name} UDS 22 F187", *_probe_try(
                        lambda: (lambda v: None if v is None else uds.text(v))(
                            uds.read_did(UdsOverTp20(tp), None, 0xF187)))))
                break
            except LinkError as e:
                rows.append((f"{name} channel setup, {ms} ms window", "no answer", str(e)))
    print(f"Probe of {target}" + (f" and TP2.0 {a.tp20}" if a.tp20 else "") + ". Identification reads only.")
    for label, outcome, detail in rows:
        print(f"  {label:38} {outcome:10} {detail}".rstrip())
    speaks = []
    if any(o != "no answer" for lab, o, _ in rows if lab.startswith("UDS")):
        speaks.append("UDS on ISO-TP" if any(o == "answered" for lab, o, _ in rows if lab.startswith("UDS 22"))
                      else "something on ISO-TP (UDS reads refused)")
    if any(o == "answered" for lab, o, _ in rows if lab.startswith("KWP2000")):
        speaks.append(f"KWP2000 on ISO-TP (module-dtc, blocks: --kwp-tx {target.tx:X})")
    if a.tp20 and any(o == "answered" for lab, o, _ in rows if lab.startswith("TP2.0") and "setup" not in lab):
        speaks.append(f"TP2.0 at {a.tp20}")
    print("Answers: " + ("; ".join(speaks) if speaks else "none"))
    if a.save:
        path = data_dir() / "snapshots" / f"{time.strftime('%Y-%m-%dT%H%M%S')}-probe.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"kind": "probe", "taken": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                                    "target": str(target), "tp20": a.tp20, "adapter": s.link.describe(),
                                    "rows": [{"request": r[0], "outcome": r[1], "detail": r[2]} for r in rows]},
                                   indent=1) + "\n")
        s.saved.append(path)
        print(f"Saved to {path} (may contain the VIN: keep it out of the repo)", file=sys.stderr)


def _need_kwp_module(s: Session):
    module = _kwp_module(s)
    if not module:
        raise Obd2ToolError("Give --tp20 ADDR (a TP2.0 module) or --kwp-tx ID (KWP2000 on plain ISO-TP).")
    return module


def cmd_blocks(s: Session) -> None:
    """VW/Audi measuring blocks, each field decoded by its formula id (ADR-0020). Reads only (KWP 21 nn).
    With `--vehicle NAME`: the profile's name for a field is printed next to it (ADR-0022); information
    only, it changes nothing that is sent."""
    table = blocks.load_table()
    profile = getattr(s.args, "profile", None)
    if profile and s.args.tp20 and not profile.tp20_module(int(s.args.tp20, 16)):
        print(f"Profile {profile.slug}: no kwp-tp20 module at address {s.args.tp20}; the fields are not named.")
    bad = [g for g in s.args.groups if not 0 <= g <= 255]
    if bad:
        raise Obd2ToolError(f"Measuring block groups are 0 to 255, not {bad[0]}.")
    n = 0
    where, channel = _need_kwp_module(s)
    with channel as ch:
        while s.args.count == 0 or n < s.args.count:
            for group in s.args.groups:
                try:
                    fields = kwp.with_session(ch, lambda c: kwp.read_block(c, group))
                except kwp.KwpNegative as e:
                    print(f"{where} group {group:03d}: refused: {e}")
                    continue
                print(f"{where} group {group:03d}:" + ("" if fields else " (empty)"))
                for i, v in enumerate(table.decode_block(fields), 1):
                    mark = (f"formula from {table.credit(v.source)}, unverified on a car"
                            + ("; SOURCES DISAGREE: " + v.formula.disputed if v.formula.disputed else "")) if v.decoded else ""
                    named = profile.block_field(int(s.args.tp20, 16), group, i) if profile and s.args.tp20 else None
                    name = f"= {named.label()}  " if named else ""
                    print(f"  {i}  id {v.formula_id:<3d}  {v.text():24}  {name}{mark}".rstrip())
            n += 1
            wait_until = time.monotonic() + s.args.interval
            while (s.args.count == 0 or n < s.args.count) and time.monotonic() < wait_until:
                time.sleep(min(0.2, max(0.0, wait_until - time.monotonic())))
                ch.keepalive()
    print("The formula id says how to compute a value, not what it measures; the formulas are a community "
          "table (ADR-0020), not checked on this car.")


def cmd_did(s: Session) -> None:
    if bool(s.args.tx) == bool(s.args.tp20):
        raise Obd2ToolError("Give --tx (UDS) or --tp20 (VW/Audi, UDS inside TP2.0), one of them.")
    if s.args.tp20:
        with Tp20(s.link, int(s.args.tp20, 16)) as ch:
            _read_dids(s, UdsOverTp20(ch), None)
        return
    target = _target(s)
    if s.args.extended:
        uds.extended_session(s.link, target)
    _read_dids(s, s.link, target)


def _read_dids(s: Session, link, target) -> None:
    known = {d.name: d for d in uds.load_dids()}
    for item in s.args.dids:
        d = known.get(item)
        did = d.did if d else int(item, 16)
        try:
            value = uds.read_did(link, target, did)
        except uds.NegativeResponse as e:
            print(f"{did:04X}  refused: {e}")
            continue
        shown = "(no answer)" if value is None else ("(present, not shown)" if d and d.vin else uds.text(value))
        print(f"{did:04X}  {d.name if d else '-':24} {shown}")
        if target is not None:
            _meaning(s, "identifier", did)


def cmd_clear_codes(s: Session) -> None:
    """Clear trouble codes (ADR-0012): the emissions ECUs with OBD service 04, or one module with --tx or
    --tp20. Shows and saves what will be erased first; needs the session approval (ADR-0011)."""
    a = s.args
    cap = safety.WRITE_CAPABILITIES["clear-codes"]
    parked = writes.check_parked(s.link, allow_idle=a.idle, assume_parked=a.parked)
    vehicle = approvals.vehicle_key(next(iter(sorted(obd.read_vin(s.link).values())), None))
    ch = Tp20(s.link, int(a.tp20, 16)).open() if a.tp20 else None
    try:
        if ch:
            where, read = f"module tp20 {a.tp20}", lambda: writes.kwp_codes(ch)
        elif a.tx:
            target = _target(s)
            where, read = f"module {target}", lambda: writes.uds_codes(s.link, target)
        else:
            where, read = "every emissions ECU (OBD service 04)", lambda: writes.obd_codes(s.link)
        before = read()
        freeze = None if (ch or a.tx) else writes.obd_freeze_frame(s.link, s.catalog)
        counters = None if (ch or a.tx) else obd.since_clear(s.link, s.catalog)
        print(f"Clear codes on {where}. Vehicle: {parked}.")
        print(f"Codes now (saved to the run log first): {json.dumps(before)}")
        if counters is not None:
            print_since_clear(counters)
        print(f"Lasting effect: {cap.lasting}")
        grant = approvals.Approvals().require("clear-codes", vehicle, hours=a.hours)
        log = writes.run_log("clear-codes")
        try:
            log.write({"capability": "clear-codes", "vehicle": vehicle, "approval": grant.source, "target": where,
                       "parked": parked, "before": before, **({"freeze_frame": freeze} if freeze else {}),
                       **({"since_clear": {ecu_name(e): v for e, v in counters.items()}} if counters else {})})
            if ch:
                writes.clear_kwp(ch, grant)
                confirmed = True
            elif a.tx:
                confirmed = writes.clear_uds(s.link, target, grant)
            else:
                confirmed = [ecu_name(e) for e in writes.clear_obd(s.link, grant)]
            after = read()
            log.write({"confirmed": confirmed, "after": after})
        except Exception as e:
            log.write({"error": str(e)})
            raise
        finally:
            log.close()
        print(f"Confirmed by: {confirmed if isinstance(confirmed, list) else ('the module' if confirmed else 'nobody (no answer)')}")
        print(f"Codes after: {json.dumps(after)}")
        if not (ch or a.tx):
            print_readiness(obd.readiness(s.link, s.catalog))
        print(f"Run log: {log.path}", file=sys.stderr)
    finally:
        if ch:
            ch.close()


def _vehicle(s: Session) -> str:
    return approvals.vehicle_key(next(iter(sorted(obd.read_vin(s.link).values())), None))


def cmd_approve(s: Session) -> None:
    """Record the owner's approval of a capability on the connected vehicle (ADR-0011, ADR-0013)."""
    a = s.args
    store, vehicle = approvals.Approvals(), _vehicle(s)
    if a.owner_said is None:
        grant = store.require(a.capability, vehicle, hours=a.hours)
    elif not a.owner_said.strip():
        raise Obd2ToolError("--owner-said needs the owner's own words.")
    else:
        grant = store.grant(a.capability, vehicle, a.hours, f"relayed: {a.owner_said.strip()}")
    print(f"'{grant.capability}' approved on vehicle {vehicle} until "
          f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(grant.expires))} ({grant.source})")


def cmd_write_did(s: Session) -> None:
    """Write one UDS data identifier in one module (ADR-0014): old value read, shown and saved first; read
    back after. Needs the session approval for `coding`."""
    a = s.args
    cap = safety.WRITE_CAPABILITIES["coding"]
    target, did, value = _target(s), int(a.did, 16), bytes.fromhex(a.value)
    parked = writes.check_parked(s.link, allow_idle=a.idle, assume_parked=a.parked)
    vehicle = _vehicle(s)
    if a.extended:
        uds.extended_session(s.link, target)
    old = uds.read_did(s.link, target, did)
    if old is None:
        raise Obd2ToolError(f"Module {target} didn't answer for {did:04X}; nothing was sent.")
    show = lambda b: b.hex(" ").upper()
    print(f"Write {did:04X} in module {target}. Vehicle: {parked}.")
    _meaning(s, "identifier", did)
    print(f"  now: {show(old)}\n  new: {show(value)}")
    print(f"Lasting effect: {cap.lasting}")
    if old == value:
        print("Already that value; nothing was sent.")
        return
    grant = approvals.Approvals().require("coding", vehicle, hours=a.hours)
    log = writes.run_log("coding")
    try:
        log.write({"capability": "coding", "vehicle": vehicle, "approval": grant.source, "target": str(target),
                   "parked": parked, "did": f"{did:04X}", "before": show(old), "new": show(value)})
        try:
            after = writes.write_did(s.link, target, did, value, old, grant)
        except Exception as e:
            log.write({"error": str(e)})
            raise
        log.write({"after": show(after) if after is not None else None, "verified": after == value})
    finally:
        log.close()
    print(f"  read back: {show(after) if after is not None else '(no answer)'}"
          f"  {'OK' if after == value else 'DOES NOT MATCH the new value'}")
    print(f"To undo: write-did --tx {a.tx} {did:04X} {old.hex().upper()}")
    print(f"Run log: {log.path}", file=sys.stderr)


def _change(s: Session, capability: str, what: str, record: dict, run):
    """The common path of a change (ADR-0011): parked check, what will happen on screen, the session
    approval, a run log around `run(grant, log)`."""
    a = s.args
    cap = safety.WRITE_CAPABILITIES[capability]
    parked = writes.check_parked(s.link, allow_idle=a.idle, assume_parked=a.parked)
    vehicle = _vehicle(s)
    print(f"{what}. Vehicle: {parked}.")
    print(f"Lasting effect: {cap.lasting}")
    grant = approvals.Approvals().require(capability, vehicle, hours=a.hours)
    log = writes.run_log(capability)
    try:
        log.write({"capability": capability, "vehicle": vehicle, "approval": grant.source, "parked": parked, **record})
        try:
            return run(grant, log)
        except BaseException as e:
            log.write({"error": str(e) or type(e).__name__})
            raise
    finally:
        log.close()
        print(f"Run log: {log.path}", file=sys.stderr)


def _hex(b: bytes | None) -> str:
    return "(no answer)" if b is None else (b.hex(" ").upper() or "(empty)")


def cmd_io_control(s: Session) -> None:
    """Hold one output of one module at a state for a few seconds, then return control (ADR-0015)."""
    a = s.args
    target, did, state = _target(s), int(a.did, 16), bytes.fromhex(a.state)
    seconds = max(0.0, min(a.seconds, writes.MAX_HOLD_S))

    def run(grant, log):
        if not a.no_session:
            uds.extended_session(s.link, target)
        during, after = writes.drive_output(s.link, target, did, state, seconds, grant)
        log.write({"during": _hex(during), "after": _hex(after)})
        print(f"  while driven: {_hex(during)}\n  control returned, module reports: {_hex(after)}")

    _meaning(s, "output", did)
    _change(s, "active-test", f"Drive output {did:04X} of module {target} to {_hex(state)} for {seconds:g} s, "
            "then return control", {"target": str(target), "did": f"{did:04X}", "state": _hex(state),
                                    "seconds": seconds}, run)


def cmd_routine(s: Session) -> None:
    """Start, stop or read the results of one routine in one module (ADR-0015)."""
    a = s.args
    target, rid, data = _target(s), int(a.rid, 16), bytes.fromhex(a.data)
    action = {"start": 0x01, "stop": 0x02, "results": 0x03}[a.action]

    def run(grant, log):
        if not a.no_session:
            uds.extended_session(s.link, target)
        answer = uds.routine(s.link, target, action, rid, data, grant)
        log.write({"answer": _hex(answer)})
        print(f"  module answered: {_hex(answer)}")

    _meaning(s, "routine", rid)
    _change(s, "active-test", f"Routine {rid:04X} in module {target}: {a.action}"
            + (f" with {_hex(data)}" if data else ""),
            {"target": str(target), "routine": f"{rid:04X}", "action": a.action, "data": _hex(data)}, run)


def _service_rows(s: Session):
    profile = getattr(s.args, "profile", None)
    if profile is None:
        raise Obd2ToolError("Give --vehicle NAME (see `profile list`): service intervals come from its profile.")
    if not profile.service_intervals:
        raise Obd2ToolError(f"Profile {profile.slug} has no service intervals yet. Find the identifier "
                            "(docs/operations.md, \"Service intervals\"), then `profile add-service`.")
    return profile


def _service_target(profile, row) -> Target:
    m = profile.module(row.module)
    return Target(m.tx, m.rx) if m.rx is not None else Target.from_tx(m.tx)


def cmd_service(s: Session) -> None:
    """Read every service counter the vehicle's profile lists (ADR-0030). Reads only."""
    profile = _service_rows(s)
    for row in profile.service_intervals:
        target = _service_target(profile, row)
        try:
            if s.args.extended:
                uds.extended_session(s.link, target)
            raw = uds.read_did(s.link, target, row.did)
        except uds.NegativeResponse as e:
            shown = f"refused: {e}"
        else:
            shown = "(no answer)" if raw is None else f"{row.text(raw):14} raw {_hex(raw)}"
        mark = "verified" if row.verified else "UNVERIFIED"
        print(f"{row.name:24} {shown}   [{row.module} {row.did:04X}; {mark}; {row.reset_text()}]")


def cmd_service_reset(s: Session) -> None:
    """Reset one service counter the way its profile row says (ADR-0030, RO-13): write the row's fixed
    value under the `coding` approval, or start the row's routine under `active-test`."""
    a = s.args
    profile = _service_rows(s)
    row = profile.service_interval(a.interval)
    if row is None:
        raise Obd2ToolError(f"Profile {profile.slug} has no service interval {a.interval!r} (has: "
                            f"{', '.join(r.name for r in profile.service_intervals)}).")
    if a.value is not None:
        try:
            row = dataclasses.replace(row, reset_write=bytes.fromhex(a.value).hex(), reset_routine=None)
        except ValueError:
            raise Obd2ToolError("--value is hex, e.g. 0064.") from None
    if not row.reset_write and row.reset_routine is None:
        raise Obd2ToolError(f"How {row.name} is reset is not known yet (the profile row has no reset_write or "
                            "reset_routine). Give --value HEX to write a value of your own. Nothing was sent.")
    target = _service_target(profile, row)
    mark = "verified" if row.verified else "UNVERIFIED"
    print(f"Service counter {row.name} ({row.module} {row.did:04X}; {mark}; source: {row.source}).")
    if not row.verified:
        print("This row is unverified: what the reset does on this vehicle is not confirmed.")
    if a.extended:
        uds.extended_session(s.link, target)
    old = uds.read_did(s.link, target, row.did)
    if old is None:
        raise Obd2ToolError(f"Module {target} didn't answer for {row.did:04X}; nothing was sent.")
    print(f"  now: {row.text(old)} (raw {_hex(old)})")
    if row.reset_write:
        value = row.reset_bytes()
        print(f"  reset writes: {row.text(value)} (raw {_hex(value)})")
        if old == value:
            print("Already at the reset value; nothing was sent.")
            return

        def run(grant, log):
            after = writes.write_did(s.link, target, row.did, value, old, grant)
            log.write({"after": _hex(after), "verified": after == value})
            print(f"  read back: {row.text(after) if after is not None else '(no answer)'}"
                  f"  {'OK' if after == value else 'DOES NOT MATCH the reset value'}")
            print(f"To undo: write-did --tx {target.tx:X} --rx {target.rx:X} {row.did:04X} {old.hex().upper()}")

        _change(s, "coding", f"Reset {row.name}: write {row.did:04X} in module {target}",
                {"service_interval": row.name, "target": str(target), "did": f"{row.did:04X}",
                 "before": _hex(old), "new": _hex(value)}, run)
        return

    def run(grant, log):
        uds.extended_session(s.link, target)
        answer = uds.routine(s.link, target, 0x01, row.reset_routine, b"", grant)
        after = uds.read_did(s.link, target, row.did)
        log.write({"answer": _hex(answer), "after": _hex(after)})
        print(f"  module answered: {_hex(answer)}")
        print(f"  now: {row.text(after) if after is not None else '(no answer)'} (raw {_hex(after)})")
        print("A routine reset has no undo: the old value is in the run log.")

    _change(s, "active-test", f"Reset {row.name}: start routine {row.reset_routine:04X} in module {target}",
            {"service_interval": row.name, "target": str(target), "routine": f"{row.reset_routine:04X}",
             "before": _hex(old)}, run)


def _negative_text(protocol: str, answer: bytes) -> str:
    if len(answer) >= 3 and answer[0] == 0x7F:
        names = kwp.KWP_NRC if protocol == "kwp" else uds.NRC_NAMES
        return f"  refused: 0x{answer[2]:02X} {names.get(answer[2], 'unknown')}"
    return ""


def cmd_send(s: Session) -> None:
    """Send requests the owner types, in order, to one module or as an OBD broadcast (ADR-0031). Reads go
    straight out; anything else needs the `raw` approval once per session, never while the vehicle moves,
    and is logged with what came back. Each request is shown and decoded first."""
    a = s.args
    if a.at:
        return _send_at(s)
    if sum(bool(x) for x in (a.tx, a.tp20, a.obd)) != 1:
        raise Obd2ToolError("Give one of --tx ID (UDS to one module), --tp20 ADDR (VW/Audi), --obd (broadcast) "
                            "or --at (adapter commands).")
    try:
        payloads = [bytes.fromhex(h) for h in a.requests]
    except ValueError:
        raise Obd2ToolError("Requests are hex, e.g. 2E060001 or \"2E 06 00 01\" (one argument each).") from None
    if any(not p for p in payloads):
        raise Obd2ToolError("An empty request; nothing was sent.")
    protocol = "obd" if a.obd else "kwp" if a.tp20 and not a.uds else "uds"
    where = ("OBD broadcast" if a.obd else f"TP2.0 module {a.tp20.upper()}" + (" (UDS inside)" if a.uds else "")
             if a.tp20 else f"module {_target(s)}")
    print(f"To {where}:")
    for p in payloads:
        print(f"  {p.hex(' ').upper():24} {safety.describe(protocol, p)}")
    changes = [p for p in payloads if safety.describe(protocol, p).startswith("CHANGE")]
    grant = log = None
    if changes:
        parked = writes.check_parked(s.link, allow_idle=a.idle, assume_parked=a.parked)
        print(f"Vehicle: {parked}.")
        grant = approvals.Approvals().require("raw", _vehicle(s), hours=a.hours)
        log = writes.run_log("raw")
        log.write({"capability": "raw", "approval": grant.source, "to": where, "parked": parked,
                   "requests": [p.hex(" ").upper() for p in payloads]})
    try:
        if a.tp20:
            with Tp20(s.link, int(a.tp20, 16)) as ch:
                send = (lambda p: ch.request_uds(p, grant)) if a.uds else (lambda p: ch.request(p, grant))
                _send_each(payloads, protocol, lambda p: {None: send(p)}, log)
        elif a.obd:
            _send_each(payloads, protocol, lambda p: s.link.query(p[0], p[1:], grant), log)
        else:
            target = _target(s)

            def one(p):
                if p[0] == 0x2E and len(p) > 3 and grant is not None:   # save what a write replaces
                    try:
                        old = s.link.uds(target, b"\x22" + p[1:3], a.timeout_ms)
                    except Obd2ToolError:
                        old = None
                    if old and old[:1] == b"\x62":
                        print(f"  before {p[1:3].hex().upper()}: {_hex(old[3:])}   (to undo: send --tx {a.tx} "
                              f"2E{p[1:3].hex().upper()}{old[3:].hex().upper()})")
                        log.write({"before": {p[1:3].hex().upper(): _hex(old[3:])}})
                return {target.rx: s.link.uds(target, p, a.timeout_ms, grant)}

            _send_each(payloads, protocol, one, log)
    except BaseException as e:
        if log:
            log.write({"error": str(e) or type(e).__name__})
        raise
    finally:
        if log:
            log.close()
            print(f"Run log: {log.path}", file=sys.stderr)


def _send_at(s: Session) -> None:
    """The owner's own ELM327 commands (ADR-0032). Session settings and queries go at once; anything else
    (programmable parameters, baud rate, saved protocol) needs the `raw` approval and is logged."""
    if not isinstance(s.link, Elm327Link):
        raise Obd2ToolError("--at is for an ELM327 adapter; the raw CAN link has no adapter commands.")
    if any((s.args.tx, s.args.tp20, s.args.obd)):
        raise Obd2ToolError("--at sends adapter commands only; don't combine it with --tx, --tp20 or --obd.")
    cmds = [c if c.upper().startswith("AT") else "AT" + c for c in s.args.requests]
    print("To the adapter:")
    for c in cmds:
        print(f"  {c:24} {safety.describe('at', c.encode())}")
    grant = log = None
    if any(safety.describe("at", c.encode()).startswith("CHANGE") for c in cmds):
        grant = approvals.Approvals().require("raw", _vehicle(s), hours=s.args.hours)
        log = writes.run_log("raw")
        log.write({"capability": "raw", "approval": grant.source, "to": "adapter", "requests": cmds})
    try:
        for c in cmds:
            lines = s.link.at(c, timeout=5.0, grant=grant)
            print(f"> {c}\n< {' | '.join(lines) or '(no answer)'}")
            if log:
                log.write({"sent": c, "answers": lines})
    finally:
        if log:
            log.close()
            print(f"Run log: {log.path}", file=sys.stderr)
    print("The adapter's settings may now differ from what this tool expects: unplug it or send ATZ before "
          "the next command.")


def _send_each(payloads, protocol, send, log) -> None:
    for p in payloads:
        answers = send(p)
        print(f"> {p.hex(' ').upper()}")
        if not answers or all(v is None for v in answers.values()):
            print("< (no answer)")
        for ecu, answer in sorted(answers.items(), key=lambda kv: kv[0] or 0):
            if answer is None:
                continue
            who = f"{ecu_name(ecu)} " if protocol == "obd" else ""
            print(f"< {who}{_hex(answer)}{_negative_text(protocol, answer)}")
        if log:
            log.write({"sent": p.hex(" ").upper(),
                       "answers": {(ecu_name(k) if k is not None else "-"): _hex(v) for k, v in answers.items()}})


def cmd_restore(s: Session) -> None:
    """Write a UDS module's backed-up identifiers back where they differ (ADR-0034): each through the
    `write-did` path (ADR-0014) under the `coding` approval, old value logged, read back, undo printed.
    Identification (F180-F19F) is listed as skipped. A module whose part or software numbers differ from
    the backup's is refused unless `--force` (an accident guard, ADR-0031)."""
    a = s.args
    try:
        doc = backup.load(a.file)
    except ValueError as e:
        raise Obd2ToolError(str(e)) from None
    backup.restorable(doc)
    pause = backup.delay_s(a.delay)
    target = backup.target_of(doc)
    vins = backup.read_vins(s.link)
    last = [time.monotonic()]

    def keepalive() -> None:
        if a.extended and time.monotonic() - last[0] > sweep.TESTER_PRESENT_S:
            last[0] = time.monotonic()
            uds.tester_present(s.link, target)

    if a.extended:
        uds.extended_session(s.link, target)
    steps = backup.plan(s.link, target, doc, vins, pause, keepalive)
    print(f"Restore module {target} from {os.path.basename(a.file)} (taken {doc.get('taken')}).")
    print("\n".join(backup.describe_plan(steps, target)) or "  (the backup holds no identifier value)")
    changed = backup.identity_changes(doc, steps)
    if changed:
        print("The module does not match the backup:", *[f"  {c}" for c in changed], sep="\n")
    todo = [st for st in steps if st.action == "write"]
    if a.dry_run:
        if changed and not a.force:
            print("Without --force, a restore to this module would be refused.")
        print(f"Dry run: {len(todo)} identifier(s) would be written; nothing was sent and no approval was asked.")
        return
    if changed and not a.force:
        raise Obd2ToolError("Not restored: the module's identity differs from the backup's (a different part or "
                            "software). If this is meant, run it again with --force. Nothing was sent.")
    if not todo:
        print("Nothing to write.")
        return
    shown = lambda st, b: "(not shown)" if st.hidden else _hex(b)

    def run(grant, log):
        done, failed = [], []
        for n, st in enumerate(todo):
            try:
                after = writes.write_did(s.link, target, st.did, st.saved, st.now, grant)
            except (uds.NegativeResponse, WriteBlocked) as e:
                log.write({"did": f"{st.did:04X}", "before": _hex(st.now), "new": _hex(st.saved), "error": str(e)})
                print(f"  {st.did:04X}: not written: {e}")
                failed.append(st)
                if isinstance(e, WriteBlocked):     # security access: no further request (ADR-0014)
                    failed += todo[n + 1:]
                    if todo[n + 1:]:
                        print(f"  Stopped: {len(todo) - n - 1} more not sent ("
                              + ", ".join(f"{x.did:04X}" for x in todo[n + 1:]) + ")")
                    break
                continue
            log.write({"did": f"{st.did:04X}", "before": _hex(st.now), "new": _hex(st.saved),
                       "after": _hex(after), "verified": after == st.saved})
            print(f"  {st.did:04X}: written; read back {shown(st, after)}  "
                  f"{'OK' if after == st.saved else 'DOES NOT MATCH the backup'}")
            done.append(st)
        if done:
            print("To undo:")
            for st in done:
                print(f"  write-did --tx {target.tx:X} --rx {target.rx:X} {st.did:04X} "
                      + ("<the old value in the run log>" if st.hidden else st.now.hex().upper()))
        if failed:
            raise Obd2ToolError(f"{len(failed)} of {len(todo)} identifier(s) were not restored: "
                                + ", ".join(f"{x.did:04X}" for x in failed))

    _change(s, "coding", f"Restore {len(todo)} identifier(s) in module {target} from backup {os.path.basename(a.file)}",
            {"target": str(target), "backup": os.path.basename(a.file), "backup_taken": doc.get("taken"),
             "force": bool(changed) and a.force, "identity_changes": changed,
             "plan": [{"did": f"{st.did:04X}", "before": _hex(st.now), "new": _hex(st.saved)} for st in todo]}, run)


def cmd_approvals(args: argparse.Namespace) -> int:
    store = approvals.Approvals()
    if args.revoke:
        print(f"Revoked {store.revoke()} approval(s).")
        return 0
    grants = store.active()
    for g in grants:
        print(f"{g.capability:16} vehicle {g.vehicle}  until {time.strftime('%Y-%m-%d %H:%M', time.localtime(g.expires))}  ({g.source})")
    if not grants:
        print("No approvals in force.")
    return 0


def cmd_baseline(s: Session) -> None:
    """A first visit to a vehicle in one go, reads only: adapter and protocol, ECUs, supported PIDs, codes
    and readiness, modules; snapshots saved and taken into the provenance register."""
    a = s.args
    a.save = True
    steps = [("Adapter and protocol", cmd_info), ("ECUs", cmd_ecus), ("Supported PIDs", cmd_pids),
             ("Codes, freeze frame, readiness", cmd_dtc), ("Modules", cmd_modules)]
    failed = []
    for title, step in steps:
        print(f"\n== {title} ==")
        try:
            step(s)
        except (Obd2ToolError, uds.NegativeResponse, kwp.KwpNegative) as e:
            failed.append(title)
            print(f"  failed: {e}")
    print("\n== Provenance register ==")
    register = provenance.Register()
    for path in s.saved:
        try:
            result = register.add(snapshots.load(path), a.label)
            print(f"  {path.name}: {len(result['new'])} new, {len(result['added'])} seen before (new observation), "
                  f"{len(result['same'])} unchanged; {len(result['mismatch'])} with another VIN")
        except ValueError as e:
            print(f"  {path.name}: not added ({e}); add it later with `provenance add --label NAME`")
    register.save()
    if not s.saved:
        print("  nothing was saved")
    if failed:
        raise Obd2ToolError("Baseline finished with failed steps: " + ", ".join(failed))


def cmd_compare(args: argparse.Namespace) -> int:
    if backup.is_backup(args.old) or backup.is_backup(args.new):
        return backup.compare_command(args)      # ADR-0034
    try:
        changes = snapshots.compare(snapshots.load(args.old), snapshots.load(args.new))
    except (OSError, ValueError) as e:
        print(f"obd2tool: {e}", file=sys.stderr)
        return 2
    print("\n".join(changes) if changes else "No differences.")
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    """Show a plan the way it is shown for confirmation, and whether it is valid; with --new, write a
    programming plan (ADR-0043). Offline; sends nothing."""
    if args.new:
        return flash.create_plan(args)
    try:
        doc = plan.load(args.file)
    except (OSError, ValueError) as e:
        print(f"obd2tool: {e}", file=sys.stderr)
        return 2
    errors = plan.validate(doc)
    if errors:
        print(f"Not valid ({len(errors)}):", *[f"  {e}" for e in errors], sep="\n")
        print(f"SHA-256 {plan.digest(doc)}")
        return 1
    print("\n".join(plan.describe(doc)))
    return 0


# `profile add-regen` options that go into the [[regen]] row as given (ADR-0036; docs/configuration.md).
REGEN_OPTIONS = ("protocol", "start", "stop", "duration", "coolant_min_c", "fuel_min_pct", "conditions", "pids",
                 "blocks", "drive_speed_min_kmh", "drive_rpm_min", "drive_rpm_max")


def _profile_add(args: argparse.Namespace) -> int:
    """Record one finding in the vehicle's local file, outside the repo (ADR-0022): a module, the name of a
    measuring block field, or the name of an identifier. Never touches the packaged profiles."""
    a = args
    source = (a.source or "").strip() or (f"the car, {time.strftime('%Y-%m-%d')}" if a.verified else "")
    if not source:
        raise Obd2ToolError("Give --source TEXT (where this comes from), or --verified if it was read from the "
                            "car or confirmed by the owner.")
    try:
        number = {k: int(getattr(a, k), 16) for k in ("tp20", "tx", "rx", "did", "reset_routine")
                  if getattr(a, k, None)}
    except ValueError:
        raise Obd2ToolError("--tp20, --tx, --rx and DID are hex numbers, e.g. 01, 7E0, 0600.") from None
    profile = profiles.load(a.name)
    if a.action == "add-regen":
        if profile.regen(a.text):
            raise Obd2ToolError(f"Profile {a.name} already has a regeneration named {a.text!r} "
                                f"(`profile show {a.name}`); give another name.")
        table, row = "regen", {"module": a.module, "name": a.text, "mode": a.mode, "procedure": a.procedure}
        row.update({k: getattr(a, k) for k in REGEN_OPTIONS if getattr(a, k) is not None})
        if a.engine_running:
            row["engine_running"] = True
    elif a.action == "add-module":
        if ("tp20" in number) == ("tx" in number):
            raise Obd2ToolError("Give --tp20 ADDR (VW/Audi TP2.0) or --tx ID (UDS/OBD request id), one of them.")
        table, row = "module", {"id": a.module_id, "name": a.text}
        if "tp20" in number:
            row.update(protocol="kwp-tp20", address=number["tp20"])
        else:
            row.update(protocol=a.protocol, tx=number["tx"], **({"rx": number["rx"]} if "rx" in number else {}))
    elif a.action == "name-field":
        module = profile.tp20_module(number["tp20"])
        if not module:
            raise Obd2ToolError(f"Profile {a.name} has no kwp-tp20 module at address {a.tp20}. Add it first: "
                                f'profile add-module {a.name} ID "MODULE NAME" --tp20 {a.tp20} --verified')
        table, row = "block_field", {"module": module.id, "group": a.group, "field": a.field, "name": a.text}
    elif a.action != "add-regen":
        module = next((m for m in profile.modules if m.tx == number["tx"]), None)
        if not module:
            raise Obd2ToolError(f"Profile {a.name} has no module with request id {a.tx}. Add it first: "
                                f'profile add-module {a.name} ID "MODULE NAME" --tx {a.tx} --verified')
    if a.action == "add-service":
        table, row = "service_interval", {"module": module.id, "did": number["did"], "name": a.text}
        row.update({k: getattr(a, k) for k in ("unit", "scale", "offset", "reset_write") if getattr(a, k) is not None})
        if "reset_routine" in number:
            row["reset_routine"] = number["reset_routine"]
    elif a.action == "name-did":
        table, row = "identifier", {"module": module.id, "did": number["did"], "name": a.text,
                                    "meaning": a.meaning or a.text}
    for key in ("unit_note", "notes"):
        if getattr(a, key, None):
            row[key] = getattr(a, key)
    row.update(source=source, verified=a.verified)
    path, replaced = profiles.add_local(a.name, table, row)
    print(f"Recorded in {path} (local, outside the repo):")
    print("  " + profiles.row_text(table, row).strip().replace("\n", "\n  "))
    if replaced:
        print("It replaces the local row:")
        print("  " + profiles.row_text(table, replaced).strip().replace("\n", "\n  "))
    return 0


def cmd_profile(args: argparse.Namespace) -> int:
    """Vehicle profiles (ADR-0019): list, show one, check them all, and record findings in a vehicle's
    local file (ADR-0022). Offline; sends nothing."""
    try:
        if args.action in ("add-module", "name-field", "name-did", "add-service", "add-regen"):
            return _profile_add(args)
        if args.action == "show":
            print(profiles.load(args.name).show())
            return 0
        if args.action == "list":
            for name in profiles.names():
                try:
                    p = profiles.load(name)
                    print(f"{name:24} {p.name}" + (f"  [local findings: {p.local_rows} row(s)]" if p.local_file else ""))
                except profiles.ProfileError:
                    print(f"{name:24} NOT VALID (see `profile check`)")
            for name in profiles.local_names():
                if name not in profiles.names():
                    print(f"{name:24} LOCAL FILE WITHOUT A PROFILE (see `profile check`)")
            return 0
        results = profiles.check_all()
        for path in args.files:
            try:
                with open(path, encoding="utf-8") as f:
                    profiles.parse(f.read(), os.path.basename(path).removesuffix(".toml"))
                results[path] = []
            except profiles.ProfileError as e:
                results[path] = e.errors
    except (OSError, Obd2ToolError) as e:
        print(f"obd2tool: {e}", file=sys.stderr)
        return 2
    for name, errors in results.items():
        print(f"{name}: " + (f"not valid ({len(errors)})" if errors else "ok"), *[f"  {e}" for e in errors], sep="\n")
    return 1 if any(results.values()) else 0


def cmd_ports(_args: argparse.Namespace) -> None:
    ports = list_ports()
    print("\n".join(f"{p} -> {os.path.realpath(p)}" for p in ports) or "No USB serial devices found.")


WRITE_COMMANDS = {"clear-codes": cmd_clear_codes, "write-did": cmd_write_did, "approve": cmd_approve,
                  "io-control": cmd_io_control, "routine": cmd_routine, "service-reset": cmd_service_reset,
                  "send": cmd_send, "restore": cmd_restore}
COMMANDS = {**WRITE_COMMANDS, "baseline": cmd_baseline, "module-functions": cmd_module_functions, "modules": cmd_modules, "module-dtc": cmd_module_dtc, "probe": cmd_probe, "did": cmd_did, "info": cmd_info, "pids": cmd_pids, "live": cmd_live, "dtc": cmd_dtc, "log": cmd_log, "ecus": cmd_ecus}
COMMANDS["blocks"] = cmd_blocks
COMMANDS["service"] = cmd_service     # ADR-0030
COMMANDS["obd-tests"] = cmd_obd_tests   # ADR-0035
COMMANDS["sweep"] = sweep.command   # ADR-0021
COMMANDS["backup"] = backup.command   # ADR-0034
COMMANDS["regen"] = regen.command     # ADR-0036
COMMANDS["procedure"] = procedure.command   # ADR-0040
COMMANDS["visit"] = visit.command     # ADR-0039
COMMANDS["flash"] = lambda s: flash.cmd_flash(s.link, s.args, lambda: _vehicle(s))     # ADR-0043
COMMANDS["fw"] = lambda s: flash.cmd_fw_read(s.link, s.args, lambda: _vehicle(s))      # `fw read`, ADR-0043


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="obd2tool", description="Vehicle diagnostics over an ELM327: reads, and approved changes.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--port", help="serial device (default: $OBD2TOOL_PORT, else the first in /dev/serial/by-id)")
    p.add_argument("--baud", type=int, help="baud rate (default: try the common ones)")
    p.add_argument("--replay", metavar="FILE", help="use a recorded transcript instead of an adapter")
    p.add_argument("--sim", action="store_true", help="practice: a built-in simulated car instead of an adapter; "
                   "data goes to the `sim` subfolder of the data directory")
    p.add_argument("--record", metavar="FILE", help="record the session to FILE (VIN redacted)")
    p.add_argument("--can", metavar="INTERFACE", help="use a SocketCAN interface (can0) instead of an ELM327 "
                   "adapter; with --sim: the practice car on a simulated bus")
    p.add_argument("--can-29bit", action="store_true", help="with --can: OBD-II broadcasts on 29-bit ids")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("ports", help="list USB serial devices")
    sub.add_parser("info", help="adapter, protocol, VIN")
    sub.add_parser("pids", help="supported PIDs per ECU")
    ecus = sub.add_parser("ecus", help="ECUs answering, with name, calibration IDs and CVNs (service 09)")
    ecus.add_argument("--save", action="store_true", help="also save a snapshot under $OBD2TOOL_DATA_DIR/snapshots")
    mods = sub.add_parser("modules", help="find modules (UDS, VW TP2.0) and read their identification")
    mods.add_argument("--uds11", metavar="RANGE", help="11-bit UDS request ids to try, e.g. 700-7FF (default: 7E0-7E7)")
    mods.add_argument("--rx-offset", metavar="HEX", help="with --uds11: listen on request id + HEX instead of 7XX, "
                      "e.g. --rx-offset=-280 (Stellantis body modules)")
    mods.add_argument("--uds29", metavar="RANGE", help="29-bit UDS target addresses to try, e.g. 00-FF")
    mods.add_argument("--tp20", metavar="RANGE", help="VW/Audi TP2.0 addresses to try, e.g. 01-7F")
    mods.add_argument("--volvo", metavar="RANGES", nargs="?", const="1600-16FF,1800-18FF,1A00-1AFF",
                      help="Volvo module numbers to try (ADR-0050), e.g. 1630 or 1600-16FF,1A01 "
                           "(default: 1600-16FF,1800-18FF,1A00-1AFF)")
    mods.add_argument("--save", action="store_true", help="also save a snapshot under $OBD2TOOL_DATA_DIR/snapshots")
    mdtc = sub.add_parser("module-dtc", help="trouble codes of one module (UDS 19 02, or KWP 18 over TP2.0)")
    mdtc.add_argument("--tx", help="UDS request id, e.g. 7E0 or 18DA10F1")
    mdtc.add_argument("--rx", help="UDS answer id (default: tx + 8, or the 29-bit pair)")
    mdtc.add_argument("--tp20", metavar="ADDR", help="VW/Audi TP2.0 address instead, e.g. 01")
    mdtc.add_argument("--kwp-tx", metavar="ID", help="KWP2000 on plain ISO-TP to this request id instead, e.g. 7E0 (ADR-0049)")
    mdtc.add_argument("--kwp-rx", metavar="ID", help="with --kwp-tx: the answer id (default: tx + 8)")
    bl = sub.add_parser("baseline", help="first visit in one go (reads only): info, ecus, pids, dtc, modules; saves and registers")
    bl.add_argument("--label", help="name for the vehicle in the provenance register, e.g. q7")
    bl.add_argument("--uds11", metavar="RANGE", help="as for `modules`")
    bl.add_argument("--uds29", metavar="RANGE", help="as for `modules`")
    bl.add_argument("--tp20", metavar="RANGE", help="as for `modules` (VW/Audi only)")
    mf = sub.add_parser("module-functions", help="what one VW/Audi TP2.0 module says it supports (31 B8 00 00)")
    mf.add_argument("--tp20", metavar="ADDR")
    mf.add_argument("--kwp-tx", metavar="ID", help="KWP2000 on plain ISO-TP to this request id instead, e.g. 7E0 (ADR-0049)")
    mf.add_argument("--kwp-rx", metavar="ID", help="with --kwp-tx: the answer id (default: tx + 8)")
    blk = sub.add_parser("blocks", help="VW/Audi measuring blocks of one TP2.0 module, decoded (KWP 21 nn; reads only)")
    blk.add_argument("--tp20", metavar="ADDR", help="module address, hex, e.g. 01")
    blk.add_argument("--kwp-tx", metavar="ID", help="KWP2000 on plain ISO-TP to this request id instead, e.g. 7E0 (ADR-0049)")
    blk.add_argument("--kwp-rx", metavar="ID", help="with --kwp-tx: the answer id (default: tx + 8)")
    blk.add_argument("groups", metavar="GROUP", nargs="+", type=int, help="group numbers, decimal, 0 to 255")
    blk.add_argument("--count", type=int, default=1, help="read the groups N times (default 1; 0: until Ctrl-C)")
    blk.add_argument("--interval", type=float, default=1.0, help="seconds between rounds (default 1)")
    prb = sub.add_parser("probe", help="how one module talks: UDS or KWP2000 on ISO-TP, or TP2.0 (identification reads only)")
    prb.add_argument("--tx", required=True, help="request id, e.g. 7E0")
    prb.add_argument("--rx", help="answer id (default: tx + 8)")
    prb.add_argument("--tp20", metavar="ADDR", help="also try this VW/Audi TP2.0 address, e.g. 01")
    prb.add_argument("--save", action="store_true", help="also save the results under $OBD2TOOL_DATA_DIR/snapshots")
    didp = sub.add_parser("did", help="read UDS data identifiers from one module")
    didp.add_argument("--tx")
    didp.add_argument("--tp20", metavar="ADDR", help="a VW/Audi module that answers UDS inside TP2.0 (ADR-0025)")
    didp.add_argument("--rx")
    didp.add_argument("--extended", action="store_true", help="start an extended session (10 03) first")
    mdtc.add_argument("--extended", action="store_true", help="start an extended session (10 03) first")
    mdtc.add_argument("--all", action="store_true", help="also list codes with only \"not completed\" bits")
    clr = sub.add_parser("clear-codes", help="clear trouble codes: OBD service 04, or one module (needs approval)")
    clr.add_argument("--tx", help="one UDS module instead, by request id")
    clr.add_argument("--rx")
    clr.add_argument("--tp20", metavar="ADDR", help="one VW/Audi TP2.0 module instead")
    clr.add_argument("--idle", action="store_true", help="allow the engine to be idling")
    clr.add_argument("--parked", action="store_true", help="no ECU reports speed (bench): the owner says it is parked")
    clr.add_argument("--hours", type=float, default=approvals.DEFAULT_HOURS, help="how long a new approval lasts (default 2)")
    wd = sub.add_parser("write-did", help="write one UDS data identifier in one module (needs approval)")
    wd.add_argument("--tx", required=True)
    wd.add_argument("--rx")
    wd.add_argument("did", help="identifier, hex, e.g. 0600")
    wd.add_argument("value", help="new value, hex, same length as the current one")
    wd.add_argument("--extended", action="store_true", help="start an extended session (10 03) first")
    io = sub.add_parser("io-control", help="hold one output of a module at a state, then return control (needs approval)")
    io.add_argument("did", help="output identifier, hex")
    io.add_argument("state", help="control state, hex (what the module expects for this output)")
    io.add_argument("--seconds", type=float, default=3.0, help="how long to hold it (default 3, at most 30)")
    rt = sub.add_parser("routine", help="start, stop or read the results of a routine in a module (needs approval)")
    rt.add_argument("action", choices=["start", "stop", "results"])
    rt.add_argument("rid", help="routine identifier, hex")
    rt.add_argument("--data", default="", help="option bytes, hex")
    for w in (io, rt):
        w.add_argument("--tx", required=True)
        w.add_argument("--rx")
        w.add_argument("--no-session", action="store_true", help="don't start an extended session (10 03) first")
    snd = sub.add_parser("send", help="send requests you type, in order (reads at once; anything else needs the "
                         "`raw` approval)")
    snd.add_argument("requests", nargs="+", metavar="HEX", help="one request per argument, e.g. 1003 2E060001")
    snd.add_argument("--tx", help="UDS: the module's request id, hex")
    snd.add_argument("--rx", help="UDS: its answer id (default tx + 8, or the 29-bit pair)")
    snd.add_argument("--tp20", metavar="ADDR", help="VW/Audi: KWP2000 to this TP2.0 address")
    snd.add_argument("--uds", action="store_true", help="with --tp20: UDS inside the TP2.0 channel")
    snd.add_argument("--obd", action="store_true", help="an OBD-II broadcast: the first byte is the service")
    snd.add_argument("--at", action="store_true", help="ELM327 adapter commands, e.g. \"ATPP 0C SV 08\" (ADR-0032)")
    snd.add_argument("--timeout-ms", type=int, help="how long to wait for an answer (UDS)")
    sv = sub.add_parser("service", help="read the service counters the vehicle's profile lists (oil life, ...)")
    sr = sub.add_parser("service-reset", help="reset one service counter as its profile row says (needs approval)")
    sr.add_argument("interval", metavar="NAME", help="the counter's name, as `service` prints it")
    for w in (sv, sr):
        w.add_argument("--vehicle", metavar="NAME", required=True, help="the vehicle profile (see `profile list`)")
        w.add_argument("--extended", action="store_true", help="start an extended session (10 03) first")
    sr.add_argument("--value", metavar="HEX", help="write this instead of the row's reset value")
    backup.add_parser(sub)               # `backup` and `restore` (ADR-0034)
    regen.add_parser(sub)                # ADR-0036
    procedure.add_parser(sub)            # ADR-0040
    visit.add_parser(sub)                # ADR-0039
    for w in (wd, io, rt, sr, snd, sub.choices["restore"]):
        w.add_argument("--idle", action="store_true", help="allow the engine to be idling")
        w.add_argument("--parked", action="store_true", help="no ECU reports speed (bench): the owner says it is parked")
        w.add_argument("--hours", type=float, default=approvals.DEFAULT_HOURS, help="how long a new approval lasts (default 2)")
    ap = sub.add_parser("approve", help="record the owner's approval of a capability on the connected vehicle")
    ap.add_argument("capability", choices=sorted(safety.WRITE_CAPABILITIES))
    ap.add_argument("--hours", type=float, default=approvals.DEFAULT_HOURS)
    ap.add_argument("--owner-said", metavar="TEXT", help="the owner's own words approving it, when relayed by an agent (ADR-0013)")
    apr = sub.add_parser("approvals", help="list the approvals in force (offline)")
    apr.add_argument("--revoke", action="store_true", help="revoke them all")
    didp.add_argument("dids", nargs="+", help="names from data/iso14229_identification.toml or hex, e.g. F187")
    sweep.add_parser(sub)
    cmp = sub.add_parser("compare", help="differences between two snapshots of one kind: `ecus --save`, "
                         "`modules --save`, or `sweep` of the same module (offline)")
    cmp.add_argument("old")
    cmp.add_argument("new")
    pr = sub.add_parser("profile", help="vehicle profiles: what is known about each vehicle (offline)")
    prsub = pr.add_subparsers(dest="action", required=True)
    prsub.add_parser("list", help="the profiles")
    prsub.add_parser("show", help="one profile, each row with its source").add_argument("name")
    prsub.add_parser("check", help="validate every profile and local findings file; exit 1 if one is not "
                     "valid").add_argument("files", nargs="*", help="also check these profile files (a draft)")
    pam = prsub.add_parser("add-module", help="record a module in the vehicle's local findings file (ADR-0022)")
    pam.add_argument("name", help="the vehicle profile")
    pam.add_argument("module_id", metavar="ID", help="short name other rows use, e.g. engine")
    pam.add_argument("text", metavar="MODULE_NAME", help="what the module is")
    pam.add_argument("--tp20", metavar="ADDR", help="VW/Audi TP2.0 address, hex (protocol kwp-tp20)")
    pam.add_argument("--tx", metavar="ID", help="request id, hex (protocol uds, or --protocol obd)")
    pam.add_argument("--rx", metavar="ID", help="answer id, hex")
    pam.add_argument("--protocol", choices=["uds", "obd"], default="uds", help="with --tx (default uds)")
    pnf = prsub.add_parser("name-field", help="record what one measuring block field is (local findings file)")
    pnf.add_argument("name", help="the vehicle profile")
    pnf.add_argument("--tp20", metavar="ADDR", required=True, help="the module's TP2.0 address, hex")
    pnf.add_argument("group", type=int, help="group number, decimal, 1 to 255")
    pnf.add_argument("field", type=int, help="position in the group, from 1 (as `blocks` numbers them)")
    pnf.add_argument("text", metavar="TEXT", help="what the field is")
    pnf.add_argument("--unit-note", metavar="TEXT", help="a note about the unit or scaling")
    pnd = prsub.add_parser("name-did", help="record what one UDS identifier is (local findings file)")
    pnd.add_argument("name", help="the vehicle profile")
    pnd.add_argument("--tx", metavar="ID", required=True, help="the module's request id, hex")
    pnd.add_argument("did", metavar="DID", help="identifier, hex")
    pnd.add_argument("text", metavar="TEXT", help="a name for the identifier")
    pnd.add_argument("--meaning", metavar="TEXT", help="what it means (default: the same as TEXT)")
    pas = prsub.add_parser("add-service", help="record a service counter and, if known, how it is reset "
                           "(local findings file, ADR-0030)")
    pas.add_argument("name", help="the vehicle profile")
    pas.add_argument("--tx", metavar="ID", required=True, help="the module's request id, hex")
    pas.add_argument("did", metavar="DID", help="the identifier that holds the counter, hex")
    pas.add_argument("text", metavar="NAME", help="a short name, e.g. oil_life")
    pas.add_argument("--unit", metavar="TEXT", help="e.g. %%, km, days")
    pas.add_argument("--scale", type=float, help="value = raw * scale + offset (default 1)")
    pas.add_argument("--offset", type=float)
    pas.add_argument("--reset-write", metavar="HEX", help="the bytes a reset writes to the identifier")
    pas.add_argument("--reset-routine", metavar="RID", help="the routine a reset starts, hex")
    par = prsub.add_parser("add-regen", help="record a DPF regeneration procedure (local findings file, ADR-0036)")
    par.add_argument("name", help="the vehicle profile")
    par.add_argument("text", metavar="ROW", help="a short name for the row, unique in the profile; what `regen` takes")
    par.add_argument("--module", metavar="ID", required=True, help="a module id of the profile (`profile show`)")
    par.add_argument("--mode", choices=profiles.REGEN_MODES, required=True,
                     help="parked (vehicle stopped, engine may idle) or driving (may start while moving)")
    par.add_argument("--procedure", metavar="TEXT", required=True, help="the documented steps, as the source gives them")
    par.add_argument("--protocol", choices=["uds", "kwp"], help="default uds; kwp on a TP2.0 module")
    par.add_argument("--start", metavar="HEX", help='the start requests, hex, separated by spaces, e.g. "1003 3101ABCD"')
    par.add_argument("--stop", metavar="HEX", help="the stop requests, as --start (only with --start)")
    par.add_argument("--duration", metavar="TEXT")
    par.add_argument("--coolant-min-c", type=float, metavar="C", help="condition: coolant at least C (PID 05)")
    par.add_argument("--fuel-min-pct", type=float, metavar="PCT", help="condition: fuel level at least PCT (PID 2F)")
    par.add_argument("--engine-running", action="store_true", help="condition: rpm above 0 (PID 0C)")
    par.add_argument("--conditions", metavar="TEXT", help="conditions the tool can't check; printed")
    par.add_argument("--pids", metavar="HEX,...", help='service 01 PIDs to show, e.g. "8B, 7C"')
    par.add_argument("--blocks", metavar="N,...", help="measuring block groups to show (TP2.0 modules only)")
    par.add_argument("--drive-speed-min-kmh", type=float, metavar="KMH", help="driving rows: speed target")
    par.add_argument("--drive-rpm-min", type=float, metavar="RPM", help="driving rows: rpm band, low end")
    par.add_argument("--drive-rpm-max", type=float, metavar="RPM", help="driving rows: rpm band, high end")
    for w in (pam, pnf, pas, par):
        w.add_argument("--notes", metavar="TEXT", help="anything else worth keeping")
    for w in (pam, pnf, pnd, pas, par):
        w.add_argument("--verified", action="store_true", help="read from the car or confirmed by the owner")
        w.add_argument("--source", metavar="TEXT", help="where it comes from (default with --verified: "
                       "\"the car, <today>\"; required without)")
    blk.add_argument("--vehicle", metavar="NAME", help="a vehicle profile (see `profile list`): print its name "
                     "for each field next to it; changes nothing that is sent")
    for w in (didp, wd, io, rt):
        w.add_argument("--vehicle", metavar="NAME", help="a vehicle profile (see `profile list`): print what it "
                       "says the identifier means; changes nothing that is sent")
    pl = sub.add_parser("plan", help="check and show a plan file, or write a programming plan with --new "
                        "(offline; nothing is sent or run)")
    pl.add_argument("file")
    flash.add_plan_options(pl)           # ADR-0043
    flash.add_parser(sub)                # ADR-0043
    provenance.add_parser(sub)
    buscli.add_parser(sub)
    flash.add_fw_read(fw.add_parser(sub))   # ADR-0042; `fw read`: ADR-0043
    eec4.add_parser(sub)                 # ADR-0041
    sub.add_parser("dtc", help="stored, pending and permanent codes, and the freeze frame")
    ot = sub.add_parser("obd-tests", help="on-board monitor test results (service 06) against their limits, "
                        "PASS or FAIL per test")
    ot.add_argument("--mid", metavar="HEX", help="only these monitor ids, comma-separated, e.g. 01,21 "
                    "(default: every one the ECU lists)")
    ot.add_argument("--save", action="store_true", help="also save the results under $OBD2TOOL_DATA_DIR/snapshots")
    for name, help_text in (("live", "chosen PIDs, refreshing"), ("log", "log chosen PIDs to a file")):
        sp = sub.add_parser(name, help=help_text)
        sp.add_argument("--pids", help="comma-separated names or hex PIDs (see `pids`); `diesel`: the diesel and "
                        "aftertreatment PIDs the car supports")
        sp.add_argument("--interval", type=float, default=1.0, help="seconds between polls (default 1)")
        sp.add_argument("--count", type=int, default=0, help="stop after N polls (default: until Ctrl-C)")
        if name == "log":
            sp.add_argument("--format", choices=("jsonl", "truck"), default="jsonl",
                            help="jsonl (default): decoded values; truck: raw `O` lines of the truck_computer log")
    gc = sub.add_parser("gen-c", help="C header with the PID tables and a decoder, for firmware (offline)")
    gc.add_argument("--out", metavar="FILE", help="write here instead of standard output")
    sv2 = sub.add_parser("serve", help="local HTTP API for the obd2tool app, reads only (ADR-0051)")
    sv2.add_argument("--host", dest="serve_host", action="append", help="address to listen on; repeat for more "
                     "(default 127.0.0.1; the workstation's tailnet address for the phone, ADR-0052)")
    sv2.add_argument("--port", dest="serve_port", type=int, default=8765, help="TCP port (default 8765)")
    sv2.add_argument("--allow-host", dest="serve_allow", action="append", default=[],
                     help="another name the app may use as Host (the workstation's tailnet name)")
    rl = sub.add_parser("relay", help="the phone's adapter link over the tailnet (ADR-0052)")
    rl.add_argument("--phone-host", required=True, help="the address phones connect to (the tailnet address)")
    rl.add_argument("--phone-port", type=int, default=8766, help="(default 8766)")
    rl.add_argument("--tool-port", type=int, default=8767, help="on 127.0.0.1 (default 8767)")
    tl = sub.add_parser("telemetry", help="decode the `O` lines of a truck_computer log file (offline)")
    tl.add_argument("action", choices=("decode",))
    tl.add_argument("file")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.sim and (args.replay or args.port):
        print("obd2tool: --sim is the built-in simulated car; it can't be combined with --replay or --port.",
              file=sys.stderr)
        return 2
    if args.can and (args.replay or args.port or args.record):
        print("obd2tool: --can is the raw CAN link; --replay, --port and --record are for the ELM327 adapter.",
              file=sys.stderr)
        return 2
    set_practice(args.sim)
    try:
        if args.sim:
            print("SIMULATOR: a made-up practice car. Nothing is connected and no vehicle is touched. "
                  f"Data: {data_dir()}", file=sys.stderr)
        return _dispatch(args)
    finally:
        set_practice(False)


def _dispatch(args: argparse.Namespace) -> int:
    if args.command == "ports":
        cmd_ports(args)
        return 0
    if args.command == "serve":               # ADR-0051: each run is its own `python -m obd2tool`
        from obd2tool import serve
        return serve.main([*(x for h in (args.serve_host or ["127.0.0.1"]) for x in ("--host", h)),
                           "--port", str(args.serve_port), *(x for h in args.serve_allow for x in ("--allow-host", h)),
                           *(["--sim"] if args.sim else [])])
    if args.command == "relay":               # ADR-0052
        from obd2tool import relay
        return relay.main(["--phone-host", args.phone_host, "--phone-port", str(args.phone_port),
                           "--tool-port", str(args.tool_port)])
    if args.command == "compare":
        return cmd_compare(args)
    if args.command == "backup" and args.action == "compare":
        return backup.compare_command(args)
    if args.command == "approvals":
        return cmd_approvals(args)
    if args.command == "plan":
        return cmd_plan(args)
    if args.command == "gen-c":
        return cmd_gen_c(args)
    if args.command == "telemetry":
        return cmd_telemetry(args)
    if args.command == "provenance":
        return provenance.command(args)
    if args.command == "bus":
        return buscli.command(args)
    if args.command == "fw" and args.action != "read":
        return fw.command(args)
    if args.command == "flash" and args.dry_run:
        try:
            return flash.dry_run(args)            # the plan and images only: no adapter
        except Obd2ToolError as e:
            print(f"obd2tool: {e}", file=sys.stderr)
            return 2
    if args.command == "eec4":
        return eec4.command(args)
    if args.command == "profile":
        return cmd_profile(args)
    session = None
    try:
        if getattr(args, "vehicle", None):
            args.profile = profiles.load(args.vehicle)
        if args.command == "visit" and args.list:
            return visit.show_plan(args)          # the plan only: no adapter
        session = Session(args)
        COMMANDS[args.command](session)
        return 0
    except KeyboardInterrupt:
        return 0
    except (uds.NegativeResponse, kwp.KwpNegative) as e:
        print(f"obd2tool: the module refused: {e}", file=sys.stderr)
        return 2
    except Obd2ToolError as e:
        print(f"obd2tool: {e}", file=sys.stderr)
        return 2
    finally:
        if session:
            session.close()
