"""Module configuration backup and restore (ADR-0034).

- `backup --tx ID`: a UDS module's identifiers, raw: the ISO 14229-1 identification range F180-F19F, any
  range given with `--dids`, and every identifier the vehicle profile lists for the module.
- `backup --tp20 ADDR`: a VW/Audi TP2.0 module. KWP2000: the `1A 9B` identification (it carries the short
  coding), `1A 9A` and the supported-functions answer, raw. A module that refuses KWP with
  serviceNotSupported is read as UDS inside the channel (ADR-0025), like `--tx`.
- `backup compare A B` (offline): identifiers that changed, appeared or disappeared.
- `restore FILE` (cli.cmd_restore): a UDS module's differing identifiers written back one by one under
  the `coding` approval, through `writes.write_did` (ADR-0014).

Reads go through the read allowlists only (sweep.py's pacing, ADR-0021); nothing here takes a grant except
the restore's writes. A backup can hold the VIN (F190): it stays under `$OBD2TOOL_DATA_DIR/backups/`,
outside the repo, and the screen never shows it. Nothing here is verified on a car.
"""

import json
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from obd2tool import kwp, obd, safety, snapshots, sweep, uds
from obd2tool.errors import LinkError, Obd2ToolError
from obd2tool.link import ObdLink, Target
from obd2tool.logfile import data_dir
from obd2tool.tp20 import Tp20, UdsOverTp20

KIND = "module-backup"
UDS, TP20_KWP, TP20_UDS = "uds", "kwp2000-tp20", "uds-in-tp20"       # a backup's `protocol`
IDENTIFICATION = range(0xF180, 0xF1A0)   # ISO 14229-1: identification, always read
# The module's identity for `restore`: part, hardware and software numbers (not the serial number: a
# replacement module of the same part is what a restore is for).
IDENTITY_DIDS = {0xF187: "spare_part_number", 0xF188: "software_number", 0xF189: "software_version",
                 0xF191: "hardware_number"}
KWP_IDENTITY = ("part_number", "component")
# KWP2000 reads kept raw: each is on the read list (safety.KWP_READ_SERVICES, KWP_READ_REQUESTS).
KWP_READS = (("1A 9B", "identification; holds the short coding (layout: docs/status.md, KWP2000 research)"),
             ("1A 9A", "long coding, per one source; layout not known"),
             ("31 B8 00 00", "supported functions (ADR-0016)"))
NOT_SHOWN = sweep.NOT_SHOWN


# -- numbers as compact ranges ------------------------------------------------------------------------

def ranges(numbers) -> str:
    """[0xF180, 0xF181, 0xF187] -> "F180-F181,F187"."""
    out, run = [], []
    for n in sorted(set(numbers)):
        if run and n == run[-1] + 1:
            run.append(n)
            continue
        if run:
            out.append(f"{run[0]:04X}" + (f"-{run[-1]:04X}" if len(run) > 1 else ""))
        run = [n]
    if run:
        out.append(f"{run[0]:04X}" + (f"-{run[-1]:04X}" if len(run) > 1 else ""))
    return ",".join(out)


def parse_ranges(text: str | None) -> set[int]:
    out = set()
    for part in filter(None, (text or "").split(",")):
        lo, _, hi = part.partition("-")
        out.update(range(int(lo, 16), int(hi or lo, 16) + 1))
    return out


# -- reading ------------------------------------------------------------------------------------------

