"""The UDS programming runner and the firmware backup store (ADR-0043; RO-7, RO-8).

`flash --plan FILE` runs a format 2 plan (plan.py): the module's identity read and compared, a stored backup
of it looked up, the owner's `programming` approval (ADR-0011) and the plan's confirmation (its name typed,
or its SHA-256 given; ADR-0009), the parked check, then 10 03, the plan's pre-check routine, 10 02, security
access through a key algorithm named in keys.py, per block erase (31 01 FF00), RequestDownload (34),
TransferData (36, block sequence counter from 01) and RequestTransferExit (37), the check routine (31 01
FF01), an optional read-back, ECU reset (11 01) and the identity after. Every request goes through the
link's guard under the `programming` grant and into the run log (the key and data blocks by length and
hash). Nothing is ever sent twice by itself: a stop is reported with where it stopped, and the report is
saved next to the run log.

`fw read` reads memory twice (RequestUpload 35/36/37 or ReadMemoryByAddress 23) in the session and with
the security access the plan or the options say, and stores it under `firmware/backups/` with a JSON
sidecar when both reads match. `flash` refuses a module with no stored backup of the same identity that
covers the plan's blocks, unless `--force` (an accident guard, ADR-0031).

Generic UDS: nothing here is specific to a make or a module. Works over the ELM327 (requests of one CAN
frame, 7 bytes, only) and the raw CAN link (canlink.py); real images need the raw CAN link.
"""

import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from obd2tool import approvals, keys, plan, uds, writes
from obd2tool.errors import LinkError, Obd2ToolError, PlanRejected, WriteBlocked
from obd2tool.link import ObdLink, Target
from obd2tool.logfile import data_dir

TESTER_PRESENT_S = 2.0           # 3E 80 when the module has heard nothing for this long
DEFAULT_TIMEOUT_MS = 1000
ERASE_TIMEOUT_MS = 10000
CHECK_TIMEOUT_MS = 10000
RESET_WAIT_S = 1.0
READ_CHUNK = 0x80                # bytes per ReadMemoryByAddress request
DEFAULT_RECOVERY = [
    "Run this plan again: it starts from the sessions, erases and writes every block (a new confirmation)",
    "Or flash the stored backup (firmware/backups/) with a plan made from its files",
]
_VIN = re.compile(r"[A-HJ-NPR-Z0-9]{17}")

ask = approvals.ask_at_terminal  # the confirmation prompt; tests replace it


class Stop(Obd2ToolError):
    """The runner stopped. `outcome`: "refused" (the module said no), "unknown" (a change left and no
    answer came), "no answer", "mismatch", "interrupted"."""

    def __init__(self, message: str, outcome: str, nrc: int | None = None):
        super().__init__(message)
        self.outcome, self.nrc = outcome, nrc
        self.report: dict | None = None


def _h(b: bytes | None) -> str | None:
    return None if b is None else b.hex(" ").upper()


def shown(did: str, value: str) -> str:
    """An identity value for the screen: never a VIN."""
    return "(present, not shown)" if did.upper() == "F190" or _VIN.search(value) else value


# --- talking to the module ---

