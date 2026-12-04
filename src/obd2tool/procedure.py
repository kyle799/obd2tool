"""Stationary maintenance procedures (ADR-0040): `procedure --vehicle NAME [ROW]`.

A vehicle profile's `[[procedure]]` row names the module, what the procedure is for (`kind`: a parking brake
service position, an ABS bleed, ...), the documented procedure with its source, the conditions, and its
steps: each a description and, once known, its request(s), a wait after it, and whether the owner presses
Enter before it. Without any request the command shows the procedure and the steps and says how to find
the requests; nothing is sent. With requests: every step is shown first, the vehicle must be parked
(engine off unless `--idle`), the approval is the capability whose list covers every change among the
requests (`raw` when none does, ADR-0031), and the steps run in order, each logged; a refused request
stops the procedure, and the steps after it are not run.
"""

import contextlib
import sys
import time

from obd2tool import approvals, obd, regen, safety, uds, writes
from obd2tool.errors import Obd2ToolError
from obd2tool.link import Target
from obd2tool.tp20 import Tp20


def _pick(profile, name: str | None):
    if not profile.procedures:
        raise Obd2ToolError(f"Profile {profile.slug} has no maintenance procedures ([[procedure]], ADR-0040).")
    if name:
        row = profile.procedure(name)
        if row is None:
            raise Obd2ToolError(f"Profile {profile.slug} has no procedure {name!r} (has: "
                                f"{', '.join(r.name for r in profile.procedures)}).")
        return row
    if len(profile.procedures) == 1:
        return profile.procedures[0]
    print(f"Profile {profile.slug}: {len(profile.procedures)} procedures; name one:")
    for r in profile.procedures:
        print(f"  {r.summary()}  ({'verified' if r.verified else 'UNVERIFIED'})")
    return None


def how_to_find(module) -> str:
    if module.protocol == "kwp-tp20":
        return (f"The documented steps are a VW/Audi tool's basic settings or output tests; their KWP2000 requests "
                f"are not known (status F17). Try them by hand with `send --tp20 {module.address:02X} HEX...` under "
                "the `raw` approval, or record a tool doing them with `bus record` through a CAN interface "
                "(`--can`). Then put the requests in the row's steps with their source (status F34).")
    return (f"Record a scan tool running it: `bus record` through a CAN interface (`--can`) while the tool runs "
            f"the procedure, then find its requests to {module.tx:X}. On a gateway car (the Ram) the gateway "
            "drops non-read requests at the OBD port: use the bypass cable. Then put the requests in the row's "
            "steps with their source (status F34).")


def _wait(seconds: float, keepalive) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        time.sleep(min(1.0, max(0.0, end - time.monotonic())))
        keepalive()