def _read_identifiers(link, target, wanted: dict[int, list[str]], names: dict[int, str], delay_s: float,
                      keepalive, progress=None) -> dict:
    """Read each identifier of `wanted` (identifier -> why it is read). Answers are kept raw; refusals
    with their negative response code, except requestOutOfRange (the module does not have it), kept as
    ranges. Stops like a sweep: Ctrl-C, `sweep.MAX_LINK_ERRORS` link errors in a row, or a module that
    went quiet (ADR-0021). What was read so far is returned, with `stopped` saying why."""
    iso = {d.did: d for d in uds.load_dids()}
    got = {"identifiers": [], "refused": [], "link_errors": [], "stopped": None}
    tried, absent, silent_ids = [], [], []
    streak = silent = 0
    dids = sorted(wanted)
    try:
        for n, did in enumerate(dids, 1):
            try:
                if n > 1:
                    sweep._wait(delay_s, keepalive)
                value = uds.read_did(link, target, did)
            except uds.NegativeResponse as e:
                streak = silent = 0
                if e.code == 0x31:
                    absent.append(did)
                else:
                    got["refused"].append({"did": f"{did:04X}", "name": names.get(did), "nrc": e.code,
                                           "refused": str(e), "from": wanted[did]})
            except LinkError as e:
                got["link_errors"].append({"at": f"{did:04X}", "error": str(e)})
                streak += 1
                if streak >= sweep.MAX_LINK_ERRORS:
                    raise sweep._Stop(f"{sweep.MAX_LINK_ERRORS} link errors in a row, the last at {did:04X}: {e}") from None
            else:
                streak = 0
                if value is None:
                    silent_ids.append(did)
                    silent += 1
                else:
                    silent = 0
                    d = iso.get(did)
                    got["identifiers"].append({"did": f"{did:04X}", "name": names.get(did), "hex": value.hex(" ").upper(),
                                               "text": uds.text(value), "vin": bool(d and d.vin), "from": wanted[did]})
            tried.append(did)
            if silent >= sweep.MAX_SILENT:
                try:
                    alive = uds.tester_present(link, target)
                except LinkError:
                    alive = False
                if not alive:
                    raise sweep._Stop(f"the module does not answer (nothing for {silent} requests, the last {did:04X})")
                silent = 0
            if progress:
                progress(n, len(dids), len(got["identifiers"]))
    except sweep._Stop as e:
        got["stopped"] = str(e)
    except KeyboardInterrupt:
        got["stopped"] = "interrupted"
    got.update(tried=ranges(tried), not_present=ranges(absent), no_answer=ranges(silent_ids))
    return got


def wanted_identifiers(extra: list[range], profile_dids: dict[int, str]) -> dict[int, list[str]]:
    """Identifier -> why it is read: "identification", "range", "profile"."""
    wanted: dict[int, list[str]] = {}
    for did in IDENTIFICATION:
        wanted.setdefault(did, []).append("identification")
    for r in extra:
        for did in r:
            wanted.setdefault(did, []).append("range")
    for did in profile_dids:
        wanted.setdefault(did, []).append("profile")
    return wanted


def _names(profile_dids: dict[int, str]) -> dict[int, str]:
    return {**{d.did: d.name for d in uds.load_dids()}, **profile_dids}


def _new(target: str, protocol: str, delay_s: float) -> dict:
    return {"kind": KIND, "version": 1, "taken": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "target": target,
            "protocol": protocol, "delay_ms": round(delay_s * 1000, 3)}


def backup_uds(link: ObdLink, target: Target, extra: list[range], profile_dids: dict[int, str],
               extended: bool = False, delay_s: float = sweep.DEFAULT_DELAY_MS / 1000, progress=None) -> dict:
    """One UDS module's identifiers (see `wanted_identifiers`). `extended` sends `10 03` first and keeps
    it alive with TesterPresent, as `sweep --extended` does (ADR-0010)."""
    doc = _new(str(target), UDS, delay_s)
    doc.update(tx=f"{target.tx:X}", rx=f"{target.rx:X}", extended=extended)
    last = [time.monotonic()]

    def keepalive() -> None:
        if extended and time.monotonic() - last[0] > sweep.TESTER_PRESENT_S:
            last[0] = time.monotonic()
            uds.tester_present(link, target)

    if extended:
        uds.extended_session(link, target)
    doc.update(_read_identifiers(link, target, wanted_identifiers(extra, profile_dids), _names(profile_dids),
                                 delay_s, keepalive, progress))
    return doc