class Runner:
    """One module, one grant, one run log. Sends each request once through the guard, logs it with its
    answer, keeps the session alive with 3E 80 when the module would otherwise hear nothing for
    `tester_present_s`, and stops with `Stop` on anything but the expected positive answer."""

    def __init__(self, link: ObdLink, target: Target, grant, log, *, tester_present_s: float = TESTER_PRESENT_S,
                 out=print, sleep=time.sleep, clock=time.monotonic):
        self.link, self.target, self.grant, self.log = link, target, grant, log
        self.tp_s, self.out, self.sleep, self.clock = tester_present_s, out, sleep, clock
        self.last = clock()
        self.position: dict = {}          # where a transfer is, for the report

    def keepalive(self) -> None:
        if self.clock() - self.last < self.tp_s:
            return
        try:
            self.link.uds(self.target, b"\x3e\x80", 200)
        except LinkError:
            pass
        self.last = self.clock()
        self.log.write({"tester_present": "3E 80"})

    def wait(self, seconds: float) -> None:
        """Wait, with 3E 80 every `tester_present_s`."""
        left = seconds
        while left > 0:
            step = min(self.tp_s or left, left)
            self.sleep(step)
            left -= step
            self.keepalive()

    def send(self, payload: bytes, what: str, timeout_ms: int | None = None, change: bool = True,
             logged: str | None = None) -> bytes:
        self.keepalive()
        logged = logged or _h(payload)
        try:
            resp = self.link.uds(self.target, payload, timeout_ms or DEFAULT_TIMEOUT_MS, self.grant)
        except WriteBlocked:
            self.log.write({"sent": logged, "refused_by_guard": True})
            raise
        except LinkError as e:
            self.last = self.clock()
            self.log.write({"step": what, "sent": logged, "error": str(e)})
            raise Stop(f"{what}: the link failed ({e})" + ("; whether the module carried it out is unknown"
                                                           if change else ""), "unknown" if change else "no answer")
        self.last = self.clock()
        answer = _h(resp) if resp is None or resp[0] != 0x76 or len(resp) <= 18 else \
            f"{_h(resp[:2])} <{len(resp) - 2} bytes>"
        self.log.write({"step": what, "sent": logged, "answer": answer})
        if resp is None:
            raise Stop(f"{what}: no answer" + ("; whether the module carried it out is unknown" if change else ""),
                       "unknown" if change else "no answer")
        if len(resp) >= 3 and resp[0] == 0x7F and resp[1] == payload[0]:
            if resp[2] == 0x78:
                raise Stop(f"{what}: the module answered 'response pending' and nothing after it"
                           + ("; whether it carried it out is unknown" if change else ""), "unknown")
            raise Stop(f"{what}: refused, 0x{resp[2]:02X} {uds.NRC_NAMES.get(resp[2], 'unknown')}", "refused", resp[2])
        if resp[0] != payload[0] + 0x40:
            raise Stop(f"{what}: unexpected answer {_h(resp)}", "unknown" if change else "no answer")
        return resp

    def session(self, sub: int) -> None:
        name = {1: "default session", 2: "programming session", 3: "extended session"}.get(sub, f"session {sub:02X}")
        self.send(bytes([0x10, sub]), name, change=sub not in (1, 3))

    def unlock(self, level: int, algorithm: str) -> None:
        seed = self.send(bytes([0x27, level]), "security access: seed")[2:]
        if not any(seed):
            self.log.write({"security": "already unlocked (seed all zero)"})
            return
        key = keys.key(algorithm, seed, level)
        # The key is a security secret: logged by length only (ADR-0007 section 3, step 5).
        self.send(bytes([0x27, level + 1]) + key, "security access: key", logged=f"27 {level + 1:02X} <key, {len(key)} bytes>")

    def routine(self, rid: str, data: str, expect: str, what: str, timeout_ms: int) -> bytes:
        req = b"\x31\x01" + bytes.fromhex(rid + data)
        status = self.send(req, what, timeout_ms)[4:]
        if not status.startswith(bytes.fromhex(expect)):
            raise Stop(f"{what}: answered {_h(status) or '(nothing)'}, the plan expects {expect.upper() or '(anything)'}",
                       "mismatch")
        return status

    def _block_length(self, resp: bytes, cap: int | None) -> int:
        n = resp[1] >> 4
        if not 1 <= n <= 4 or len(resp) < 2 + n:
            raise Stop(f"unexpected answer {_h(resp)}", "unknown")
        longest = int.from_bytes(resp[2:2 + n], "big")
        return min(longest, self.link.max_request, cap or 4095)

    def download(self, name: str, address: int, data: bytes, request: bytes, cap: int | None,
                 timeout_ms: int) -> None:
        """34, then 36 blocks of the module's maximum length (less if the link or the plan says so), then 37."""
        self.position = {}
        length =self._block_length(self.send(request, f"request download '{name}'"), cap)
        chunk = length - 2
        if chunk < 1:
            raise Stop(f"request download '{name}': a block of {length} bytes carries no data", "refused")
        counter, sent, shown_pct = 1, 0, -1
        total = len(data)
        while sent < total:
            piece = data[sent:sent + chunk]
            self.position = {"block": name, "counter": counter, "address": address + sent, "acknowledged": sent,
                             "bytes": total}
            resp = self.send(bytes([0x36, counter]) + piece, f"transfer '{name}'", timeout_ms,
                             logged=f"36 {counter:02X} <{len(piece)} bytes at 0x{address + sent:X}, "
                                    f"SHA-256 {hashlib.sha256(piece).hexdigest()[:16]}>")
            if resp[1] != counter:
                raise Stop(f"transfer '{name}': the module acknowledged counter {resp[1]:02X}, not {counter:02X}",
                           "unknown")
            sent += len(piece)
            counter = (counter + 1) & 0xFF
            pct = sent * 100 // total
            if pct // 10 != shown_pct // 10 or sent == total:
                shown_pct = pct
                self.out(f"  {name}: {sent} of {total} bytes ({pct}%)")
        self.position = {"block": name, "counter": None, "address": address + total, "acknowledged": total,
                         "bytes": total}
        self.send(b"\x37", f"request transfer exit '{name}'")

    def upload(self, address: int, size: int, alfid: int, dfi: int, what: str) -> bytes:
        """35, 36 until `size` bytes came, 37."""
        req = bytes([0x35, dfi]) + plan.memory_record(alfid, address, size)
        self._block_length(self.send(req, f"{what}: request upload", change=False), None)
        out, counter = bytearray(), 1
        while len(out) < size:
            resp = self.send(bytes([0x36, counter]), f"{what}: transfer", change=False)
            if resp[1] != counter or len(resp) < 3:
                raise Stop(f"{what}: block {counter:02X} came back as {_h(resp[:2])} with {len(resp) - 2} bytes", "no answer")
            out += resp[2:]
            counter = (counter + 1) & 0xFF
        self.send(b"\x37", f"{what}: request transfer exit", change=False)
        return bytes(out[:size])

    def read_memory(self, address: int, size: int, alfid: int, chunk: int, what: str) -> bytes:
        """23 in pieces of `chunk` bytes."""
        out = bytearray()
        while len(out) < size:
            n = min(chunk, size - len(out))
            resp = self.send(b"\x23" + plan.memory_record(alfid, address + len(out), n), f"{what}: read memory",
                             change=False)
            if len(resp) - 1 != n:
                raise Stop(f"{what}: asked for {n} bytes, got {len(resp) - 1}", "no answer")
            out += resp[1:]
        return bytes(out)

    def read(self, method: str, address: int, size: int, alfid: int, dfi: int, chunk: int, what: str) -> bytes:
        if method == "upload":
            return self.upload(address, size, alfid, dfi, what)
        return self.read_memory(address, size, alfid, chunk, what)


