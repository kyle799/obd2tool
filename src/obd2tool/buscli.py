"""The `bus` command (ADR-0029): record normal CAN traffic (receive only), study captures offline, decode
them with a definitions file, and check a remote start's conditions against one."""

import sys
import time
from pathlib import Path

from obd2tool import buscap, busmsg, dbc
from obd2tool.canbus import SimBus, SocketCanBus
from obd2tool.errors import Obd2ToolError
from obd2tool.logfile import data_dir


def add_parser(sub) -> None:
    p = sub.add_parser("bus", help="normal CAN traffic: record (receive only), summary, diff, decode, "
                       "start-check, import-dbc")
    a = p.add_subparsers(dest="action", required=True)
    rec = a.add_parser("record", help="write what the bus carries to a candump log; never sends (needs --can)")
    rec.add_argument("--seconds", type=float, default=10.0, help="how long (default 10)")
    rec.add_argument("--out", metavar="FILE", help="default: a new file under the data directory's captures/")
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


def _id(can_id: int) -> str:
    return f"{can_id:03X}" if can_id <= 0x7FF else f"{can_id:08X}"


def _mark(row) -> str:
    return "verified" if row.verified else "unverified"


def _record(args) -> int:
    if not args.can:
        raise Obd2ToolError("bus record needs --can INTERFACE (with --sim: --can sim).")
    if args.sim:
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
        print(f"message {_id(m.id)} {m.name} ({m.bus or 'bus unknown'}, {m.length} bytes{period})  [{_mark(m)}: {m.source}]")
        for s in m.signals:
            values = "  " + ", ".join(f"{r}={t}" for r, t in s.values) if s.values else ""
            print(f"    {s.name:24} bit {s.start}, {s.width} wide, {s.byte_order}{values} {s.unit}".rstrip())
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
    text, skipped = dbc.to_toml(dbc.read(args.file), vehicle, args.source, args.bus, tuple(args.note))
    Path(args.out).write_text(text, encoding="utf-8")
    d = busmsg.parse(text, args.out)
    print(f"{len(d.messages)} messages, {sum(len(m.signals) for m in d.messages)} signals written to {args.out}; "
          f"{len(skipped)} skipped (listed in its header)")
    return 0


def command(args) -> int:
    actions = {"record": _record, "summary": _summary, "diff": _diff, "decode": _decode,
               "start-check": _start_check, "defs": _defs, "check": _check, "import-dbc": _import_dbc}
    try:
        return actions[args.action](args)
    except (Obd2ToolError, OSError, ValueError) as e:
        print(f"obd2tool: {e}", file=sys.stderr)
        return 2
