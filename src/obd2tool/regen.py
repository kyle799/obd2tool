"""DPF regeneration (ADR-0036): `regen --vehicle NAME [ROW]`.

A vehicle profile's `[[regen]]` row names the module, the mode (parked, or while driving), the documented
procedure with its source, the conditions, the readings to show and, once known, the start and stop
requests. Without a start request the command reads and shows the readings and conditions and says how to
find the request; nothing is sent. With one: the requests are shown first, the conditions are checked from
live readings (a failed one refuses unless `--force`), the start goes out under the capability whose list
covers it (`raw` when none does), and the readings are shown live until Ctrl-C, which sends the stop
request. `writes.check_regen_vehicle` holds the one exception to the moving rule: a driving row.
"""

import contextlib
import math
import sys
import time
from dataclasses import dataclass, field

from obd2tool import approvals, blocks, kwp, obd, safety, uds, writes
from obd2tool.errors import Obd2ToolError
from obd2tool.link import Target
from obd2tool.tp20 import Tp20

PRACTICE_PROFILE = "sim-practice"     # made up: only with --sim
HOT = ("During a regeneration the exhaust is very hot: do it outdoors, away from anything that burns "
       "(dry grass, leaves, fuel, a garage).")
# Always read: speed, rpm, coolant, fuel level (standard PIDs; the conditions use them).
BASIC = {0x0D: "speed", 0x0C: "rpm", 0x05: "coolant", 0x2F: "fuel"}


@dataclass
class Snapshot:
    """One round of readings: the four basic values (None when no ECU reports them), the lines for the
    screen and the record for the run log."""
    values: dict[str, float | None] = field(default_factory=dict)
    lines: list[str] = field(default_factory=list)
    record: dict = field(default_factory=dict)


def _name(can_id: int) -> str:
    return f"{can_id:03X}" if can_id <= 0x7FF else f"{can_id:08X}"


def read_all(link, catalog, row, ch, table, profile) -> Snapshot:
    """The basic values, the row's PIDs and, inside the open TP2.0 channel `ch`, the row's measuring blocks."""
    snap = Snapshot()
    for pid in [*BASIC, *(p for p in row.pid_list() if p not in BASIC)]:
        answers = obd.read_pid(link, catalog, pid)
        if pid in BASIC:
            nums = [r.value for rs in answers.values() for r in rs if isinstance(r.value, (int, float))]
            snap.values[BASIC[pid]] = max(nums) if nums else None
        if not catalog.by_pid.get(pid):
            snap.lines.append(f"  PID {pid:02X}: not in the data file")
            continue
        if not answers:
            snap.lines.append(f"  PID {pid:02X} {catalog.by_pid[pid][0].name}: not reported")
        for ecu, readings in sorted(answers.items()):
            for r in readings:
                if r.text() == "not supported":       # the ECU flags this field as absent
                    continue
                snap.lines.append(f"  {_name(ecu)}  {r.definition.name:30} {r.text()}")
                snap.record[r.definition.name] = r.text()
    for group in row.block_list() if ch else ():
        try:
            fields = kwp.with_session(ch, lambda c: kwp.read_block(c, group))
        except kwp.KwpNegative as e:
            snap.lines.append(f"  block {group:03d}: refused: {e}")
            continue
        snap.lines.append(f"  block {group:03d}:" + ("" if fields else " (empty)"))
        for i, v in enumerate(table.decode_block(fields), 1):
            named = profile.block_field(ch.dest, group, i)
            snap.lines.append(f"    {i}  {v.text():24}" + (f" = {named.label()}" if named else ""))
            snap.record[f"block {group:03d}.{i}"] = v.text()
    return snap