def read_identity(link: ObdLink, target: Target, dids) -> dict[str, str]:
    """Each identifier as text, keyed as given ("F187"); a refusal or silence says so in the value."""
    out = {}
    for d in dids:
        try:
            value = uds.read_did(link, target, int(d, 16))
            out[d] = uds.text(value) if value is not None else "(no answer)"
        except uds.NegativeResponse as e:
            out[d] = f"(refused {e})"
    return out


# --- the plan run ---

def target_of(doc: dict) -> Target:
    t = doc["target"]
    return Target(int(t["tx"], 16), int(t["rx"], 16))


def load_plan(path: str | Path) -> dict:
    try:
        doc = plan.load(path)
    except (OSError, ValueError) as e:
        raise Obd2ToolError(str(e)) from None
    if doc.get("format") != 2 or doc.get("capability") != "programming":
        raise Obd2ToolError(f"{path} is not a programming plan (format 2, capability 'programming').")
    errors = plan.validate(doc)
    if errors:
        raise PlanRejected("The plan is not valid: " + "; ".join(errors))
    return doc


def load_images(doc: dict, plan_path: str | Path) -> dict[str, bytes]:
    """Each block's file, from the plan's folder, checked against its size and SHA-256."""
    folder, images, wrong = Path(plan_path).parent, {}, []
    for b in doc["blocks"]:
        try:
            data = (folder / b["file"]).read_bytes()
        except OSError as e:
            wrong.append(f"'{b['name']}': {e.strerror or e}")
            continue
        if len(data) != b["bytes"] or hashlib.sha256(data).hexdigest() != b["sha256"]:
            wrong.append(f"'{b['name']}': {b['file']} is not the image the plan names (size or SHA-256 differ)")
            continue
        images[b["name"]] = data
    if wrong:
        raise PlanRejected("Images: " + "; ".join(wrong) + ". Nothing was sent.")
    return images


def check_request_sizes(link: ObdLink, requests: list[tuple[str, bytes]]) -> None:
    longest = link.max_request
    over = [(what, p) for what, p in requests if len(p) > longest]
    if over:
        what, p = over[0]
        raise Obd2ToolError(f"This link sends a request of {longest} bytes at most (an ELM327 sends one CAN frame); "
                            f"{what} ({_h(p)}) is {len(p)}. Use the raw CAN link (--can). Nothing was sent.")


def check_voltage(link: ObdLink, minimum: float) -> str:
    """The supply voltage where the link measures it (ELM327 ATRV); refused below the plan's minimum."""
    text = link.describe().get("voltage", "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*V", text)
    if not m:
        return f"supply voltage not measured on this link ({text or 'no reading'})"
    volts = float(m.group(1))
    if volts < minimum:
        raise Obd2ToolError(f"Supply voltage {volts:.1f} V is below the plan's {minimum} V. Nothing was sent.")
    return f"supply {volts:.1f} V (plan: at least {minimum} V)"


