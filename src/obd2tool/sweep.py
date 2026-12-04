"""Discovery sweeps (ADR-0021): everything one module will tell us, in one saved file, to study offline.

- `sweep --tp20 ADDR`: VW/Audi KWP2000 over TP2.0. Identification (1A 9B), trouble codes (18), then each
  measuring block group of a range (21 nn), stored raw and as decoded by `blocks.py` (ADR-0020).
- `sweep --tx ID`: UDS. Each data identifier of a range (22), stored as hex and as text.

Reads only: every request is one the read allowlists of `safety.py` already had (ADR-0008, ADR-0010);
nothing here takes a `Grant`. What is new is how many requests go to one module in a row, so they are
paced (`--delay`). Nothing here is verified on a car.

The file is a snapshot of kind `module-sweep` (`snapshots.SWEEP`): `compare` takes two of the same
module, the provenance register refuses them. It may hold a VIN; the screen never shows one.
"""

import argparse
import json
import re
import sys
import time

from obd2tool import blocks, kwp, obd, snapshots, uds
from obd2tool.errors import LinkError, Obd2ToolError
from obd2tool.link import ObdLink, Target
from obd2tool.logfile import data_dir
from obd2tool.tp20 import Tp20

DEFAULT_GROUPS = "1-255"        # decimal, as `blocks` takes them
DEFAULT_DIDS = "F180-F19F"      # ISO 14229-1: the identification data identifiers
DEFAULT_DELAY_MS = 20.0         # pause between two requests
MAX_DELAY_MS = 10000.0
MAX_LINK_ERRORS = 3             # link errors in a row before a sweep gives up
MAX_SILENT = 10                 # UDS: unanswered requests in a row before asking the module if it is there
TESTER_PRESENT_S = 2.0          # UDS --extended: TesterPresent when the module heard nothing for this long
NOT_SHOWN = "(present, not shown)"


class _Stop(Exception):
    """The sweep ends early; what was read is kept."""


def _wait(delay_s: float, keepalive) -> None:
    """Pause between two requests, in short steps so the keepalive is never late."""
    end = time.monotonic() + delay_s
    while True:
        keepalive()
        left = end - time.monotonic()
        if left <= 0:
            return
        time.sleep(min(0.2, left))


def _new(target: str, protocol: str, lo: int, hi: int, fmt: str, delay_s: float) -> dict:
    return {"kind": snapshots.SWEEP, "version": 1, "taken": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "target": target, "protocol": protocol, "range": f"{lo:{fmt}}-{hi:{fmt}}", "tried": None,
            "delay_ms": round(delay_s * 1000, 3), "stopped": None}


# -- VW/Audi: KWP2000 over TP2.0 ----------------------------------------------------------------------