def backup_tp20(link: ObdLink, address: int, extra: list[range], profile_dids: dict[int, str],
                delay_s: float = sweep.DEFAULT_DELAY_MS / 1000, progress=None) -> dict:
    """One VW/Audi TP2.0 module. KWP2000: each of `KWP_READS`, raw, after `10 89` if the module refuses
    without a session (once per channel, as `sweep` does). A module that refuses `1A 9B` with
    serviceNotSupported speaks UDS inside the channel (ADR-0025): its identifiers are read as for `--tx`."""
    doc = _new(f"tp20 {address:02X}", TP20_KWP, delay_s)
    doc["address"] = f"{address:02X}"
    with Tp20(link, address) as ch:
        session = [False]

        def read(request: bytes) -> bytes:
            try:
                return kwp.read_raw(ch, request)
            except kwp.KwpNegative as refusal:
                if session[0] or refusal.code == 0x11:
                    raise
                session[0] = True
                try:
                    kwp.start_session(ch)
                except kwp.KwpNegative:
                    raise refusal from None
                return kwp.read_raw(ch, request)

        reads = {}
        for n, (request, what) in enumerate(KWP_READS):
            if n:
                sweep._wait(delay_s, ch.keepalive)
            try:
                data = read(bytes.fromhex(request))
            except kwp.KwpNegative as e:
                if request == "1A 9B" and e.code == 0x11:     # no KWP: UDS inside TP2.0 (ADR-0025)
                    doc["protocol"] = TP20_UDS
                    doc.update(_read_identifiers(UdsOverTp20(ch), None, wanted_identifiers(extra, profile_dids),
                                                 _names(profile_dids), delay_s, ch.keepalive, progress))
                    return doc
                reads[request] = {"what": what, "nrc": e.code, "refused": str(e)}
                continue
            reads[request] = {"what": what, "hex": data.hex(" ").upper()}
        doc["kwp"] = reads
        ident = reads["1A 9B"]
        doc["identification"] = kwp.parse_identification(bytes.fromhex(ident["hex"])) if "hex" in ident else None
        doc["stopped"] = None
    return doc


def mark_vins(doc: dict, vins: set[str]) -> None:
    """Flag what holds a VIN, so that neither this run, `compare` nor `restore` prints it: identifiers
    the data file flags, values that contain the VIN the car reported, values shaped like one."""
    is_vin = lambda text: snapshots.looks_like_vin(text) or any(v in text for v in vins if v)
    for e in doc.get("identifiers", []):
        e["vin"] = e["vin"] or is_vin(e["text"])
    ident = doc.get("identification") or {}
    doc["vin_fields"] = [k for k, v in ident.items() if isinstance(v, str) and is_vin(v)]


def identity(doc: dict) -> dict[str, str]:
    """Part, hardware and software numbers in a backup."""
    if doc.get("protocol") == TP20_KWP:
        ident = doc.get("identification") or {}
        return {k: ident[k] for k in KWP_IDENTITY if ident.get(k)}
    return {IDENTITY_DIDS[int(e["did"], 16)]: e["text"] for e in doc.get("identifiers", [])
            if int(e["did"], 16) in IDENTITY_DIDS}