def run_plan(link: ObdLink, doc: dict, images: dict[str, bytes], grant, log, identity_before: dict, *,
             out=print, sleep=time.sleep, clock=time.monotonic) -> dict:
    """The sequence of a confirmed plan. Returns the report; on a stop raises Stop with `.report` set."""
    seq, target = doc["sequence"], target_of(doc)
    r = Runner(link, target, grant, log, tester_present_s=seq.get("tester_present_s", TESTER_PRESENT_S),
               out=out, sleep=sleep, clock=clock)
    report = {"kind": "programming-report", "plan": doc["name"], "plan_sha256": plan.digest(doc),
              "target": str(target), "started": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "identity_before": identity_before, "done": [], "blocks": {b["name"]: {"bytes": b["bytes"], "written": 0}
                                                                          for b in doc["blocks"]},
              "completed": False, "stopped": None}
    step = "start"

    def did(name: str) -> None:
        report["done"].append(name)
        out(f"  done: {name}")

    try:
        step = "extended session"
        r.session(0x03)
        did(step)
        if "pre_check" in seq:
            step = "pre-check routine"
            pc = seq["pre_check"]
            r.routine(pc["routine"], pc["data"], pc["expect"], step, DEFAULT_TIMEOUT_MS)
            did(step)
        step = "programming session"
        r.session(0x02)
        did(step)
        step = "security access"
        r.unlock(seq["security"]["level"], seq["security"]["algorithm"])
        did(step)
        for b in doc["blocks"]:
            reqs = plan.flash_block_requests(seq, b)
            step = f"erase '{b['name']}'"
            status = r.send(reqs["erase"], step, seq.get("erase_timeout_ms", ERASE_TIMEOUT_MS))
            r.log.write({"erase_status": _h(status[4:])})
            did(step)
            step = f"download '{b['name']}'"
            r.download(b["name"], int(b["address"], 16), images[b["name"]], reqs["download"],
                       seq.get("max_block_length"), seq.get("transfer_timeout_ms", DEFAULT_TIMEOUT_MS))
            report["blocks"][b["name"]]["written"] = b["bytes"]
            did(step)
        step = "check routine"
        ck = seq["check"]
        r.routine(ck["routine"], ck["data"], ck["expect"], step, seq.get("check_timeout_ms", CHECK_TIMEOUT_MS))
        did(step)
        if doc.get("verify", "none") != "none":
            for b in doc["blocks"]:
                step = f"read back '{b['name']}'"
                got = r.read(doc["verify"], int(b["address"], 16), b["bytes"], int(b["address_and_length_format"], 16),
                             int(b["data_format"], 16), READ_CHUNK, step)
                if hashlib.sha256(got).hexdigest() != b["sha256"]:
                    raise Stop(f"{step}: the memory read back differs from the image", "mismatch")
                did(step + ": matches the image")
        step = "ECU reset"
        try:
            r.send(b"\x11" + bytes.fromhex(seq["reset"]), step)
        except Stop as e:
            if e.outcome != "unknown":
                raise
            r.log.write({"reset": "no answer; the module may have reset before answering"})
        did(step)
        r.wait(seq.get("reset_wait_s", RESET_WAIT_S))
        step = "identity after"
        report["identity_after"] = read_identity(link, target, list(doc["target"]["identity"]))
        expected = doc.get("identity_after", {})
        report["identity_after_matches"] = sorted(k for k, v in expected.items() if report["identity_after"].get(k) == v)
        report["identity_after_differs"] = sorted(k for k, v in expected.items() if report["identity_after"].get(k) != v)
        did(step)
        report["completed"] = True
        return report
    except (Stop, KeyboardInterrupt) as e:
        if isinstance(e, KeyboardInterrupt):
            e = Stop(f"{step}: stopped with Ctrl-C", "interrupted")
        report["stopped"] = {"step": step, "reason": str(e), "outcome": e.outcome,
                             **({"nrc": f"{e.nrc:02X}"} if e.nrc is not None else {}),
                             **({"transfer": {**r.position, "address": f"{r.position['address']:X}"}}
                                if r.position and step.startswith("download") else {})}
        if r.position and step.startswith("download"):
            report["blocks"][r.position["block"]]["written"] = r.position["acknowledged"]
        e.report = report
        raise e
    finally:
        report["ended"] = datetime.now(timezone.utc).isoformat(timespec="seconds")


def stop_lines(report: dict, plan_file: str) -> list[str]:
    """Where a run stopped, for the screen."""
    s = report["stopped"]
    lines = [f"Stopped at: {s['step']} ({s['outcome']}). {s['reason']}"]
    t = s.get("transfer")
    if t:
        lines.append(f"  block '{t['block']}': {t['acknowledged']} of {t['bytes']} bytes acknowledged, next address "
                     f"0x{t['address']}, block counter {t['counter']:02X}" if t.get("counter") is not None else
                     f"  block '{t['block']}': all {t['bytes']} bytes acknowledged; the transfer exit did not complete")
    lines.append("  Done before it: " + (", ".join(report["done"]) or "nothing"))
    if any(x.startswith("erase") for x in report["done"]):
        lines.append("  The module's memory is erased and partly written.")
    lines.append(f"  Run `flash --plan {plan_file}` again to start over from the sessions: every block is erased and "
                 "written again, after a new confirmation.")
    return lines


# --- the backup store (RO-7) ---

def backups_dir() -> Path:
    return data_dir() / "firmware" / "backups"


def _id(n: int) -> str:
    return f"{n:03X}" if n <= 0x7FF else f"{n:08X}"


def _unique(path: Path) -> Path:
    """`path`, or the same name with -2, -3, ... after the time when one is already there (two runs in one
    second): nothing stored is ever overwritten."""
    if not path.exists():
        return path
    stamp, rest = path.name[:17], path.name[17:]
    n = 2
    while (path.parent / f"{stamp}-{n}{rest}").exists():
        n += 1
    return path.parent / f"{stamp}-{n}{rest}"