def sweep_tp20(link: ObdLink, address: int, groups: range, delay_s: float = DEFAULT_DELAY_MS / 1000,
               progress=None, table: blocks.Table | None = None) -> dict:
    """Identification, trouble codes and the measuring block groups of `groups` from one module.

    The `10 89` session is started at most once per channel, at the first refusal (`kwp.with_session`
    would start it again for every group the module does not have). `Tp20.request` keeps the channel
    alive and, after lost frames or a closed channel, opens a new one and sends the read again once, with
    the session it had (ADR-0038). After a link error the channel is closed and opened again before the next read; a group whose
    read ended with the module closing the channel is tried once more. `MAX_LINK_ERRORS` in a row end the
    sweep. Ctrl-C ends it too. Either way the result so far is returned, with `stopped` saying why.
    A module that does not accept a channel at all raises LinkError: nothing was read."""
    table = table or blocks.load_table()
    doc = _new(f"tp20 {address:02X}", snapshots.SWEEP_TP20, groups[0], groups[-1], "d", delay_s)
    doc.update(identification=None, vin_fields=[], vin_in_groups=False, dtcs=None, groups=[], refused={}, link_errors=[], reopened=0,
               formulas="vag_measuring_blocks.toml (ADR-0020): a community table, unverified on a car; "
                        "the formula id is not what is measured")
    ch = Tp20(link, address).open()
    reopened_before = ch.stats.reopened       # the channel's own recoveries (ADR-0038) count as reopened too
    state = {"session": False, "streak": 0}

    def reopen() -> None:
        try:
            ch.close()
        except LinkError:
            pass
        ch.open()
        state["session"] = False
        doc["reopened"] += 1

    def once(read):
        """One read, after `10 89` if the module refuses and no session was started on this channel."""
        try:
            return read(ch)
        except kwp.KwpNegative as refusal:
            if state["session"]:
                raise
            state["session"] = True
            try:
                kwp.start_session(ch)
            except kwp.KwpNegative:
                raise refusal from None
            return read(ch)

    def attempt(what: str, read, first: bool = False):
        """("ok", value), ("refused", text) or ("error", text). Raises _Stop after too many link errors."""
        try:
            if not first:
                _wait(delay_s, ch.keepalive)
            if ch.channel is None:
                reopen()
            try:
                value = once(read)
            except LinkError:
                if ch.channel is not None:
                    raise
                reopen()                    # the module closed the channel: open it again, once more
                value = once(read)
        except kwp.KwpNegative as e:
            state["streak"] = 0
            return "refused", str(e)
        except LinkError as e:
            doc["link_errors"].append({"at": what, "error": str(e)})
            state["streak"] += 1
            try:
                ch.close()                  # start clean: the next read opens a new channel
            except LinkError:
                pass
            if state["streak"] >= MAX_LINK_ERRORS:
                raise _Stop(f"{MAX_LINK_ERRORS} link errors in a row, the last at {what}: {e}") from None
            return "error", str(e)
        state["streak"] = 0
        return "ok", value

    try:
        status, value = attempt("identification", kwp.identify, first=True)
        doc["identification"] = value if status == "ok" else {"error": f"1A 9B {status}: {value}"}
        status, value = attempt("trouble codes", kwp.read_dtcs)
        doc["dtcs"] = ([{"code": c.code, "status": c.status} for c in value] if status == "ok"
                       else {"error": f"18 {status}: {value}"})
        for n, group in enumerate(groups, 1):
            status, value = attempt(f"group {group:03d}", lambda c: kwp.read_block(c, group))
            doc["tried"] = f"{groups[0]}-{group}"
            if status == "refused":
                doc["refused"][value] = doc["refused"].get(value, 0) + 1
            elif status == "ok":
                doc["groups"].append({"group": group, "fields": [
                    {"id": v.formula_id, "a": v.a, "b": v.b, "form": v.formula.form if v.formula else None,
                     "decoded": v.decoded, "text": v.text(),
                     **({"disputed": True} if v.decoded and v.formula.disputed else {})}
                    for v in table.decode_block(value)]})
            if progress:
                progress(n, len(groups), len(doc["groups"]))
    except _Stop as e:
        doc["stopped"] = str(e)
    except KeyboardInterrupt:
        doc["stopped"] = "interrupted"
    finally:
        try:
            ch.close()
        except LinkError:
            pass
        doc["reopened"] += ch.stats.reopened - reopened_before
    return doc


# -- UDS ----------------------------------------------------------------------------------------------

def sweep_uds(link: ObdLink, target: Target, dids: range, extended: bool = False,
              delay_s: float = DEFAULT_DELAY_MS / 1000, progress=None) -> dict:
    """Each data identifier of `dids` from one module (22). `extended` sends `10 03` first (ADR-0010) and
    TesterPresent whenever the module has heard nothing for `TESTER_PRESENT_S`, so the session holds
    through a long `--delay`. After `MAX_SILENT` unanswered requests in a row the module is asked with
    TesterPresent whether it is still there; if not, the sweep ends, as it does after `MAX_LINK_ERRORS`
    link errors in a row and on Ctrl-C. The result so far is returned, with `stopped` saying why."""
    names = {d.did: d for d in uds.load_dids()}
    doc = _new(str(target), snapshots.SWEEP_UDS, dids[0], dids[-1], "04X", delay_s)
    doc.update(extended=extended, identifiers=[], refused={}, no_answer=0, link_errors=[])
    last = [time.monotonic()]
    streak = silent = 0

    def keepalive() -> None:
        if extended and time.monotonic() - last[0] > TESTER_PRESENT_S:
            last[0] = time.monotonic()
            uds.tester_present(link, target)

    def alive() -> bool:
        try:
            return uds.tester_present(link, target)
        except LinkError:
            return False

    try:
        if extended:
            uds.extended_session(link, target)
        for n, did in enumerate(dids, 1):
            try:
                if n > 1:
                    _wait(delay_s, keepalive)
                last[0] = time.monotonic()
                value = uds.read_did(link, target, did)
            except uds.NegativeResponse as e:
                doc["refused"][str(e)] = doc["refused"].get(str(e), 0) + 1
                streak = silent = 0
            except LinkError as e:
                doc["link_errors"].append({"at": f"{did:04X}", "error": str(e)})
                streak += 1
                if streak >= MAX_LINK_ERRORS:
                    raise _Stop(f"{MAX_LINK_ERRORS} link errors in a row, the last at {did:04X}: {e}") from None
            else:
                streak = 0
                if value is None:
                    doc["no_answer"] += 1
                    silent += 1
                else:
                    silent = 0
                    d = names.get(did)
                    doc["identifiers"].append({"did": f"{did:04X}", "name": d.name if d else None,
                                               "hex": value.hex(" ").upper(), "text": uds.text(value),
                                               "vin": bool(d and d.vin)})
            doc["tried"] = f"{dids[0]:04X}-{did:04X}"
            if silent >= MAX_SILENT:
                if not alive():
                    raise _Stop(f"module {target} does not answer (nothing for {silent} requests, the last "
                                f"{did:04X}, and none to TesterPresent)")
                silent = 0
            if progress:
                progress(n, len(dids), len(doc["identifiers"]))
    except _Stop as e:
        doc["stopped"] = str(e)
    except KeyboardInterrupt:
        doc["stopped"] = "interrupted"
    return doc


