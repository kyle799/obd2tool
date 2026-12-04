"""The `bus` command (ADR-0029): record normal CAN traffic (receive only), study captures offline, decode
them with a definitions file, and check a remote start's conditions against one."""

import sys
import time
from pathlib import Path

from obd2tool import buscap, busdeps, busmsg, dbc
from obd2tool.canbus import SimBus, SocketCanBus
from obd2tool.errors import Obd2ToolError
from obd2tool.logfile import data_dir


def add_parser(sub) -> None:
    p = sub.add_parser("bus", help="normal CAN traffic: record (receive only), summary, diff, decode, "
                       "start-check, deps, import-dbc")
    a = p.add_subparsers(dest="action", required=True)
    rec = a.add_parser("record", help="write what the bus carries to a candump log; never sends (needs --can)")
    rec.add_argument("--seconds", type=float, default=10.0, help="how long (default 10)")
    rec.add_argument("--elm", action="store_true", help="record through the ELM327 adapter's monitor mode "
                     "(silent, ATCSM1 ATMA) instead of a CAN interface; drops frames on a busy bus (ADR-0048)")
    rec.add_argument("--out", metavar="FILE", help="default: a new file under the data directory's captures/")
    rec.add_argument("--sim-model", choices=("practice", "swap"), default="practice",
                     help="with --sim: the made-up body controller (practice) or the made-up engine swap (swap, "
                     "ADR-0046)")
    rec.add_argument("--sim-missing", default="", metavar="MOD1,MOD2",
                     help="with --sim-model swap: modules left out of the made-up bus")
    rec.add_argument("--cycles", type=int, default=10, help="with --sim-model swap: cycles to simulate (default 10)")
    a.add_parser("summary", help="per id: count, period, length, which bits ever change").add_argument("file")
    d = a.add_parser("diff", help="what a second capture has that the first has not (ids, byte values, bits)")
    d.add_argument("before")
    d.add_argument("after")
    dec = a.add_parser("decode", help="signal values of a capture, from a definitions file")
    dec.add_argument("file")
    dec.add_argument("--defs", required=True, metavar="NAME|FILE", help="packaged name or a path to a .toml")
    dec.add_argument("--all", action="store_true", help="every frame (default: the last value of each signal)")
    sc = a.add_parser("start-check", help="a remote start's conditions against the last values in a capture; "
                      "exit 0 only if every one holds")
    sc.add_argument("file")
    sc.add_argument("--defs", required=True, metavar="NAME|FILE")
    dp = a.add_parser("deps", help="which module sends what and who reads it (ADR-0046): with --module, what it "
                      "sends and receives; with --missing, what it loses without those modules")
    dp.add_argument("defs", metavar="NAME|FILE", help="packaged name or a path to a .toml")
    dp.add_argument("--module", help="the module (as the file names it, e.g. Motor); default: list the modules")
    dp.add_argument("--missing", default="", metavar="MOD1,MOD2", help="modules that will not be there")
    df = a.add_parser("defs", help="list the packaged definitions files, or show one with every row's source")
    df.add_argument("name", nargs="?")
    a.add_parser("check", help="validate every packaged definitions file; exit 1 if one is not valid")
    imp = a.add_parser("import-dbc", help="messages and signals of a DBC file into a definitions file, every row "
                       "unverified (ADR-0037)")
    imp.add_argument("file", help="the .dbc file")
    imp.add_argument("--source", required=True, help="where the file is from, written on every row "
                     "(e.g. opendbc@COMMIT opendbc/dbc/vw_pq.dbc)")
    imp.add_argument("--out", required=True, metavar="FILE", help="the .toml to write")
    imp.add_argument("--vehicle", help="the file's vehicle name (default: the --out file name)")
    imp.add_argument("--bus", default="", help="the `bus` of every message (default: none)")
    imp.add_argument("--note", action="append", default=[], help="a header comment line (repeat for more)")
    imp.add_argument("--sender-rules", metavar="FILE", help="message-name rules for messages whose DBC sender is "
                     "XXX; such senders are written as inferred (ADR-0046)")