def take_backup(link: ObdLink, target: Target, grant, log, *, method: str, session: str, security, ranges,
                alfid: int, dfi: int, chunk: int, identity: dict, plan_ref: dict | None, out=print) -> Path:
    """Read every range twice; store them with a sidecar only if both reads match."""
    r = Runner(link, target, grant, log, out=out)
    reads: list[list[bytes]] = [[], []]
    try:
        r.session(0x03)
        if session == "programming":
            r.session(0x02)
        if security:
            r.unlock(*security)
        for n in (0, 1):
            for address, size in ranges:
                what = f"read {n + 1} of 0x{address:X} +0x{size:X}"
                reads[n].append(r.read(method, address, size, alfid, dfi, chunk, what))
                out(f"  {what}: {size} bytes, SHA-256 {hashlib.sha256(reads[n][-1]).hexdigest()[:16]}...")
    finally:
        try:
            link.uds(target, b"\x10\x01", DEFAULT_TIMEOUT_MS)
        except Obd2ToolError:
            pass
    for (address, size), a, b in zip(ranges, reads[0], reads[1]):
        if hashlib.sha256(a).digest() != hashlib.sha256(b).digest():
            raise Obd2ToolError(f"The two reads of 0x{address:X} +0x{size:X} differ; nothing was stored.")
    folder = backups_dir()
    folder.mkdir(parents=True, exist_ok=True)
    stamp = _unique(folder / f"{datetime.now().strftime('%Y-%m-%dT%H%M%S')}-{_id(target.tx)}.json").stem
    stamp = stamp[: -len(_id(target.tx)) - 1]
    entries = []
    for (address, size), data in zip(ranges, reads[0]):
        name = f"{stamp}-{_id(target.tx)}-{address:X}-{size:X}.bin"
        (folder / name).write_bytes(data)
        entries.append({"address": f"{address:X}", "size": f"{size:X}", "file": name,
                        "sha256": hashlib.sha256(data).hexdigest()})
    sidecar = folder / f"{stamp}-{_id(target.tx)}.json"
    sidecar.write_text(json.dumps({
        "kind": "firmware-backup", "format": 1, "taken": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "target": {"tx": _id(target.tx), "rx": _id(target.rx)}, "identity": identity, "method": method,
        "session": session, "security": {"level": security[0], "algorithm": security[1]} if security else None,
        "address_and_length_format": f"{alfid:02X}", "data_format": f"{dfi:02X}", "reads": 2, "ranges": entries,
        "plan": plan_ref}, indent=1) + "\n")
    log.write({"backup": sidecar.name, "ranges": entries})
    return sidecar


def find_backup(target: Target, doc: dict, live_identity: dict) -> Path | None:
    """The newest stored backup of this module: same request id, the plan's identity fields as the module
    reports them now, ranges covering every block, files present with their SHA-256."""
    folder = backups_dir()
    if not folder.exists():
        return None
    for sidecar in sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime_ns, reverse=True):
        try:
            b = json.loads(sidecar.read_text())
        except (OSError, ValueError):
            continue
        if b.get("kind") != "firmware-backup" or b.get("target", {}).get("tx") != _id(target.tx):
            continue
        if any(b.get("identity", {}).get(k) != live_identity.get(k) for k in doc["target"]["identity"]):
            continue
        spans = [(int(x["address"], 16), int(x["address"], 16) + int(x["size"], 16), x) for x in b.get("ranges", [])]
        covered = all(any(s <= int(blk["address"], 16) and int(blk["address"], 16) + blk["bytes"] <= e
                          for s, e, _ in spans) for blk in doc["blocks"])
        intact = all((folder / x["file"]).is_file()
                     and hashlib.sha256((folder / x["file"]).read_bytes()).hexdigest() == x["sha256"] for _, _, x in spans)
        if covered and intact:
            return sidecar
    return None


# --- commands ---

def dry_run(args) -> int:
    """`flash --plan FILE --dry-run`: the plan as it would be confirmed, the images checked. Offline."""
    doc = load_plan(args.plan)
    load_images(doc, args.plan)
    print("\n".join(plan.describe(doc)))
    longest = max(len(p) for _, p in plan.flash_requests(doc))
    print(f"Images match their SHA-256. Longest fixed request: {longest} bytes"
          + (" (over an ELM327's 7: needs the raw CAN link, --can)." if longest > 7 else "."))
    print("Dry run: no adapter was opened, nothing was sent and no approval was asked.")
    return 0