def conditions(row, snap: Snapshot) -> list[tuple[str, bool | None]]:
    """Each checkable condition of the row: its text with the value now, and True, False, or None when no
    ECU reports the value (not met: an unknown is not a pass)."""
    v = snap.values
    out = []

    def add(text, value, ok, unit):
        now = "not reported" if value is None else f"now {round(value, 1):g}{unit}"
        out.append((f"{text} ({now})", None if value is None else ok(value)))

    if row.coolant_min_c is not None:
        add(f"coolant at least {row.coolant_min_c:g} °C", v.get("coolant"), lambda x: x >= row.coolant_min_c, " °C")
    if row.fuel_min_pct is not None:
        add(f"fuel at least {row.fuel_min_pct:g} %", v.get("fuel"), lambda x: x >= row.fuel_min_pct, " %")
    if row.engine_running:
        add("engine running", v.get("rpm"), lambda x: x > 0, " rpm")
    return out


def drive_target(row, snap: Snapshot) -> str:
    """For a driving row: the speed and rpm the procedure asks for, and whether they are met now."""
    parts, ok = [], True
    speed, rpm = snap.values.get("speed"), snap.values.get("rpm")
    if row.drive_speed_min_kmh is not None:
        parts.append(f"above {row.drive_speed_min_kmh:g} km/h")
        ok = ok and speed is not None and speed > row.drive_speed_min_kmh
    if row.drive_rpm_min is not None or row.drive_rpm_max is not None:
        lo, hi = row.drive_rpm_min or 0, row.drive_rpm_max or math.inf
        parts.append(f"{lo:g}-{hi:g} rpm" if hi != math.inf else f"above {lo:g} rpm")
        ok = ok and rpm is not None and lo <= rpm <= hi
    if not parts:
        return ""
    return f"  target: {', '.join(parts)}: " + ("IN BAND" if ok else "not now")


def capability(protocol: str, payloads: list[bytes]) -> str | None:
    """The capability whose list covers every change among `payloads` (start and stop together); `raw` when
    none does (ADR-0031); None when they are all reads. Inside TP2.0, UDS changes go only under `raw`."""
    proto = "kwp" if protocol == "kwp" else "uds"
    changes = [p for p in payloads if safety.describe(proto, p).startswith("CHANGE")]
    if not changes:
        return None
    if protocol != "uds-tp20":
        for name, cap in safety.WRITE_CAPABILITIES.items():
            grant = safety.Grant(name, "", math.inf)
            if not cap.any_request and all(safety._granted(grant, proto, p) for p in changes):
                return name
    return "raw"


def _pick(profile, name: str | None):
    if not profile.regens:
        raise Obd2ToolError(f"Profile {profile.slug} has no regeneration rows ([[regen]], ADR-0036).")
    if name:
        row = profile.regen(name)
        if row is None:
            raise Obd2ToolError(f"Profile {profile.slug} has no regeneration {name!r} (has: "
                                f"{', '.join(r.name for r in profile.regens)}).")
        return row
    if len(profile.regens) == 1:
        return profile.regens[0]
    print(f"Profile {profile.slug}: {len(profile.regens)} regeneration procedures; name one:")
    for r in profile.regens:
        print(f"  {r.summary()}  ({'verified' if r.verified else 'UNVERIFIED'})")
    return None


def _how_to_find(module, row) -> str:
    if module.protocol == "kwp-tp20":
        return (f"Try the documented steps by hand with `send --tp20 {module.address:02X} HEX...` under the `raw` "
                "approval: the VW/Audi KWP requests for security access, basic settings and adaptation are not "
                "known yet (status F17). Then put what worked in the row's `start` (and `stop`) with its source "
                "(status F33).")
    return (f"Capture a scan tool that does it: on the bus, with `bus record` through a CAN interface (`--can`) "
            f"while the tool starts the regeneration, then find its requests to {module.tx:X}. On a gateway car "
            "(the Ram) the gateway drops non-read requests at the OBD port: use the bypass cable. Then put the "
            "requests in the row's `start` (and `stop`) with their source (status F33).")


def _answer_text(protocol: str, answer: bytes | None) -> str:
    if answer is None:
        return "(no answer)"
    text = answer.hex(" ").upper() or "(empty)"
    if len(answer) >= 3 and answer[0] == 0x7F:
        names = kwp.KWP_NRC if protocol == "kwp" else uds.NRC_NAMES
        text += f"  refused: 0x{answer[2]:02X} {names.get(answer[2], 'unknown')}"
    return text