def _id(can_id: int) -> str:
    return f"{can_id:03X}" if can_id <= 0x7FF else f"{can_id:08X}"


def _mark(row) -> str:
    return "verified" if row.verified else "unverified"


def _record_elm(args) -> int:
    from obd2tool.cli import Session      # the adapter is opened as every other command opens it
    if args.can:
        raise Obd2ToolError("bus record: --elm is the ELM327 adapter; --can is a CAN interface. Pick one.")
    session = Session(args)
    if args.sim:      # made up: the practice body controller's frames on the practice car's bus
        body = busmsg.SimBody(busmsg.load("sim-practice"), {"doors_closed": "yes"})
        session.link.t.traffic = [(f.can_id, f.data) for _ in range(5) for f in body.frames()]
    path = args.out or str(data_dir() / "captures" / f"{time.strftime('%Y-%m-%dT%H%M%S')}-elm.log")
    if not args.out:
        (data_dir() / "captures").mkdir(parents=True, exist_ok=True)
    try:
        with open(path, "w", encoding="utf-8") as out:
            n, stops = buscap.record_elm(session.link, args.seconds, out)
    finally:
        session.close()
    print(f"{n} frames from the adapter's monitor mode written to {path}", file=sys.stderr)
    if stops:
        print(f"The adapter's buffer overflowed {stops} time(s): frames were lost then; ids and values are "
              "still there, but periods from this file are not exact.", file=sys.stderr)
    print("A capture can hold the VIN and more: keep it out of the repo.", file=sys.stderr)
    return 0


def _record(args) -> int:
    if args.elm:
        return _record_elm(args)
    if not args.can:
        raise Obd2ToolError("bus record needs --can INTERFACE (with --sim: --can sim), or --elm for the adapter.")
    if args.sim and args.sim_model == "swap":
        missing = [m for m in args.sim_missing.split(",") if m]
        frames, engine = busdeps.swap_traffic(busmsg.load(busdeps.SWAP_DEFS), busdeps.SWAP_ENGINE, args.cycles, missing)
        bus = SimBus(nodes=[engine], traffic=frames)
        print(f"Made-up engine swap: {', '.join(missing) or 'no module'} left out; the made-up engine's faults: "
              f"{', '.join(engine.faults) or 'none'}", file=sys.stderr)
    elif args.sim:
        body = busmsg.SimBody(busmsg.load("sim-practice"), {"doors_closed": "yes"})
        bus = SimBus(traffic=[f for _ in range(5) for f in body.frames()])
    else:
        bus = SocketCanBus(args.can, listen_only=True)
    path = args.out or str(data_dir() / "captures" / f"{time.strftime('%Y-%m-%dT%H%M%S')}-{bus.name}.log")
    if not args.out:
        (data_dir() / "captures").mkdir(parents=True, exist_ok=True)
    try:
        with open(path, "w", encoding="utf-8") as out:
            n = buscap.record(bus, args.seconds, out)
    finally:
        bus.close()
    print(f"{n} frames from {bus.name} written to {path}", file=sys.stderr)
    print("A capture can hold the VIN and more: keep it out of the repo.", file=sys.stderr)
    return 0


def _summary(args) -> int:
    stats = buscap.summarize(buscap.load(args.file))
    print(f"{'id':>8}  {'count':>6}  {'period':>9}  len  bits that changed, per byte")
    for s in stats.values():
        period = "-" if s.period_ms is None else f"{s.period_ms:.1f} ms"
        print(f"{_id(s.can_id):>8}  {s.count:>6}  {period:>9}  {'/'.join(map(str, sorted(s.lengths))):>3}  {s.changing()}")
    print(f"{len(stats)} ids, {sum(s.count for s in stats.values())} frames")
    return 0