def describe(doc: dict) -> list[str]:
    """The summary for the screen, after `mark_vins`."""
    t, out = doc["target"], []
    if doc["protocol"] == TP20_KWP:
        out.append(f"{t}: KWP2000")
        for request, r in doc["kwp"].items():
            out.append(f"  {request:12} " + (f"refused: {r['refused']}" if "refused" in r else r["hex"]))
        for k, v in (doc.get("identification") or {}).items():
            out.append(f"  {k:24} {NOT_SHOWN if k in doc['vin_fields'] else v}")
        return out
    out.append(f"{t}" + (" (UDS inside TP2.0)" if doc["protocol"] == TP20_UDS else "") + f": tried {doc['tried'] or 'none'}")
    out.append(f"  {len(doc['identifiers'])} answered; {len(doc['refused'])} refused; not present: "
               f"{doc['not_present'] or 'none'}; no answer: {doc['no_answer'] or 'none'}; "
               f"{len(doc['link_errors'])} link error(s)")
    for e in doc["identifiers"]:
        out.append(f"  {e['did']}  {e['name'] or '-':24} {NOT_SHOWN if e['vin'] else e['text']}")
    for e in doc["refused"]:
        out.append(f"  {e['did']}  {e['name'] or '-':24} refused: {e['refused']}")
    for e in doc["link_errors"]:
        out.append(f"  link error at {e['at']}: {e['error']}")
    return out


def save(doc: dict) -> Path:
    """Write the backup under `backups/` of the data directory; never over an existing file."""
    slug = re.sub(r"[^0-9A-Za-z]+", "-", doc["target"])
    stem = f"{time.strftime('%Y-%m-%dT%H%M%S')}-backup-{slug}"
    folder = data_dir() / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    path, n = folder / f"{stem}.json", 1
    while path.exists():
        n += 1
        path = folder / f"{stem}-{n}.json"
    path.write_text(json.dumps(doc, indent=1) + "\n")
    return path


def load(path: str | Path) -> dict:
    try:
        doc = json.loads(Path(path).read_text())
    except (OSError, ValueError) as e:
        raise ValueError(f"{path}: not readable as a backup ({e})") from None
    if not isinstance(doc, dict) or doc.get("kind") != KIND:
        raise ValueError(f"{path} is not a module backup (from `backup`)")
    return doc


def is_backup(path: str) -> bool:
    try:
        return load(path) is not None
    except ValueError:
        return False


# -- compare (offline) --------------------------------------------------------------------------------

def compare(old: dict, new: dict) -> list[str]:
    """Two backups of the same module: identity, identifiers (or KWP answers) that changed, appeared or
    disappeared. Identifiers are compared over what both backups tried. Never prints a VIN."""
    t = old.get("target")
    if t != new.get("target") or old.get("protocol") != new.get("protocol"):
        raise ValueError(f"Can't compare a backup of {t} ({old.get('protocol')}) with one of "
                         f"{new.get('target')} ({new.get('protocol')}): not the same module")
    out = []
    if old.get("protocol") == TP20_KWP:
        a, b = old.get("kwp") or {}, new.get("kwp") or {}
        hidden = bool(old.get("vin_fields") or new.get("vin_fields"))
        for request in dict.fromkeys([*a, *b]):
            x, y = a.get(request, {}), b.get(request, {})
            shown = lambda r: r.get("hex") or f"refused ({r.get('refused', 'not read')})"
            if shown(x) != shown(y):
                out.append(f"{t} {request}: " + (snapshots.NOT_SHOWN if hidden and request == "1A 9B"
                                                  else f"{shown(x)} -> {shown(y)}"))
        return out
    both = parse_ranges(old.get("tried")) & parse_ranges(new.get("tried"))
    if old.get("tried") != new.get("tried"):
        out.append(f"{t}: the backups did not try the same identifiers ({old.get('tried') or 'none'}, then "
                   f"{new.get('tried') or 'none'}): only those both tried are compared")
    state = lambda doc: {**{int(r["did"], 16): ("refused", r) for r in doc.get("refused", [])},
                         **{int(e["did"], 16): ("value", e) for e in doc.get("identifiers", [])}}
    before, after = state(old), state(new)
    for did in sorted((set(before) | set(after)) & both):
        a, b = before.get(did), after.get(did)
        name = (a or b)[1].get("name") or "-"
        if a is None or b is None:
            word = "refused" if (a or b)[0] == "refused" else "answers"
            out.append(f"{t} {did:04X} {name}: " + (f"new ({word})" if a is None else f"gone (it {word} no more)"))
        elif a[0] != b[0] or a[1].get("hex") != b[1].get("hex") or a[1].get("refused") != b[1].get("refused"):
            hidden = any(x[1].get("vin") or snapshots.looks_like_vin(x[1].get("text")) for x in (a, b))
            text = lambda x: x[1]["hex"] if x[0] == "value" else f"refused ({x[1]['refused']})"
            out.append(f"{t} {did:04X} {name}: " + (snapshots.NOT_SHOWN if hidden else f"{text(a)} -> {text(b)}"))
    return out