def command(s) -> None:
    """`procedure`: `s` is the cli Session."""
    a = s.args
    profile = a.profile
    if profile.slug == regen.PRACTICE_PROFILE and not a.sim:
        raise Obd2ToolError(f"Profile {regen.PRACTICE_PROFILE} is made up for the simulator: use it with --sim only.")
    row = _pick(profile, a.row)
    if row is None:
        return
    module = profile.module(row.module)
    tp20 = module.protocol == "kwp-tp20"
    protocol = ("uds-tp20" if row.protocol == "uds" else "kwp") if tp20 else "uds"
    proto = "kwp" if protocol == "kwp" else "uds"
    print(f"Procedure {row.name} ({row.kind}) on {module.name}, {module.where()}  "
          f"({'verified' if row.verified else 'UNVERIFIED'}; source: {row.source})")
    print(f"  procedure: {row.procedure}")
    for label, text in (("conditions", row.conditions), ("duration", row.duration), ("notes", row.notes)):
        if text:
            print(f"  {label}: {text}")
    print("Steps:" if row.steps else "Steps: none in the row")
    for i, step in enumerate(row.steps, 1):
        print(f"  {i}. {'[Enter first] ' if step.pause else ''}{step.description}"
              + (f"  (then wait {step.wait_s:g} s)" if step.wait_s and step.request else ""))
        for p in step.requests():
            print(f"       {p.hex(' ').upper():24} {safety.describe(proto, p)}")
    requests = row.requests()
    if not requests:
        print("No request is known for this procedure: nothing is sent. " + how_to_find(module))
        return
    cap_name = regen.capability(protocol, requests)
    print(f"Approval: {cap_name or 'none (every request is a read)'}")
    if a.dry_run:
        try:
            print(f"Vehicle: {writes.check_parked(s.link, allow_idle=a.idle, assume_parked=a.parked)}.")
        except Obd2ToolError as e:
            print(f"Would be refused: {e}")
        print("Dry run: nothing was sent and no approval was asked.")
        return
    state = writes.check_parked(s.link, allow_idle=a.idle, assume_parked=a.parked)
    print(f"Vehicle: {state}.")
    vehicle = approvals.vehicle_key(next(iter(sorted(obd.read_vin(s.link).values())), None))
    grant = None
    if cap_name:
        print(f"Lasting effect: {safety.WRITE_CAPABILITIES[cap_name].lasting}")
        grant = approvals.Approvals().require(cap_name, vehicle, hours=a.hours)
    target = None if tp20 else (Target(module.tx, module.rx) if module.rx is not None else Target.from_tx(module.tx))
    log = writes.run_log(cap_name or "procedure")
    step_no = 0
    try:
        log.write({"capability": cap_name, "vehicle": vehicle, "approval": grant.source if grant else None,
                   "procedure": row.name, "kind": row.kind, "module": module.where(), "vehicle_state": state,
                   "steps": [{"description": st.description, "request": st.request} for st in row.steps]})
        with contextlib.ExitStack() as stack:
            ch = stack.enter_context(Tp20(s.link, module.address)) if tp20 else None
            if protocol == "uds":
                send = lambda p: s.link.uds(target, p, 2000, grant)
                keepalive = lambda: uds.tester_present(s.link, target)
            elif protocol == "kwp":
                send, keepalive = (lambda p: ch.request(p, grant)), ch.keepalive
            else:
                send, keepalive = (lambda p: ch.request_uds(p, grant)), ch.keepalive
            for step_no, step in enumerate(row.steps, 1):
                if step.pause:
                    input(f"Step {step_no}: {step.description}. Press Enter to go on (Ctrl-C stops here) ")
                print(f"Step {step_no}: {step.description}")
                payloads = step.requests()
                if payloads:      # the vehicle check again before anything is sent: a pause may have been long
                    writes.check_parked(s.link, allow_idle=a.idle, assume_parked=a.parked)
                for p in payloads:
                    answer = send(p)
                    text = regen._answer_text(proto, answer)
                    print(f"> {p.hex(' ').upper()}\n< {text}")
                    log.write({"step": step_no, "sent": p.hex(" ").upper(), "answer": text})
                    if answer is None or answer[:1] == b"\x7f":
                        raise Obd2ToolError(f"Step {step_no}: the module did not accept {p.hex(' ').upper()}; "
                                            "the steps after it were not run.")
                if not payloads:
                    log.write({"step": step_no, "sent": None})
                if step.wait_s:
                    _wait(step.wait_s, keepalive)
        print(f"Done: {len(row.steps)} step(s).")
        log.write({"done": True})
    except KeyboardInterrupt:
        print(f"\nCtrl-C: stopped at step {step_no}; the steps after it were not run.")
        log.write({"stopped": step_no})
        raise
    except BaseException as e:
        log.write({"error": str(e) or type(e).__name__})
        raise
    finally:
        log.close()
        print(f"Run log: {log.path}", file=sys.stderr)


def add_parser(sub) -> None:
    from obd2tool.approvals import DEFAULT_HOURS
    r = sub.add_parser("procedure", help="a stationary maintenance procedure as the vehicle profile's [[procedure]] "
                       "row says (parking brake service, ABS bleed): its steps, sent if known (needs approval)")
    r.add_argument("row", nargs="?", metavar="ROW", help="the row's name (default: the profile's only row)")
    r.add_argument("--vehicle", metavar="NAME", required=True, help="the vehicle profile (see `profile list`)")
    r.add_argument("--dry-run", action="store_true", help="show the steps and the checks; send nothing, ask nothing")
    r.add_argument("--idle", action="store_true", help="allow the engine to be running (it must still be parked)")
    r.add_argument("--parked", action="store_true", help="no ECU reports speed (bench): the owner says it is parked")
    r.add_argument("--hours", type=float, default=DEFAULT_HOURS, help="how long a new approval lasts (default 2)")