def _diff(args) -> int:
    changes = buscap.diff(buscap.load(args.before), buscap.load(args.after))
    for d in changes:
        if d.kind != "changed":
            print(f"{_id(d.can_id):>8}  {'only in the second capture' if d.kind == 'new' else 'only in the first capture'}")
            continue
        for pos, values in d.new_values:
            print(f"{_id(d.can_id):>8}  byte {pos}: new values {' '.join(f'{v:02X}' for v in values)}")
        for pos, mask in d.new_bits:
            print(f"{_id(d.can_id):>8}  byte {pos}: bits {mask:02X} started to change")
    if not changes:
        print("Nothing in the second capture that the first does not have.")
    return 0


def _show(value) -> str:
    return f"{value:g}" if isinstance(value, float) else str(value)


def _decode(args) -> int:
    defs, frames = busmsg.load(args.defs), buscap.load(args.file)
    units = {s.name: s.unit for m in defs.messages for s in m.signals}
    if args.all:
        for f in frames:
            for name, value in defs.decode(f.can_id, f.data).items():
                print(f"{f.t:.6f}  {_id(f.can_id)}  {name:24} {_show(value)} {units[name]}".rstrip())
        return 0
    latest = defs.latest(frames)
    for m in defs.messages:
        for s in m.signals:
            if s.name in latest:
                print(f"{_id(m.id)}  {s.name:24} {_show(latest[s.name])} {s.unit}".rstrip())
    unknown = sorted({f.can_id for f in frames} - set(defs.by_id))
    print(f"{len(latest)} signals from {defs.vehicle}; {len(unknown)} ids in the capture have no definition")
    return 0


def _start_check(args) -> int:
    defs = busmsg.load(args.defs)
    values = defs.latest(buscap.load(args.file))
    checks = defs.start_check(values)
    if not checks:
        print(f"{defs.vehicle} has no start conditions defined: not ready.")
        return 1
    for cond, value, ok in checks:
        seen = "(not in the capture)" if value is None else _show(value)
        print(f"  {'ok  ' if ok else 'FAIL'} {cond.signal:20} wanted {cond.wanted():14} got {seen}  [{_mark(cond)}]")
    ready = defs.start_ready(values)
    unverified = sum(1 for c, _, _ in checks if not c.verified)
    print("READY: every condition holds." if ready else "NOT READY.")
    if unverified:
        print(f"{unverified} of {len(checks)} conditions are unverified: this check proves nothing about the car yet.")
    return 0 if ready else 1


def _period(m) -> str:
    return f"every {m.period_ms} ms" if m.period_ms else "cycle not given"


def _sender(name: str, inputs) -> str:
    if name == busdeps.UNKNOWN:
        return "no sender named"
    inferred = any(i.message.sender_inferred for i in inputs)
    return f"{name}{' (sender inferred from the message names)' if inferred else ''}"


def _inputs(groups: dict, signals: bool) -> None:
    for sender in sorted(groups, key=lambda s: (s == busdeps.UNKNOWN, s)):
        print(f"  from {_sender(sender, groups[sender])}:")
        for i in groups[sender]:
            m = i.message
            names = ": " + ", ".join(n.split(".", 1)[-1] for n in i.signals) if signals else ""
            print(f"    {_id(m.id)} {m.name} ({_period(m)}){names}")


def _count(groups: dict) -> int:
    return sum(len(v) for v in groups.values())