# -- restore: the plan --------------------------------------------------------------------------------

def coding_covers(did: int, value: bytes) -> bool:
    """Whether the `coding` capability's own request list takes this write (ADR-0014): it leaves out
    F180-F19F, identification and the VIN."""
    text = (bytes([0x2E, did >> 8, did & 0xFF]) + value).hex().upper()
    return any(p.fullmatch(text) for p in safety.WRITE_CAPABILITIES["coding"].patterns["uds"])


@dataclass
class Step:
    """One identifier of the backup, against the module now. `action`: write, same, skip, unreadable."""
    did: int
    name: str | None
    saved: bytes
    now: bytes | None
    action: str
    reason: str = ""
    hidden: bool = False


def restorable(doc: dict) -> None:
    """Refuse backups `restore` does not write back, saying why and what the owner can do instead."""
    if doc.get("protocol") == TP20_KWP:
        raise Obd2ToolError(
            "Restoring a VW/Audi KWP2000 module is not built: the coding write request is unverified "
            "(docs/status.md F17). The short coding is in the file (the 1A 9B answer, raw). To write it by "
            f"hand: send --tp20 {doc.get('address', 'ADDR')} HEX... under the `raw` approval (ADR-0031).")
    if doc.get("protocol") == TP20_UDS:
        raise Obd2ToolError(
            "Restoring a module that speaks UDS inside TP2.0 is not built: that path carries reads only, "
            f"changes go through `send` (ADR-0025, ADR-0031). By hand: send --tp20 {doc.get('address', 'ADDR')} "
            "--uds 2E<DID><VALUE> under the `raw` approval.")
    if doc.get("protocol") != UDS:
        raise Obd2ToolError(f"Unknown backup protocol {doc.get('protocol')!r}; nothing was sent.")


def target_of(doc: dict) -> Target:
    return Target(int(doc["tx"], 16), int(doc["rx"], 16))


def plan(link: ObdLink, target: Target, doc: dict, vins: set[str], delay_s: float = 0.0, keepalive=lambda: None) -> list[Step]:
    """Read every identifier the backup holds a value for, now, and say what a restore does with it.
    Reads only."""
    steps = []
    for n, e in enumerate(sorted(doc.get("identifiers", []), key=lambda e: e["did"])):
        did, saved = int(e["did"], 16), bytes.fromhex(e["hex"])
        if n:
            sweep._wait(delay_s, keepalive)
        try:
            now = uds.read_did(link, target, did)
        except uds.NegativeResponse as refusal:
            steps.append(Step(did, e.get("name"), saved, None, "unreadable", f"refused now: {refusal}", e.get("vin")))
            continue
        hidden = bool(e.get("vin")) or (now is not None and (snapshots.looks_like_vin(uds.text(now))
                                                             or any(v in uds.text(now) for v in vins if v)))
        step = Step(did, e.get("name"), saved, now, "write", "", hidden)
        if now is None:
            step.action, step.reason = "unreadable", "no answer now"
        elif now == saved:
            step.action = "same"
        elif not coding_covers(did, saved):
            step.action = "skip"
            step.reason = ("the VIN; " if e.get("vin") else "") + ("identification (F180-F19F) is not coding: the "
                                                                   "`coding` approval does not cover it (ADR-0014)")
        elif len(now) != len(saved):
            step.action = "skip"
            step.reason = (f"the module holds {len(now)} bytes now, the backup {len(saved)}: a write of another "
                           "length is refused (ADR-0014)")
        steps.append(step)
    return steps