# -- what goes on screen: never a VIN -----------------------------------------------------------------

def mark_vins(doc: dict, vins: set[str]) -> None:
    """Flag in the file what holds a VIN, so that neither this run nor `compare` prints it: identifiers
    the data file flags (already set), values that contain a VIN the car reported (09 02), and values
    shaped like one."""
    is_vin = lambda text: snapshots.looks_like_vin(text) or any(v in text for v in vins if v)
    if doc["protocol"] == snapshots.SWEEP_UDS:
        for e in doc["identifiers"]:
            e["vin"] = e["vin"] or is_vin(e["text"])
    else:
        ident = doc["identification"] or {}
        doc["vin_fields"] = [k for k, v in ident.items() if isinstance(v, str) and is_vin(v)]
        doc["vin_in_groups"] = snapshots.spells_vin(doc["groups"], vins)


def _counts(refused: dict) -> str:
    return ", ".join(f"{code}: {n}" for code, n in sorted(refused.items())) or "none"


def describe(doc: dict) -> list[str]:
    """The summary for the screen, after `mark_vins`."""
    t, out = doc["target"], []
    errors = len(doc["link_errors"])
    if doc["protocol"] == snapshots.SWEEP_UDS:
        out.append(f"{t}: identifiers {doc['range']}" + (", extended session" if doc["extended"] else "")
                   + f"; tried {doc['tried'] or 'none'}")
        out.append(f"  {len(doc['identifiers'])} answered; refused: {_counts(doc['refused'])}; "
                   f"{doc['no_answer']} without an answer; {errors} link error(s)")
        for e in doc["identifiers"]:
            out.append(f"  {e['did']}  {e['name'] or '-':24} {NOT_SHOWN if e['vin'] else e['text']}")
    else:
        out.append(f"{t}: measuring block groups {doc['range']}; tried {doc['tried'] or 'none'}")
        out.append(f"  {len(doc['groups'])} answered; refused: {_counts(doc['refused'])}; {errors} link error(s)"
                   + (f"; channel reopened {doc['reopened']} time(s)" if doc["reopened"] else ""))
        for k, v in (doc["identification"] or {}).items():
            out.append(f"  {k:24} {NOT_SHOWN if k in doc['vin_fields'] else v}")
        if isinstance(doc["dtcs"], list):
            out.append(f"  {len(doc['dtcs'])} trouble code(s)")
            out += [f"    {kwp.KwpDtc(d['code'], d['status']).text()}" for d in doc["dtcs"]]
        elif doc["dtcs"]:
            out.append(f"  trouble codes: {doc['dtcs']['error']}")
        for g in doc["groups"]:
            # a text field is not shown when the blocks together spell a VIN
            texts = [NOT_SHOWN if doc["vin_in_groups"] and f["form"] == "ascii" else f["text"] for f in g["fields"]]
            out.append(f"  group {g['group']:03d}  " + (" | ".join(texts) if texts else "(empty)"))
        if doc["groups"]:
            out.append("  Values are decoded by formula id from a community table (ADR-0020), unverified on a car; "
                       "the id says how to compute a value, not what it measures.")
    for e in doc["link_errors"]:
        out.append(f"  link error at {e['at']}: {e['error']}")
    return out


# -- command line -------------------------------------------------------------------------------------

def add_parser(sub) -> None:
    p = sub.add_parser("sweep", help="everything one module answers, saved to one file to study offline (reads only)")
    p.add_argument("--tp20", metavar="ADDR", help="VW/Audi TP2.0 module address, hex, e.g. 01: measuring block "
                   "groups, identification and codes")
    p.add_argument("--groups", metavar="LO-HI", default=DEFAULT_GROUPS,
                   help=f"with --tp20: group numbers, decimal, within 0-255 (default {DEFAULT_GROUPS})")
    p.add_argument("--tx", metavar="ID", help="UDS request id, hex, e.g. 7E0: data identifiers")
    p.add_argument("--rx", metavar="ID", help="UDS answer id (default: tx + 8, or the 29-bit pair)")
    p.add_argument("--dids", metavar="LO-HI", default=DEFAULT_DIDS,
                   help=f"with --tx: identifiers, hex (default {DEFAULT_DIDS}, the ISO 14229-1 identification range)")
    p.add_argument("--extended", action="store_true",
                   help="with --tx: start an extended session (10 03) first and keep it alive")
    p.add_argument("--delay", metavar="MS", type=float, default=DEFAULT_DELAY_MS,
                   help=f"pause between two requests, milliseconds (default {DEFAULT_DELAY_MS:g}, at most {MAX_DELAY_MS:g})")