def _wait(seconds: float, ch) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        time.sleep(min(0.2, max(0.0, end - time.monotonic())))
        if ch:
            ch.keepalive()


def _live(s, row, ch, table, profile, keepalive, log=None) -> None:
    """Readings until Ctrl-C (or `--count` rounds); each round in the run log when there is one."""
    tty = sys.stdout.isatty()
    n = 0
    try:
        while s.args.count == 0 or n < s.args.count:
            if n:
                _wait(s.args.interval, ch)
            keepalive()
            snap = read_all(s.link, s.catalog, row, ch, table, profile)
            if tty:
                print("\033[H\033[J", end="")
            print(time.strftime("%H:%M:%S"), row.name, "(Ctrl-C to stop)")
            print("\n".join(snap.lines + [t for t in [drive_target(row, snap)] if t]))
            if log:
                log.write({"readings": snap.record})
            n += 1
    except KeyboardInterrupt:
        print("\nCtrl-C.")


def command(s) -> None:
    """`regen`: `s` is the cli Session."""
    a = s.args
    profile = a.profile
    if profile.slug == PRACTICE_PROFILE and not a.sim:
        raise Obd2ToolError(f"Profile {PRACTICE_PROFILE} is made up for the simulator: use it with --sim only.")
    row = _pick(profile, a.row)
    if row is None:
        return
    module = profile.module(row.module)
    tp20 = module.protocol == "kwp-tp20"
    protocol = ("uds-tp20" if row.protocol == "uds" else "kwp") if tp20 else "uds"
    target = None if tp20 else (Target(module.tx, module.rx) if module.rx is not None else Target.from_tx(module.tx))
    print(f"Regeneration {row.name} ({row.mode}) on {module.name}, {module.where()}  "
          f"({'verified' if row.verified else 'UNVERIFIED'}; source: {row.source})")
    print(f"  procedure: {row.procedure}")
    for label, text in (("duration", row.duration), ("also needed", row.conditions), ("notes", row.notes)):
        if text:
            print(f"  {label}: {text}")
    print(HOT)
    start, stop = row.start_requests(), row.stop_requests()
    table = blocks.load_table() if row.blocks else None
    with contextlib.ExitStack() as stack:
        ch = stack.enter_context(Tp20(s.link, module.address)) if tp20 and (row.blocks or start) else None
        keepalive = (lambda: uds.tester_present(s.link, target)) if target and start else (lambda: None)
        snap = read_all(s.link, s.catalog, row, ch, table, profile)
        print("Readings now:")
        print("\n".join(snap.lines) or "  (none)")
        conds = conditions(row, snap)
        if conds:
            print("Conditions:")
            for text, ok in conds:
                print(f"  {'ok  ' if ok else 'FAIL' if ok is False else '?   '}  {text}")
        if not start:
            print("The start request for this procedure is not known yet: nothing is sent. "
                  + _how_to_find(module, row))
            if a.watch or a.count:
                _live(s, row, ch, table, profile, keepalive)
            return
        cap_name = capability(protocol, start + stop)
        proto = "kwp" if protocol == "kwp" else "uds"
        print(f"Start ({'UDS inside TP2.0' if protocol == 'uds-tp20' else protocol.upper()}):")
        for p in start:
            print(f"  {p.hex(' ').upper():24} {safety.describe(proto, p)}")
        print("Stop, sent on Ctrl-C:" if stop else "Stop: no stop request in the row; the engine computer ends "
              "the regeneration by itself (how and when is not known here).")
        for p in stop:
            print(f"  {p.hex(' ').upper():24} {safety.describe(proto, p)}")
        print(f"Approval: {cap_name or 'none (every request is a read)'}")
        failed = [text for text, ok in conds if ok is not True]
        if a.dry_run:
            try:
                print(f"Vehicle: {writes.check_regen_vehicle(s.link, row.mode, a.parked)}.")
            except Obd2ToolError as e:
                print(f"Would be refused: {e}")
            if failed:
                print("Would be refused without --force: " + "; ".join(failed))
            print("Dry run: nothing was sent and no approval was asked.")
            return
        state = writes.check_regen_vehicle(s.link, row.mode, a.parked)
        print(f"Vehicle: {state}.")
        if failed and not a.force:
            raise Obd2ToolError("Not started, a condition is not met: " + "; ".join(failed)
                                + ". Nothing was sent. If this is meant, run it again with --force.")
        vehicle = approvals.vehicle_key(next(iter(sorted(obd.read_vin(s.link).values())), None))
        grant = None
        if cap_name:
            print(f"Lasting effect: {safety.WRITE_CAPABILITIES[cap_name].lasting}")
            grant = approvals.Approvals().require(cap_name, vehicle, hours=a.hours)
        log = writes.run_log(cap_name or "regen")
        try:
            log.write({"capability": cap_name, "vehicle": vehicle, "approval": grant.source if grant else None,
                       "regen": row.name, "mode": row.mode, "module": module.where(), "vehicle_state": state,
                       "conditions": [{"condition": t, "ok": ok} for t, ok in conds], "forced": bool(failed),
                       "start": [p.hex(" ").upper() for p in start], "stop": [p.hex(" ").upper() for p in stop]})
            if protocol == "uds":
                send = lambda p: s.link.uds(target, p, 2000, grant)
            elif protocol == "kwp":
                send = lambda p: ch.request(p, grant)
            else:
                send = lambda p: ch.request_uds(p, grant)
            for p in start:
                answer = send(p)
                print(f"> {p.hex(' ').upper()}\n< {_answer_text(proto, answer)}")
                log.write({"sent": p.hex(" ").upper(), "answer": _answer_text(proto, answer)})
                if answer is None or answer[:1] == b"\x7f":
                    raise Obd2ToolError(f"The module did not accept {p.hex(' ').upper()}; the regeneration was not "
                                        "started and nothing more was sent.")
            print("Started. Readings follow; Ctrl-C ends" + (" and sends the stop request." if stop else "."))
            try:
                _live(s, row, ch, table, profile, keepalive, log)
            finally:
                for p in stop:
                    answer = send(p)
                    print(f"> {p.hex(' ').upper()}\n< {_answer_text(proto, answer)}")
                    log.write({"sent": p.hex(" ").upper(), "answer": _answer_text(proto, answer), "stop": True})
                if not stop:
                    print("No stop request in the row: the regeneration was not stopped by the tool; the engine "
                          "computer ends it by itself.")
        except BaseException as e:
            log.write({"error": str(e) or type(e).__name__})
            raise
        finally:
            log.close()
            print(f"Run log: {log.path}", file=sys.stderr)


def add_parser(sub) -> None:
    from obd2tool.approvals import DEFAULT_HOURS
    r = sub.add_parser("regen", help="DPF regeneration as the vehicle profile's [[regen]] row says: conditions, "
                       "readings live, the start request if known (needs approval)")
    r.add_argument("row", nargs="?", metavar="ROW", help="the row's name (default: the profile's only row)")
    r.add_argument("--vehicle", metavar="NAME", required=True, help="the vehicle profile (see `profile list`)")
    r.add_argument("--watch", action="store_true", help="without a start request: keep refreshing the readings "
                   "until Ctrl-C")
    r.add_argument("--count", type=int, default=0, help="rounds of readings (default: until Ctrl-C)")
    r.add_argument("--interval", type=float, default=2.0, help="seconds between rounds (default 2)")
    r.add_argument("--dry-run", action="store_true", help="show the plan and the checks; send nothing, ask nothing")
    r.add_argument("--force", action="store_true", help="start although a condition is not met or not reported")
    r.add_argument("--parked", action="store_true", help="no ECU reports speed (bench): the owner says it is parked")
    r.add_argument("--hours", type=float, default=DEFAULT_HOURS, help="how long a new approval lasts (default 2)")