def identity_changes(doc: dict, steps: list[Step]) -> list[str]:
    """Where the module's part, hardware or software numbers now differ from the backup's. Empty if they
    agree; a line saying so if the backup holds none of them."""
    saved = {int(e["did"], 16): e for e in doc.get("identifiers", []) if int(e["did"], 16) in IDENTITY_DIDS}
    if not saved:
        return ["the backup holds no part, hardware or software number: the module can't be matched to it"]
    now = {s.did: s for s in steps}
    out = []
    for did, e in sorted(saved.items()):
        s = now.get(did)
        if s is None or s.now is None:
            out.append(f"{did:04X} {IDENTITY_DIDS[did]}: backup {e['text']!r}, now not readable ({s.reason if s else 'not read'})")
        elif s.now != s.saved:
            out.append(f"{did:04X} {IDENTITY_DIDS[did]}: backup {e['text']!r}, now {uds.text(s.now)!r}")
    return out


def _hex(b: bytes | None) -> str:
    return "(no answer)" if b is None else (b.hex(" ").upper() or "(empty)")


def describe_plan(steps: list[Step], target: Target) -> list[str]:
    out = []
    for s in steps:
        name = s.name or "-"
        now = NOT_SHOWN if s.hidden else _hex(s.now)
        saved = NOT_SHOWN if s.hidden else _hex(s.saved)
        if s.action == "write":
            out.append(f"  write  {s.did:04X}  {name:24} now {now}  ->  backup {saved}")
        elif s.action == "skip":
            out.append(f"  SKIP   {s.did:04X}  {name:24} now {now}, backup {saved}: {s.reason}")
        elif s.action == "unreadable":
            out.append(f"  SKIP   {s.did:04X}  {name:24} {s.reason}")
    same = sum(s.action == "same" for s in steps)
    if same:
        out.append(f"  {same} identifier(s) already hold the backup's value")
    skipped = [s for s in steps if s.action == "skip"]
    if skipped:
        out.append("  Skipped identifiers can be written by hand under the `raw` approval (ADR-0031), e.g. "
                   + ", ".join(f"send --tx {target.tx:X} --rx {target.rx:X} 2E{s.did:04X}"
                               + ("<the value in the backup file>" if s.hidden else s.saved.hex().upper())
                               for s in skipped[:3]))
    return out


# -- command line -------------------------------------------------------------------------------------

def add_parser(sub) -> None:
    p = sub.add_parser("backup", help="save one module's configuration to a dated file (reads only); "
                       "`backup compare A B`: what differs (offline)")
    p.add_argument("--tx", metavar="ID", help="UDS request id, hex, e.g. 7E0")
    p.add_argument("--rx", metavar="ID", help="UDS answer id (default: tx + 8, or the 29-bit pair)")
    p.add_argument("--tp20", metavar="ADDR", help="VW/Audi TP2.0 module address, hex, e.g. 01")
    p.add_argument("--dids", metavar="LO-HI", action="append", default=[],
                   help="also read these identifiers, hex (F180-F19F is always read); may be given more than once")
    p.add_argument("--vehicle", metavar="NAME", help="also read every identifier the vehicle profile lists for "
                   "the module, and keep its names")
    p.add_argument("--extended", action="store_true", help="with --tx: start an extended session (10 03) first "
                   "and keep it alive")
    p.add_argument("--delay", metavar="MS", type=float, default=sweep.DEFAULT_DELAY_MS,
                   help=f"pause between two requests, milliseconds (default {sweep.DEFAULT_DELAY_MS:g})")
    bsub = p.add_subparsers(dest="action")
    cmp = bsub.add_parser("compare", help="what differs between two backups of one module (offline)")
    cmp.add_argument("old")
    cmp.add_argument("new")
    r = sub.add_parser("restore", help="write a UDS module's backed-up identifiers back where they differ "
                       "(needs the `coding` approval)")
    r.add_argument("file", help="a file `backup` saved")
    r.add_argument("--dry-run", action="store_true", help="show what would be written; send nothing, ask nothing")
    r.add_argument("--force", action="store_true", help="restore even though the module's part or software "
                   "numbers differ from the backup's")
    r.add_argument("--extended", action="store_true", help="start an extended session (10 03) first")
    r.add_argument("--delay", metavar="MS", type=float, default=sweep.DEFAULT_DELAY_MS,
                   help=f"pause between two reads, milliseconds (default {sweep.DEFAULT_DELAY_MS:g})")