def cmd_flash(link: ObdLink, args, vehicle_of) -> None:
    doc = load_plan(args.plan)
    images = load_images(doc, args.plan)
    target, seq = target_of(doc), doc["sequence"]
    print("\n".join(plan.describe(doc)))
    key_len = len(keys.key(seq["security"]["algorithm"], bytes(4), seq["security"]["level"]))
    check_request_sizes(link, plan.flash_requests(doc) + [("the security key", bytes(2 + key_len))])
    parked = writes.check_parked(link, allow_idle=doc["preconditions"]["engine"] == "idle",
                                 assume_parked=args.parked)
    voltage = check_voltage(link, doc["preconditions"]["min_voltage"])
    vehicle = vehicle_of()
    live = read_identity(link, target, list(doc["target"]["identity"]))
    wrong = plan.identity_mismatches(doc, live)
    print(f"Vehicle: {parked}; {voltage}.")
    print("Module identity: " + ", ".join(f"{k} {'DIFFERS' if k in wrong else 'matches'}" for k in doc["target"]["identity"]))
    if wrong and not args.force:
        raise Obd2ToolError(f"Not flashed: the module's {', '.join(wrong)} differ from the plan's. If this module is "
                            "meant, run it again with --force. Nothing was sent.")
    backup = find_backup(target, doc, live)
    if backup is None and not args.force:
        raise Obd2ToolError("Not flashed: no stored backup of this module (same identity, covering the plan's blocks) "
                            f"in {backups_dir()}. Take one with `fw read --plan {args.plan}`, or run again with "
                            "--force. Nothing was sent.")
    print(f"Backup: {backup.name if backup else 'none (--force)'}")
    grant = approvals.Approvals().require("programming", vehicle, hours=args.hours)
    session = plan.new_session()
    typed = args.confirm or ask(f"Type the plan's name ({doc['name']}) to run it: ")
    confirmation = plan.confirm(doc, typed, live, session, time.time(), allow_mismatch=args.force)
    log = writes.run_log("programming")
    report_path = _unique(log.path.with_name(log.path.stem + "-report.json"))
    report = None
    try:
        log.write({"capability": "programming", "vehicle": vehicle, "approval": grant.source, "plan": doc["name"],
                   "plan_sha256": plan.digest(doc), "confirmation": confirmation, "target": str(target),
                   "identity_before": live, "parked": parked, "voltage": voltage,
                   "backup": backup.name if backup else None, "force": bool(args.force),
                   "identity_differs": wrong, "images": {b["name"]: b["sha256"] for b in doc["blocks"]}})
        plan.check_confirmation(doc, confirmation, live, session, time.time(), allow_mismatch=args.force)
        print("Programming:")
        try:
            report = run_plan(link, doc, images, grant, log, live)
        except Stop as e:
            report = e.report
            log.write({"stopped": report["stopped"]})
            print("\n".join(stop_lines(report, args.plan)))
            raise Obd2ToolError(f"Flash stopped: {e}") from None
        log.write({"completed": True, "identity_after": report["identity_after"]})
        after = report["identity_after"]
        print("Identity after: " + ", ".join(f"{k} {shown(k, v)}" for k, v in after.items()))
        if report["identity_after_differs"]:
            raise Obd2ToolError(f"Flashed, but {', '.join(report['identity_after_differs'])} differ from the plan's "
                                "identity_after.")
        print(f"Flashed: plan {doc['name']} completed.")
    finally:
        if report is not None:
            report_path.write_text(json.dumps(report, indent=1) + "\n")
            print(f"Report: {report_path}", file=sys.stderr)
        log.close()
        print(f"Run log: {log.path}", file=sys.stderr)


def cmd_fw_read(link: ObdLink, args, vehicle_of) -> None:
    """`fw read`: a backup of module memory, read twice, under the `programming` approval."""
    plan_ref = None
    if args.plan:
        doc = load_plan(args.plan)
        bk = doc.get("backup")
        if not bk:
            raise Obd2ToolError(f"{args.plan} has no `backup` section; give --address and --size instead of --plan.")
        target, dids = target_of(doc), list(doc["target"]["identity"])
        method, session, alfid = bk["method"], bk["session"], int(bk["address_and_length_format"], 16)
        dfi, chunk = int(bk["data_format"], 16), bk.get("chunk", READ_CHUNK)
        sec = doc["sequence"]["security"]
        security = (sec["level"], sec["algorithm"]) if bk["security"] else None
        ranges = [(int(x["address"], 16), int(x["size"], 16)) for x in bk["ranges"]]
        plan_ref = {"name": doc["name"], "sha256": plan.digest(doc)}
    else:
        if not args.tx:
            raise Obd2ToolError("Give --plan FILE, or --tx ID with --address and --size.")
        tx = int(args.tx, 16)
        target = Target(tx, int(args.rx, 16)) if args.rx else Target.from_tx(tx)
        dids = [d.strip().upper() for d in args.identity.split(",") if d.strip()]
        method, session, alfid, dfi, chunk = args.method, args.session, int(args.alfid, 16), int(args.data_format, 16), args.chunk
        if args.algorithm and args.algorithm not in keys.ALGORITHMS:
            raise Obd2ToolError(f"No key algorithm '{args.algorithm}' (known: {', '.join(sorted(keys.ALGORITHMS))}).")
        security = (args.level, args.algorithm) if args.algorithm else None
        ranges = []
    if args.address or args.size:
        if not (args.address and args.size):
            raise Obd2ToolError("--address and --size go together.")
        ranges = [(int(args.address, 16), int(args.size, 16))]
    if not ranges:
        raise Obd2ToolError("Nothing to read: give --address and --size.")
    try:
        first = [plan.memory_record(alfid, a, min(s, chunk) if method == "read-memory" else s) for a, s in ranges]
    except ValueError as e:
        raise Obd2ToolError(str(e)) from None
    lead = b"\x35\x00" if method == "upload" else b"\x23"
    check_request_sizes(link, [(f"the {method} request", lead + rec) for rec in first])
    parked = writes.check_parked(link, allow_idle=False, assume_parked=args.parked)
    vehicle = vehicle_of()
    identity = read_identity(link, target, dids)
    print(f"Read module {target} memory: " + ", ".join(f"0x{a:X} +0x{s:X}" for a, s in ranges)
          + f", twice, by {method} in the {session} session"
          + (f", security access level {security[0]:02X} with '{security[1]}'" if security else "") + ".")
    print(f"Vehicle: {parked}. Identity: " + ", ".join(f"{k} {shown(k, v)}" for k, v in identity.items()))
    grant = approvals.Approvals().require("programming", vehicle, hours=args.hours)
    log = writes.run_log("programming")
    try:
        log.write({"capability": "programming", "operation": "fw read", "vehicle": vehicle, "approval": grant.source,
                   "target": str(target), "identity": identity, "parked": parked, "plan": plan_ref,
                   "ranges": [f"{a:X}+{s:X}" for a, s in ranges]})
        try:
            sidecar = take_backup(link, target, grant, log, method=method, session=session, security=security,
                                  ranges=ranges, alfid=alfid, dfi=dfi, chunk=chunk, identity=identity,
                                  plan_ref=plan_ref)
        except Stop as e:
            log.write({"error": str(e)})
            raise Obd2ToolError(f"Not stored: {e}") from None
        except Obd2ToolError as e:
            log.write({"error": str(e)})
            raise
    finally:
        log.close()
        print(f"Run log: {log.path}", file=sys.stderr)
    print(f"Both reads match. Stored: {sidecar} (and its .bin files)")


