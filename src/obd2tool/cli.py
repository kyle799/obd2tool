"""obd2tool command line. Every command only reads (ADR-0002)."""

import argparse
import json
import os
import sys
import time

from obd2tool import __version__, obd, snapshots
from obd2tool.elm327 import Elm327Link
from obd2tool.errors import Obd2ToolError
from obd2tool.logfile import JsonlLog, data_dir
from obd2tool.pids import Catalog, load_catalog
from obd2tool.transport.fake import FakeElm327
from obd2tool.transport.recorder import RecordingTransport
from obd2tool.transport.serial_port import list_ports, open_serial

# SAE J1979 service 09 info types, for the `pids` listing.
SERVICE09_NAMES = {0x02: "vin", 0x04: "calibration_id", 0x06: "calibration_verification_numbers",
                   0x08: "in_use_performance_tracking", 0x0A: "ecu_name"}

DEFAULT_LIVE = ["engine_rpm", "vehicle_speed", "coolant_temp", "engine_load", "module_voltage"]


def ecu_name(can_id: int) -> str:
    return f"{can_id:03X}" if can_id <= 0x7FF else f"{can_id:08X}"


class Session:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        if args.replay:
            transport = FakeElm327.from_file(args.replay)
        else:
            port = args.port or os.environ.get("OBD2TOOL_PORT") or next(iter(list_ports()), None)
            if not port:
                raise Obd2ToolError("No adapter found in /dev/serial/by-id/. Plug it in or pass --port.")
            transport = open_serial(port, args.baud)
        self.recorder = RecordingTransport(transport) if args.record else None
        self.link = Elm327Link(self.recorder or transport)
        self.catalog = load_catalog()

    def close(self) -> None:
        if self.recorder:
            self.recorder.save(self.args.record, f"obd2tool {self.args.command}")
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
        try:
            return [s.catalog.lookup(k.strip()) for k in s.args.pids.split(",") if k.strip()]
        except KeyError as e:
            raise Obd2ToolError(str(e.args[0])) from None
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


def cmd_dtc(s: Session) -> None:
    for ecu, st in sorted(obd.monitor_status(s.link).items()):
        print(f"ECU {ecu_name(ecu)}: MIL {'ON' if st.mil_on else 'off'}, {st.dtc_count} stored code(s) reported")
    for service, label in ((0x03, "Stored"), (0x07, "Pending"), (0x0A, "Permanent")):
        result = obd.read_dtcs(s.link, service)
        print(f"{label}:")
        if not result:
            print("  (no answer)")
        for ecu, codes in sorted(result.items()):
            print(f"  ECU {ecu_name(ecu)}: {', '.join(codes) if codes else 'none'}")
    print("Freeze frame 0:")
    frames = obd.freeze_frame(s.link, s.catalog)
    if not frames:
        print("  (none)")
    for ecu, (trigger, readings) in sorted(frames.items()):
        print(f"  ECU {ecu_name(ecu)}: stored by {trigger or 'no code'}")
        for r in readings:
            print(f"    {r.definition.name:24} {r.text()}")


def cmd_log(s: Session) -> None:
    defs = selected_pids(s)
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
        print(f"Saved to {path} (contains the VIN: keep it out of the repo)", file=sys.stderr)


def cmd_compare(args: argparse.Namespace) -> int:
    try:
        changes = snapshots.compare(snapshots.load(args.old), snapshots.load(args.new))
    except (OSError, ValueError) as e:
        print(f"obd2tool: {e}", file=sys.stderr)
        return 2
    print("\n".join(changes) if changes else "No differences.")
    return 0


def cmd_ports(_args: argparse.Namespace) -> None:
    ports = list_ports()
    print("\n".join(f"{p} -> {os.path.realpath(p)}" for p in ports) or "No USB serial devices found.")


COMMANDS = {"info": cmd_info, "pids": cmd_pids, "live": cmd_live, "dtc": cmd_dtc, "log": cmd_log, "ecus": cmd_ecus}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="obd2tool", description="Read-only OBD-II diagnostics (ELM327).")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--port", help="serial device (default: $OBD2TOOL_PORT, else the first in /dev/serial/by-id)")
    p.add_argument("--baud", type=int, help="baud rate (default: try the common ones)")
    p.add_argument("--replay", metavar="FILE", help="use a recorded transcript instead of an adapter")
    p.add_argument("--record", metavar="FILE", help="record the session to FILE (VIN redacted)")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("ports", help="list USB serial devices")
    sub.add_parser("info", help="adapter, protocol, VIN")
    sub.add_parser("pids", help="supported PIDs per ECU")
    ecus = sub.add_parser("ecus", help="ECUs answering, with name, calibration IDs and CVNs (service 09)")
    ecus.add_argument("--save", action="store_true", help="also save a snapshot under $OBD2TOOL_DATA_DIR/snapshots")
    cmp = sub.add_parser("compare", help="differences between two `ecus --save` snapshots (offline)")
    cmp.add_argument("old")
    cmp.add_argument("new")
    sub.add_parser("dtc", help="stored, pending and permanent codes, and the freeze frame")
    for name, help_text in (("live", "chosen PIDs, refreshing"), ("log", "log chosen PIDs to a file")):
        sp = sub.add_parser(name, help=help_text)
        sp.add_argument("--pids", help="comma-separated names or hex PIDs (see `pids`)")
        sp.add_argument("--interval", type=float, default=1.0, help="seconds between polls (default 1)")
        sp.add_argument("--count", type=int, default=0, help="stop after N polls (default: until Ctrl-C)")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "ports":
        cmd_ports(args)
        return 0
    if args.command == "compare":
        return cmd_compare(args)
    session = None
    try:
        session = Session(args)
        COMMANDS[args.command](session)
        return 0
    except KeyboardInterrupt:
        return 0
    except Obd2ToolError as e:
        print(f"obd2tool: {e}", file=sys.stderr)
        return 2
    finally:
        if session:
            session.close()