def compare_command(args) -> int:
    try:
        changes = compare(load(args.old), load(args.new))
    except ValueError as e:
        print(f"obd2tool: {e}", file=sys.stderr)
        return 2
    print("\n".join(changes) if changes else "No differences.")
    return 0


def delay_s(ms: float) -> float:
    if not 0 <= ms <= sweep.MAX_DELAY_MS:
        raise Obd2ToolError(f"--delay is 0 to {sweep.MAX_DELAY_MS:g} milliseconds.")
    return ms / 1000


def read_vins(link: ObdLink) -> set[str]:
    """The VIN the car reports, only to keep it off the screen."""
    try:
        return set(obd.read_vin(link).values())
    except LinkError:
        return set()


def command(s) -> None:
    """`backup`: `s` is the cli Session (its link, its arguments, its list of saved files)."""
    a = s.args
    if bool(a.tp20) == bool(a.tx):
        raise Obd2ToolError("Give one of --tx ID (UDS) or --tp20 ADDR (VW/Audi).")
    pause = delay_s(a.delay)
    extra = [sweep._range(r, 16, 0xFFFF, "--dids") for r in a.dids]
    profile = getattr(a, "profile", None)
    key = int(a.tp20 if a.tp20 else a.tx, 16)
    module = (profile.tp20_module(key) if a.tp20 else profile.module(key)) if profile else None
    profile_dids = {r.did: r.name for r in profile.identifiers if module and r.module == module.id} if profile else {}
    if profile and not module:
        print(f"Profile {profile.slug}: no module at {'tp20 ' + a.tp20 if a.tp20 else 'tx ' + a.tx}; only the "
              "identification range and --dids are read.", file=sys.stderr)
    vins = read_vins(s.link)
    adapter = s.link.describe()
    if a.tp20:
        address = int(a.tp20, 16)
        print(f"Backing up tp20 {address:02X}. Reads only. Ctrl-C stops and saves.", file=sys.stderr)
        doc = backup_tp20(s.link, address, extra, profile_dids, pause, sweep._progress(f"tp20 {address:02X}", "identifiers"))
    else:
        target = Target(int(a.tx, 16), int(a.rx, 16)) if a.rx else Target.from_tx(int(a.tx, 16))
        print(f"Backing up {target}: identifiers F180-F19F" + "".join(f", {r}" for r in a.dids)
              + (f", {len(profile_dids)} from profile {profile.slug}" if profile_dids else "")
              + ". Reads only. Ctrl-C stops and saves.", file=sys.stderr)
        doc = backup_uds(s.link, target, extra, profile_dids, a.extended, pause,
                         sweep._progress(str(target), "identifiers"))
    doc.update(adapter=adapter, vehicle_profile=profile.slug if profile else None)
    mark_vins(doc, vins)
    path = save(doc)
    s.saved.append(path)
    print("\n".join(describe(doc)))
    print(f"Saved to {path} (may contain the VIN: it stays outside the repo)", file=sys.stderr)
    if doc.get("stopped") == "interrupted":
        print("Interrupted: what was read until then is in the file.", file=sys.stderr)
    elif doc.get("stopped"):
        raise Obd2ToolError(f"The backup stopped early: {doc['stopped']}. What was read until then is in the file.")