def create_plan(args) -> int:
    """`plan FILE --new ...`: write a format 2 plan from the options, with each image's SHA-256. Offline."""
    out = Path(args.file)
    if out.exists() and not args.force:
        print(f"obd2tool: {out} exists; --force to overwrite.", file=sys.stderr)
        return 2
    missing = [o for o, v in (("--name", args.name), ("--tx", args.tx), ("--identity", args.identity),
                              ("--image", args.image), ("--algorithm", args.algorithm)) if not v]
    if missing:
        print(f"obd2tool: plan --new needs {', '.join(missing)}.", file=sys.stderr)
        return 2
    try:
        tx = int(args.tx, 16)
        rx = int(args.rx, 16) if args.rx else Target.from_tx(tx).rx
        pairs = lambda items: dict(i.split("=", 1) for i in items or [])
        identity, after = pairs(args.identity), pairs(args.identity_after)
        blocks = []
        for item in args.image:
            path_text, _, address = item.rpartition("@")
            image = Path(path_text)
            data = image.read_bytes()
            rel = os.path.relpath(image.resolve(), out.resolve().parent)
            if rel.startswith(".."):
                raise ValueError(f"{image} is not in the plan's folder or below it")
            blocks.append({"name": image.stem, "file": rel, "sha256": hashlib.sha256(data).hexdigest(),
                           "bytes": len(data), "address": f"{int(address, 16):X}", "data_format": args.data_format.upper(),
                           "address_and_length_format": args.alfid.upper()})
    except (ValueError, OSError) as e:
        print(f"obd2tool: {e}", file=sys.stderr)
        return 2
    w = 8 if tx > 0x7FF else 3
    seq = {"security": {"level": args.level, "algorithm": args.algorithm}, "erase_routine": args.erase_routine.upper(),
           "check": {"routine": args.check_routine.upper(), "data": "", "expect": args.check_expect.upper()},
           "reset": "01"}
    if args.pre_check:
        seq["pre_check"] = {"routine": args.pre_check.upper(), "data": "", "expect": ""}
    doc = {"kind": "plan", "format": 2, "name": args.name, "capability": "programming", "class": "W2",
           "target": {"vehicle": args.vehicle, "access": args.access, "protocol": "uds", "tx": f"{tx:0{w}X}",
                      "rx": f"{rx:0{w}X}", "identity": identity},
           "preconditions": {"engine": args.engine, "stationary": True, "min_voltage": args.min_voltage},
           "sequence": seq, "blocks": blocks,
           "backup": {"method": args.backup_method, "session": args.backup_session, "security": True,
                      "address_and_length_format": args.alfid.upper(), "data_format": args.data_format.upper(),
                      "ranges": [{"address": b["address"], "size": f"{b['bytes']:X}"} for b in blocks]},
           "verify": args.verify, "recovery": args.recovery or DEFAULT_RECOVERY}
    if after:
        doc["identity_after"] = after
    errors = plan.validate(doc)
    if errors:
        print(f"Not written, not valid ({len(errors)}):", *[f"  {e}" for e in errors], sep="\n")
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, indent=1) + "\n")
    print("\n".join(plan.describe(doc)))
    print(f"Written: {out}")
    return 0