def _range(text: str, base: int, top: int, what: str) -> range:
    try:
        lo, _, hi = text.partition("-")
        lo, hi = int(lo, base), int(hi or lo, base)
    except ValueError:
        raise Obd2ToolError(f"{what}: give LO-HI, e.g. {DEFAULT_GROUPS if base == 10 else DEFAULT_DIDS}, not '{text}'.") from None
    if not 0 <= lo <= hi <= top:
        raise Obd2ToolError(f"{what}: '{text}' is not a range within 0 to {top:{'d' if base == 10 else 'X'}}.")
    return range(lo, hi + 1)


def _progress(label: str, unit: str):
    """Progress on stderr: one line rewritten on a terminal, a line every 32 requests otherwise."""
    tty = sys.stderr.isatty()

    def show(done: int, total: int, answered: int) -> None:
        if tty:
            print(f"\r{label}: {done}/{total} {unit}, {answered} answered", end="\n" if done == total else "",
                  file=sys.stderr, flush=True)
        elif done % 32 == 0 or done == total:
            print(f"{label}: {done}/{total} {unit}, {answered} answered", file=sys.stderr)
    return show


def save(doc: dict):
    """Write the sweep under `snapshots/` of the data directory; never over an existing file."""
    slug = re.sub(r"[^0-9A-Za-z]+", "-", doc["target"])
    stem = f"{time.strftime('%Y-%m-%dT%H%M%S')}-sweep-{slug}"
    folder = data_dir() / "snapshots"
    folder.mkdir(parents=True, exist_ok=True)
    path, n = folder / f"{stem}.json", 1
    while path.exists():
        n += 1
        path = folder / f"{stem}-{n}.json"
    path.write_text(json.dumps(doc, indent=1) + "\n")
    return path


def command(s) -> None:
    """`sweep`: `s` is the cli Session (its link, its arguments, its list of saved files)."""
    a = s.args
    if bool(a.tp20) == bool(a.tx):
        raise Obd2ToolError("Give one of --tp20 ADDR (VW/Audi) or --tx ID (UDS).")
    if not 0 <= a.delay <= MAX_DELAY_MS:
        raise Obd2ToolError(f"--delay is 0 to {MAX_DELAY_MS:g} milliseconds.")
    delay_s = a.delay / 1000
    if a.tp20:
        address, groups = int(a.tp20, 16), _range(a.groups, 10, 255, "--groups")
    else:
        target = Target(int(a.tx, 16), int(a.rx, 16)) if a.rx else Target.from_tx(int(a.tx, 16))
        dids = _range(a.dids, 16, 0xFFFF, "--dids")
    try:
        vins = set(obd.read_vin(s.link).values())      # only to keep it off the screen
    except LinkError:
        vins = set()
    adapter = s.link.describe()
    if a.tp20:
        print(f"Sweeping tp20 {address:02X}: identification, codes, groups {a.groups}, {a.delay:g} ms apart. "
              "Reads only. Ctrl-C stops and saves.", file=sys.stderr)
        doc = sweep_tp20(s.link, address, groups, delay_s, _progress(f"tp20 {address:02X}", "groups"))
    else:
        print(f"Sweeping {target}: identifiers {a.dids}, {a.delay:g} ms apart. Reads only. "
              "Ctrl-C stops and saves.", file=sys.stderr)
        doc = sweep_uds(s.link, target, dids, a.extended, delay_s, _progress(str(target), "identifiers"))
    doc["adapter"] = adapter
    if doc["stopped"] and sys.stderr.isatty():
        print(file=sys.stderr)                         # end the progress line
    mark_vins(doc, vins)
    path = save(doc)
    s.saved.append(path)
    print("\n".join(describe(doc)))
    print(f"Saved to {path} (may contain the VIN: keep it out of the repo)", file=sys.stderr)
    if doc["stopped"] == "interrupted":
        print("Interrupted: what was read until then is in the file.", file=sys.stderr)
    elif doc["stopped"]:
        raise Obd2ToolError(f"The sweep stopped early: {doc['stopped']}. What was read until then is in the file.")