def _deps(args) -> int:
    defs = busmsg.load(args.defs)
    mods = busdeps.modules(defs)
    if not mods:
        print(f"{defs.vehicle} names no senders or receivers.")
        return 1
    if not args.module:
        print(f"{'module':28} sends  inferred  reads")
        for name, r in mods.items():
            print(f"{name:28} {r['sends']:>5}  {r['inferred']:>8}  {r['reads']:>5}")
        unknown = sum(1 for m in defs.messages if not m.sender)
        print(f"{len(mods)} modules; {unknown} of {len(defs.messages)} messages name no sender")
        return 0
    missing = [m for m in args.missing.split(",") if m]
    for name in [args.module] + missing:
        if name not in mods:
            raise busmsg.BadDefinition(f"{defs.vehicle} has no module {name!r} (has: {', '.join(mods)})")
    d = busdeps.deps(defs, args.module)
    print(f"{defs.vehicle}, module {args.module} ({defs.source})")
    if missing:
        receives, possible = d.lost(missing)
        print(f"Without {', '.join(missing)}, {args.module} loses:")
        print(f"Inputs the file says {args.module} reads ({_count(receives)} messages):")
        _inputs(receives, True)
        print(f"Messages nobody is named as reading, so {args.module} might ({_count(possible)} messages):")
        _inputs(possible, False)
        return 0
    print(f"Sends ({len(d.sends)} messages):")
    for m in d.sends:
        to = ", ".join(m.receivers()) or "no receivers named"
        print(f"    {_id(m.id)} {m.name} ({_period(m)}) to {to}{'  [sender inferred]' if m.sender_inferred else ''}")
    print(f"Receives, the file naming {args.module} as a reader ({_count(d.receives)} messages):")
    _inputs(d.receives, True)
    print(f"Might receive: messages from other modules nobody is named as reading ({_count(d.possible)} messages):")
    _inputs(d.possible, False)
    unverified = sum(1 for m in defs.messages if not m.verified)
    if unverified:
        print(f"{unverified} of {len(defs.messages)} messages in {defs.vehicle} are unverified.")
    return 0


def _defs(args) -> int:
    if not args.name:
        for name in busmsg.names():
            d = busmsg.load(name)
            print(f"{name:24} {len(d.messages)} messages, {len(d.commands)} commands, "
                  f"{len(d.start_conditions)} start conditions  ({d.source})")
        return 0
    d = busmsg.load(args.name)
    print(f"{d.vehicle}: {d.source}")
    for m in d.messages:
        period = f", every {m.period_ms} ms" if m.period_ms else ""
        sender = f", from {m.sender}{' (inferred)' if m.sender_inferred else ''}" if m.sender else ""
        print(f"message {_id(m.id)} {m.name} ({m.bus or 'bus unknown'}, {m.length} bytes{period}{sender})  "
              f"[{_mark(m)}: {m.source}]")
        for s in m.signals:
            values = "  " + ", ".join(f"{r}={t}" for r, t in s.values) if s.values else ""
            to = f"  to {', '.join(s.receivers)}" if s.receivers else ""
            print(f"    {s.name:24} bit {s.start}, {s.width} wide, {s.byte_order}{values} {s.unit}{to}".rstrip())
    for c in d.commands:
        sets = ", ".join(f"{k} -> {v}" for k, v in c.sets)
        print(f"command {c.name} ({c.feature}): {_id(c.id)}#{c.data.hex().upper()}  expects {sets or '-'}  "
              f"[{_mark(c)}: {c.source}]")
    for c in d.start_conditions:
        print(f"start condition: {c.signal} {c.wanted()}  [{_mark(c)}: {c.source}]")
    return 0


def _check(_args) -> int:
    bad = 0
    for name in busmsg.names():
        try:
            busmsg.load(name)
            print(f"ok    {name}")
        except Obd2ToolError as e:
            bad += 1
            print(f"BAD   {e}")
    return 1 if bad else 0


def _import_dbc(args) -> int:
    vehicle = args.vehicle or Path(args.out).stem
    rules = dbc.load_sender_rules(args.sender_rules) if args.sender_rules else None
    text, skipped = dbc.to_toml(dbc.read(args.file), vehicle, args.source, args.bus, tuple(args.note), rules)
    Path(args.out).write_text(text, encoding="utf-8")
    d = busmsg.parse(text, args.out)
    print(f"{len(d.messages)} messages, {sum(len(m.signals) for m in d.messages)} signals written to {args.out}; "
          f"{len(skipped)} skipped (listed in its header)")
    return 0


def command(args) -> int:
    actions = {"record": _record, "summary": _summary, "diff": _diff, "decode": _decode,
               "start-check": _start_check, "deps": _deps, "defs": _defs, "check": _check, "import-dbc": _import_dbc}
    try:
        return actions[args.action](args)
    except (Obd2ToolError, OSError, ValueError) as e:
        print(f"obd2tool: {e}", file=sys.stderr)
        return 2