def add_parser(sub) -> None:
    f = sub.add_parser("flash", help="program a module from a hashed plan (UDS; needs the `programming` approval "
                       "and the plan's confirmation)")
    f.add_argument("--plan", required=True, metavar="FILE", help="a format 2 plan (`plan FILE --new`)")
    f.add_argument("--dry-run", action="store_true", help="show the plan and check the images; no adapter")
    f.add_argument("--force", action="store_true", help="flash a module whose identity differs from the plan's, "
                   "or that has no stored backup")
    f.add_argument("--confirm", metavar="SHA256", help="the plan's SHA-256 as shown, instead of typing its name")
    f.add_argument("--parked", action="store_true", help="no ECU reports speed (bench); the vehicle is parked")
    f.add_argument("--hours", type=float, default=approvals.DEFAULT_HOURS, help="approval length if asked (default 2)")


def add_fw_read(fwsub) -> None:
    r = fwsub.add_parser("read", help="back up module memory: read twice, store with a sidecar (needs the "
                         "`programming` approval)")
    r.add_argument("--plan", metavar="FILE", help="take the module, session, security and ranges from a plan's backup")
    r.add_argument("--tx", metavar="ID", help="the module's request id")
    r.add_argument("--rx", metavar="ID", help="its answer id (default: the usual one for --tx)")
    r.add_argument("--address", metavar="HEX", help="start address (with --plan: instead of the plan's ranges)")
    r.add_argument("--size", metavar="HEX", help="bytes to read, hex")
    r.add_argument("--method", choices=plan.READ_METHODS, default="upload",
                   help="upload: 35/36/37 (default); read-memory: 23")
    r.add_argument("--session", choices=plan.BACKUP_SESSIONS, default="programming", help="default: programming")
    r.add_argument("--algorithm", metavar="NAME", help="security access with this key algorithm (keys.py); "
                   "default: none")
    r.add_argument("--level", type=int, default=1, help="security access level, the seed request (default 1)")
    r.add_argument("--alfid", default="44", metavar="HEX", help="address and length format (default 44)")
    r.add_argument("--data-format", default="00", metavar="HEX", help="data format identifier (default 00)")
    r.add_argument("--chunk", type=int, default=READ_CHUNK, help=f"bytes per 23 request (default {READ_CHUNK})")
    r.add_argument("--identity", default="F187,F189", metavar="DIDS", help="identifiers stored as the module's "
                   "identity (default F187,F189)")
    r.add_argument("--parked", action="store_true", help="no ECU reports speed (bench); the vehicle is parked")
    r.add_argument("--hours", type=float, default=approvals.DEFAULT_HOURS, help="approval length if asked (default 2)")


def add_plan_options(pl) -> None:
    """`plan FILE --new ...`: create a format 2 plan."""
    pl.add_argument("--new", action="store_true", help="write a programming plan (format 2) to FILE")
    pl.add_argument("--name", help="the plan's name (a-z, 0-9, '-'): typed to confirm a run")
    pl.add_argument("--vehicle", default="unknown", help="which vehicle (a profile name or a label)")
    pl.add_argument("--access", default="obd-port", choices=plan.ACCESS_METHODS)
    pl.add_argument("--tx", metavar="ID")
    pl.add_argument("--rx", metavar="ID")
    pl.add_argument("--identity", action="append", metavar="DID=TEXT", help="what the module must report, e.g. "
                    "F187=03L906018 (repeatable)")
    pl.add_argument("--identity-after", action="append", metavar="DID=TEXT", help="what it should report after")
    pl.add_argument("--image", action="append", metavar="FILE@ADDR", help="a raw image and its address, hex "
                    "(repeatable); in the plan's folder or below")
    pl.add_argument("--algorithm", help="security access key algorithm (keys.py)")
    pl.add_argument("--level", type=int, default=1)
    pl.add_argument("--alfid", default="44", metavar="HEX")
    pl.add_argument("--data-format", default="00", metavar="HEX")
    pl.add_argument("--pre-check", metavar="RID", help="a routine to run in the extended session first")
    pl.add_argument("--erase-routine", default="FF00", metavar="RID")
    pl.add_argument("--check-routine", default="FF01", metavar="RID")
    pl.add_argument("--check-expect", default="00", metavar="HEX")
    pl.add_argument("--verify", default="none", choices=("none", *plan.READ_METHODS))
    pl.add_argument("--backup-method", default="upload", choices=plan.READ_METHODS)
    pl.add_argument("--backup-session", default="programming", choices=plan.BACKUP_SESSIONS)
    pl.add_argument("--engine", default="off", choices=("off", "idle"))
    pl.add_argument("--min-voltage", type=float, default=12.0)
    pl.add_argument("--recovery", action="append", metavar="TEXT")
    pl.add_argument("--force", action="store_true", help="overwrite FILE")
