"""A car visit in one command (ADR-0039): `visit --vehicle NAME` runs the whole read-only baseline the
vehicle profile describes and keeps everything in one dated folder.

Steps, in order (`STEPS`): ECUs, modules, generic codes and readiness, freeze frames, each module's codes,
service 06 test results, the identifiers and measuring blocks the profile lists, service counters, sweeps
of the modules the profile marks (or all with `--sweep`), a backup of each module. Which modules, protocols,
TP2.0 addresses and identifier ranges: the profile's `[[module]]` rows (with their `sweep` and
`backup_dids` keys), `[[identifier]]`, `[[block_field]]`, `[[service_interval]]` and `[[regen]]` blocks.

Reads only. Every request goes through the read allowlists of `safety.py`; nothing here takes a `Grant`
or asks for an approval. Where a command already exists (`ecus --save`, `obd-tests --save`, `sweep`,
`backup`, `freeze-frame` once built) it runs as it is and its file is moved into the visit folder, in its
own format; the other steps write small files of their own. A step that fails is recorded and the visit
goes on; Ctrl-C ends it and keeps what was saved. `summary.json` is rewritten after every step.

The folder is `$OBD2TOOL_DATA_DIR/visits/YYYY-MM-DDTHHMMSS-NAME/` (under `sim/` in practice mode). It
can hold the VIN (the ECU snapshot, backups); the screen and `summary.json` never show it.
"""

import argparse
import json
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from obd2tool import backup, blocks, kwp, obd, profiles, snapshots, sweep, uds
from obd2tool.discovery import Module as Found, scan_tp20, scan_uds11
from obd2tool.errors import LinkError, Obd2ToolError
from obd2tool.link import Target
from obd2tool.logfile import data_dir
from obd2tool.tp20 import Tp20, UdsOverTp20

KIND = "visit"
STEPS = ("ecus", "modules", "dtc", "freeze-frame", "module-dtc", "obd-tests", "identifiers", "blocks",
         "service", "sweep", "backup")
ABOUT = {
    "ecus": "OBD-II ECUs: name, calibration IDs, CVNs, VIN (service 09)",
    "modules": "which modules answer, and their identification",
    "dtc": "generic codes (stored, pending, permanent), MIL, freeze frame 0, readiness",
    "freeze-frame": "freeze frames (the `freeze-frame` command)",
    "module-dtc": "each module's trouble codes",
    "obd-tests": "service 06 monitor test results against their limits",
    "identifiers": "the identifiers the profile lists",
    "blocks": "the measuring block groups the profile names",
    "service": "the service counters the profile lists",
    "sweep": "everything one module answers over a range",
    "backup": "the module's configuration",
}
STAMP = re.compile(r"^\d{4}-\d\d-\d\dT\d{6}-")      # the time prefix of a file a command saved


@dataclass
class Item:
    """One step of the plan, for one module or for the whole vehicle."""
    step: str
    module: profiles.Module | None = None
    what: str = ""
    skip: str | None = None          # why it will not run, known before connecting

    @property
    def name(self) -> str:
        return self.step + (f" {self.module.id}" if self.module else "")


def target(m: profiles.Module) -> Target:
    return Target(m.tx, m.rx) if m.rx is not None else Target.from_tx(m.tx)


def where(m: profiles.Module) -> str:
    return f"tp20 {m.address:02X}" if m.protocol == "kwp-tp20" else str(target(m))


def _diag_modules(profile: profiles.Profile) -> list[profiles.Module]:
    """The profile's modules this tool reaches one by one: UDS and VW/Audi TP2.0 (an `obd` module is read
    by the generic steps)."""
    return [m for m in profile.modules if m.protocol in ("uds", "kwp-tp20")]


def _steps(text: str | None, option: str) -> set[str]:
    chosen = {s.strip() for s in (text or "").split(",") if s.strip()}
    unknown = chosen - set(STEPS)
    if unknown:
        raise Obd2ToolError(f"{option}: unknown step(s) {', '.join(sorted(unknown))}; the steps are "
                            f"{', '.join(STEPS)}.")
    return chosen


def _groups(profile: profiles.Profile, m: profiles.Module) -> list[int]:
    named = {f.group for f in profile.block_fields if f.module == m.id}
    regen = {g for r in profile.regens if r.module == m.id for g in r.block_list()}
    return sorted(named | regen)


def plan(profile: profiles.Profile, args) -> list[Item]:
    """What the visit will do, from the profile and the options; no link needed."""
    from obd2tool import cli
    only, skip = _steps(args.only, "--only"), _steps(args.skip, "--skip")
    mods = _diag_modules(profile)
    uds_mods = [m for m in mods if m.protocol == "uds"]
    tp20_mods = [m for m in mods if m.protocol == "kwp-tp20"]
    items: list[Item] = []

    def add(step, module=None, what="", reason=None):
        if step in skip:
            reason = "--skip"
        elif only and step not in only:
            reason = "not in --only"
        items.append(Item(step, module, what, reason))

    add("ecus", what=ABOUT["ecus"])
    add("modules", what="OBD ids 7E0-7E7" + "".join(f"; {m.id} {where(m)}" for m in mods))
    add("dtc", what=ABOUT["dtc"])
    add("freeze-frame", what=ABOUT["freeze-frame"], reason=None if "freeze-frame" in cli.COMMANDS else
        "the `freeze-frame` command is not built in this version (dtc.json holds freeze frame 0)")
    if not mods:
        add("module-dtc", reason="the profile lists no UDS or TP2.0 module")
    for m in mods:
        add("module-dtc", m, f"{where(m)}: trouble codes")
    add("obd-tests", what=ABOUT["obd-tests"])
    listed = {m.id: [r for r in profile.identifiers if r.module == m.id] for m in mods}
    if not any(listed.values()):
        add("identifiers", reason="the profile lists no identifier")
    for m in mods:
        if listed[m.id]:
            add("identifiers", m, f"{where(m)}: " + ", ".join(f"{r.did:04X}" for r in listed[m.id]))
    with_groups = [(m, _groups(profile, m)) for m in tp20_mods]
    if not any(g for _, g in with_groups):
        add("blocks", reason="the profile names no measuring block group")
    for m, groups in with_groups:
        if groups:
            add("blocks", m, f"{where(m)}: groups " + ", ".join(f"{g:03d}" for g in groups))
    if profile.service_intervals:
        add("service", what=", ".join(r.name for r in profile.service_intervals))
    else:
        add("service", reason="the profile lists no service interval")
    marked = [m for m in mods if m.sweep or args.sweep]
    if not marked:
        add("sweep", reason="no module is marked for a sweep (`sweep` in its [[module]] row); --sweep sweeps every one")
    for m in marked:
        default = sweep.DEFAULT_GROUPS if m.protocol == "kwp-tp20" else sweep.DEFAULT_DIDS
        add("sweep", m, f"{where(m)}: " + ("groups " if m.protocol == "kwp-tp20" else "identifiers ")
            + (m.sweep or default))
    if not mods:
        add("backup", reason="the profile lists no UDS or TP2.0 module")
    for m in mods:
        add("backup", m, f"{where(m)}: " + ("KWP2000 identification and coding" if m.protocol == "kwp-tp20"
                                            else "F180-F19F") + (f", {m.backup_dids}" if m.backup_dids else "")
            + (f", {len(listed[m.id])} profile identifier(s)" if listed[m.id] else ""))
    return items


def show_plan(args) -> int:
    """`visit --list`: the plan, without connecting."""
    profile = args.profile
    items = plan(profile, args)
    print(f"Visit plan for {profile.slug} ({profile.name}). Reads only.")
    for it in items:
        text = f"skipped: {it.skip}" if it.skip else (it.what or ABOUT[it.step])
        print(f"  {it.step:13} {(it.module.id if it.module else ''):14} {text}")
    print(f"Saved under {data_dir() / 'visits'}/YYYY-MM-DDTHHMMSS-{profile.slug}/")
    return 0


# -- the visit ----------------------------------------------------------------------------------------

def _write(path: Path, doc: dict) -> None:
    path.write_text(json.dumps(doc, indent=1) + "\n")


def _taken() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def new_folder(slug: str) -> Path:
    base = data_dir() / "visits"
    stem = f"{time.strftime('%Y-%m-%dT%H%M%S')}-{slug}"
    path, n = base / stem, 1
    while path.exists():
        n += 1
        path = base / f"{stem}-{n}"
    path.mkdir(parents=True)
    return path


class Visit:
    def __init__(self, s, folder: Path):
        from obd2tool import cli
        self.cli = cli
        self.s = s
        self.args = s.args
        self.profile: profiles.Profile = s.args.profile
        self.folder = folder
        self.answering: set[str] | None = None      # profile module ids that answered `modules`
        self.summary = {"kind": KIND, "version": 1, "vehicle": self.profile.slug, "folder": folder.name,
                        "started": _taken(), "finished": None, "practice": bool(s.args.sim),
                        "link": s.link.describe(), "interrupted": False, "steps": [], "modules_answering": [],
                        "modules_not_in_profile": [], "codes": {"obd": {}, "modules": {}},
                        "previous": None, "changes": []}
        self.module_codes: dict = {}
        self.save_summary()

    def save_summary(self) -> None:
        _write(self.folder / "summary.json", self.summary)

    # -- running a command as it is, and keeping its file ----------------------------------------------

    def _command(self, run, **options) -> list[str]:
        """Run an existing command with these options; move what it saved into the visit folder (its own
        format, the time prefix dropped). Returns the file names."""
        saved_before = len(self.s.saved)
        old = self.s.args
        self.s.args = argparse.Namespace(**{**vars(old), **options})
        names = []
        try:
            run(self.s)
        finally:
            self.s.args = old
            for p in self.s.saved[saved_before:]:
                dest, n = self.folder / STAMP.sub("", p.name), 1
                while dest.exists():
                    n += 1
                    dest = self.folder / f"{STAMP.sub('', p.stem)}-{n}{p.suffix}"
                p.replace(dest)
                names.append(dest.name)
                print(f"  (kept in the visit folder as {dest.name})", file=sys.stderr)
                try:
                    p.parent.rmdir()            # the command's own folder, if the visit left it empty
                except OSError:
                    pass
            del self.s.saved[saved_before:]
        for name in names:
            if json.loads((self.folder / name).read_text()).get("stopped") == "interrupted":
                raise KeyboardInterrupt
        return names

    # -- steps ----------------------------------------------------------------------------------------

    def step_ecus(self, it):
        files = self._command(self.cli.cmd_ecus, save=True)
        doc = json.loads((self.folder / files[0]).read_text()) if files else {"ecus": []}
        return files, f"{len(doc['ecus'])} ECU(s)"

    def step_modules(self, it):
        link, dids = self.s.link, [d for d in uds.load_dids() if d.default]
        mods = _diag_modules(self.profile)
        targets = list(scan_uds11(link))
        for m in mods:
            if m.protocol == "uds" and target(m) not in targets:
                t = target(m)
                try:
                    if uds.tester_present(link, t):
                        targets.append(t)
                except LinkError:
                    pass
        found = [Found("uds", str(t), uds.identify(link, t, dids)) for t in targets]
        tp20 = [m.address for m in mods if m.protocol == "kwp-tp20"]
        found += scan_tp20(link, tp20) if tp20 else []
        by_where = {where(m): m for m in mods}
        self.answering = {by_where[f.address].id for f in found if f.address in by_where}
        vin_names = {d.name for d in dids if d.vin}
        for f in found:
            m = by_where.get(f.address)
            print(f"{f.address}" + (f"  = {m.id} ({m.name})" if m else "  (not in the profile)"))
            for k, v in f.ident.items():
                shown = "(present, not shown)" if k in vin_names or snapshots.looks_like_vin(v) else v
                print(f"  {k:24} {shown}")
            if f.error:
                print(f"  {f.error}")
        for m in mods:
            if m.id not in self.answering:
                print(f"{where(m)}  = {m.id} ({m.name}): no answer")
        _write(self.folder / "modules.json", {"kind": "module-scan", "taken": _taken(), "adapter": self.s.link.describe(),
                                              "modules": [f.snapshot() for f in found]})
        self.summary["modules_answering"] = [f"{m.id} ({where(m)})" for m in mods if m.id in self.answering]
        self.summary["modules_not_in_profile"] = [f.address for f in found if f.address not in by_where]
        missing = [m.id for m in mods if m.id not in self.answering]
        return ["modules.json"], (f"{len(found)} answer" + (f"; no answer: {', '.join(missing)}" if missing else ""))

    def step_dtc(self, it):
        cli, link, catalog = self.cli, self.s.link, self.s.catalog
        status = obd.readiness(link, catalog)
        doc = {"kind": "obd-codes", "version": 1, "taken": _taken(), "adapter": link.describe(), "ecus": {}}
        for ecu, st in sorted(status.items()):
            print(f"ECU {cli.ecu_name(ecu)}: MIL {'ON' if st.mil_on else 'off'}, {st.dtc_count} stored code(s) reported")
            doc["ecus"][cli.ecu_name(ecu)] = {
                "mil": st.mil_on, "dtc_count": st.dtc_count, "ignition": st.ignition,
                "monitors": None if st.monitors is None else [{"name": n, "description": d, "complete": c}
                                                               for n, d, c in st.monitors]}
        for service, label in ((0x03, "stored"), (0x07, "pending"), (0x0A, "permanent")):
            result = obd.read_dtcs(link, service)
            doc[label] = {cli.ecu_name(e): codes for e, codes in sorted(result.items())}
            print(f"{label.capitalize()}: " + ("; ".join(f"ECU {e} {', '.join(c) or 'none'}" for e, c in doc[label].items())
                                               or "(no answer)"))
        frames = obd.freeze_frame(link, catalog)
        doc["freeze_frame"] = {cli.ecu_name(e): {"trigger": trig, "readings": [
            {"name": r.definition.name, "text": r.text(), "raw": r.raw.hex()} for r in readings]}
            for e, (trig, readings) in sorted(frames.items())}
        for e, f in doc["freeze_frame"].items():
            print(f"Freeze frame 0, ECU {e}: stored by {f['trigger'] or 'no code'}, {len(f['readings'])} value(s)")
        cli.print_readiness(status)
        _write(self.folder / "dtc.json", doc)
        self.summary["codes"]["obd"] = {k: doc[k] for k in ("stored", "pending", "permanent")}
        n = {k: sum(len(c) for c in doc[k].values()) for k in ("stored", "pending", "permanent")}
        return ["dtc.json"], f"{n['stored']} stored, {n['pending']} pending, {n['permanent']} permanent"

    def step_freeze_frame(self, it):
        files = self._command(self.cli.COMMANDS["freeze-frame"], save=True)
        return files, f"{len(files)} file(s)"

    def step_module_dtc(self, it):
        m = it.module
        if m.protocol == "kwp-tp20":
            with Tp20(self.s.link, m.address) as ch:
                try:
                    codes = [{"code": c.code, "status": c.status, "text": c.text()}
                             for c in kwp.with_session(ch, kwp.read_dtcs)]
                    protocol = "kwp"
                except kwp.KwpNegative as e:
                    if e.code != 0x11:
                        raise
                    found, protocol = uds.read_dtcs(UdsOverTp20(ch), None), "uds-in-tp20"
            if protocol == "kwp":
                print(f"{where(m)} ({m.id}): {len(codes)} code(s)")
                for c in codes:
                    print(f"  {c['text']}")
        else:
            found, protocol = uds.read_dtcs(self.s.link, target(m)), "uds"
        if protocol != "kwp":
            self.cli._print_uds_codes(f"{where(m)} ({m.id})" + (" (UDS)" if protocol == "uds-in-tp20" else ""),
                                      found, False)
            codes = [{"code": c.code, "status": c.status, "flags": c.flags(), "failed": c.failed(),
                      "confirmed": bool(c.status & 0x08)} for c in found]
        self.module_codes[m.id] = {"target": where(m), "protocol": protocol, "codes": codes}
        _write(self.folder / "module-dtc.json", {"kind": "module-codes", "version": 1, "taken": _taken(),
                                                 "modules": self.module_codes})
        shown = [c for c in codes if c.get("failed", True)]
        self.summary["codes"]["modules"][m.id] = [c["code"] if isinstance(c["code"], str) else f"{c['code']:05d}"
                                                  for c in shown]
        return ["module-dtc.json"], f"{len(shown)} code(s)" + (f" ({len(codes) - len(shown)} without a failure bit)"
                                                                 if len(codes) > len(shown) else "")

    def step_obd_tests(self, it):
        files = self._command(self.cli.cmd_obd_tests, save=True, mid=None)
        doc = json.loads((self.folder / files[0]).read_text()) if files else {"tests": []}
        fails = sum(t["result"] == "FAIL" for t in doc["tests"])
        return files, f"{len(doc['tests'])} test(s), {fails} FAIL"

    def _uds_reader(self, m, ch=None):
        if m.protocol == "kwp-tp20":
            return UdsOverTp20(ch), None
        t = target(m)
        if self.args.extended:
            uds.extended_session(self.s.link, t)
        return self.s.link, t

    def step_identifiers(self, it):
        m, rows = it.module, [r for r in self.profile.identifiers if r.module == it.module.id]
        ch = Tp20(self.s.link, m.address).open() if m.protocol == "kwp-tp20" else None
        out = []
        try:
            link, t = self._uds_reader(m, ch)
            for r in rows:
                try:
                    value = uds.read_did(link, t, r.did)
                except uds.NegativeResponse as e:
                    out.append({"did": f"{r.did:04X}", "name": r.name, "refused": str(e)})
                    print(f"  {r.did:04X}  {r.name:24} refused: {e}")
                    continue
                vin = value is not None and snapshots.looks_like_vin(uds.text(value))
                out.append({"did": f"{r.did:04X}", "name": r.name, "verified": r.verified,
                            "hex": None if value is None else value.hex(" ").upper(),
                            "text": None if value is None else uds.text(value), "vin": vin})
                shown = "(no answer)" if value is None else "(present, not shown)" if vin else uds.text(value)
                print(f"  {r.did:04X}  {r.name:24} {shown}" + ("" if r.verified else "   (UNVERIFIED name)"))
        finally:
            if ch:
                ch.close()
        path = self.folder / "identifiers.json"
        doc = json.loads(path.read_text()) if path.exists() else {"kind": "profile-identifiers", "version": 1, "modules": {}}
        doc["modules"][m.id] = {"target": where(m), "taken": _taken(), "identifiers": out}
        _write(path, doc)
        answered = sum(1 for e in out if e.get("hex"))
        return ["identifiers.json"], f"{answered} of {len(out)} answered"

    def step_blocks(self, it):
        m, table = it.module, blocks.load_table()
        out = []
        with Tp20(self.s.link, m.address) as ch:
            for group in _groups(self.profile, m):
                try:
                    fields = kwp.with_session(ch, lambda c: kwp.read_block(c, group))
                except kwp.KwpNegative as e:
                    out.append({"group": group, "refused": str(e)})
                    print(f"  group {group:03d}: refused: {e}")
                    continue
                values = []
                for i, v in enumerate(table.decode_block(fields), 1):
                    named = self.profile.block_field(m.address, group, i)
                    values.append({"field": i, "id": v.formula_id, "a": v.a, "b": v.b, "text": v.text(),
                                   "decoded": v.decoded, "name": named.label() if named else None})
                print(f"  group {group:03d}: " + " | ".join(
                    f"{x['text']}" + (f" = {x['name']}" if x["name"] else "") for x in values))
                out.append({"group": group, "fields": values})
        path = self.folder / "blocks.json"
        doc = json.loads(path.read_text()) if path.exists() else {
            "kind": "profile-blocks", "version": 1, "modules": {},
            "formulas": "vag_measuring_blocks.toml (ADR-0020): a community table, unverified on a car"}
        doc["modules"][m.id] = {"target": where(m), "taken": _taken(), "groups": out}
        _write(path, doc)
        return ["blocks.json"], f"{sum('fields' in g for g in out)} of {len(out)} group(s) answered"

    def step_service(self, it):
        out = []
        for row in self.profile.service_intervals:
            m = self.profile.module(row.module)
            if self.answering is not None and m.id not in self.answering:
                out.append({"name": row.name, "module": m.id, "skipped": "the module did not answer"})
                print(f"{row.name:24} skipped: {m.id} did not answer")
                continue
            t = target(m)
            try:
                if self.args.extended:
                    uds.extended_session(self.s.link, t)
                raw = uds.read_did(self.s.link, t, row.did)
            except uds.NegativeResponse as e:
                out.append({"name": row.name, "module": m.id, "did": f"{row.did:04X}", "refused": str(e)})
                print(f"{row.name:24} refused: {e}")
                continue
            out.append({"name": row.name, "module": m.id, "did": f"{row.did:04X}", "verified": row.verified,
                        "hex": None if raw is None else raw.hex(" ").upper(),
                        "value": None if raw is None else row.value(raw), "unit": row.unit})
            print(f"{row.name:24} {'(no answer)' if raw is None else row.text(raw)}"
                  f"   [{m.id} {row.did:04X}; {'verified' if row.verified else 'UNVERIFIED'}]")
        _write(self.folder / "service.json", {"kind": "service-counters", "version": 1, "taken": _taken(),
                                              "counters": out})
        return ["service.json"], f"{sum(1 for c in out if c.get('hex'))} of {len(out)} read"

    def step_sweep(self, it):
        m = it.module
        if m.protocol == "kwp-tp20":
            options = dict(tp20=f"{m.address:02X}", tx=None, groups=m.sweep or sweep.DEFAULT_GROUPS)
        else:
            t = target(m)
            options = dict(tp20=None, tx=f"{t.tx:X}", rx=f"{t.rx:X}", dids=m.sweep or sweep.DEFAULT_DIDS)
        files = self._command(sweep.command, **options)
        doc = json.loads((self.folder / files[0]).read_text())
        return files, f"{len(doc.get('groups', doc.get('identifiers', [])))} answered, tried {doc.get('tried') or 'none'}"

    def step_backup(self, it):
        m = it.module
        dids = [r for r in m.backup_dids.split(",") if r.strip()]
        if m.protocol == "kwp-tp20":
            options = dict(tp20=f"{m.address:02X}", tx=None, dids=dids)
        else:
            t = target(m)
            options = dict(tp20=None, tx=f"{t.tx:X}", rx=f"{t.rx:X}", dids=dids)
        files = self._command(backup.command, **options)
        doc = json.loads((self.folder / files[0]).read_text())
        if "kwp" in doc:
            return files, f"KWP2000: {sum('hex' in r for r in doc['kwp'].values())} of {len(doc['kwp'])} answered"
        return files, f"{len(doc.get('identifiers', []))} identifier(s)"

    # -- the loop -------------------------------------------------------------------------------------

    def record(self, it: Item, status: str, reason: str = "", files=()) -> None:
        self.summary["steps"].append({"step": it.step, "module": it.module.id if it.module else None,
                                      "status": status, "reason": reason, "files": list(files)})
        self.save_summary()

    def run(self, items: list[Item]) -> None:
        for n, it in enumerate(items):
            if it.skip:
                self.record(it, "skipped", it.skip)
                continue
            if it.module and self.answering is not None and it.module.id not in self.answering:
                self.record(it, "skipped", "the module did not answer in `modules`")
                continue
            print(f"\n== {it.name}: {it.what or ABOUT[it.step]} ==")
            try:
                files, note = getattr(self, "step_" + it.step.replace("-", "_"))(it)
            except KeyboardInterrupt:
                self.summary["interrupted"] = True
                self.record(it, "failed", "interrupted (Ctrl-C)")
                for rest in items[n + 1:]:
                    self.record(rest, "skipped", "the visit was interrupted")
                return
            except Exception as e:          # a failed step is recorded; the visit goes on
                print(f"  failed: {e}")
                self.record(it, "failed", f"{type(e).__name__}: {e}")
                continue
            self.record(it, "ok", note, files)


# -- what changed since the previous visit ------------------------------------------------------------

def previous(folder: Path, slug: str) -> Path | None:
    """The latest earlier visit of this vehicle (by when it started), with a summary."""
    best = None
    for d in (folder.parent.iterdir() if folder.parent.exists() else ()):
        f = d / "summary.json"
        if d == folder or not f.is_file():
            continue
        try:
            doc = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if doc.get("kind") == KIND and doc.get("vehicle") == slug:
            key = (doc.get("started") or "", f.stat().st_mtime_ns)
            if best is None or key > best[0]:
                best = (key, d)
    return best[1] if best else None


def _load(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _code_changes(old: dict, new: dict) -> list[str]:
    out = []
    for label in ("stored", "pending", "permanent"):
        a, b = old.get(label) or {}, new.get(label) or {}
        for ecu in sorted(set(a) | set(b)):
            x, y = set(a.get(ecu, [])), set(b.get(ecu, []))
            out += [f"ECU {ecu} {label} code {c}: new" for c in sorted(y - x)]
            out += [f"ECU {ecu} {label} code {c}: gone" for c in sorted(x - y)]
    return out


def _module_code_changes(old: dict, new: dict) -> list[str]:
    out = []
    a, b = old.get("modules") or {}, new.get("modules") or {}
    for mid in sorted(set(a) & set(b)):
        key = lambda c: c["code"] if isinstance(c["code"], str) else f"{c['code']:05d}"
        x = {key(c): c["status"] for c in a[mid]["codes"] if c.get("failed", True)}
        y = {key(c): c["status"] for c in b[mid]["codes"] if c.get("failed", True)}
        out += [f"{mid} code {c}: new" for c in sorted(set(y) - set(x))]
        out += [f"{mid} code {c}: gone" for c in sorted(set(x) - set(y))]
        out += [f"{mid} code {c}: status 0x{x[c]:02X} -> 0x{y[c]:02X}" for c in sorted(set(x) & set(y)) if x[c] != y[c]]
    return out


def _test_changes(old: dict, new: dict) -> list[str]:
    key = lambda t: (t["ecu"], t["mid"], t["tid"])
    a, b = {key(t): t for t in old.get("tests", [])}, {key(t): t for t in new.get("tests", [])}
    return [f"ECU {k[0]} MID {k[1]} TID {k[2]}: {a[k]['result']} -> {b[k]['result']}"
            for k in sorted(set(a) & set(b)) if a[k]["result"] != b[k]["result"]]


def _service_changes(old: dict, new: dict) -> list[str]:
    a = {c["name"]: c.get("value") for c in old.get("counters", [])}
    b = {c["name"]: c.get("value") for c in new.get("counters", [])}
    return [f"service {n}: {a[n]} -> {b[n]}" for n in sorted(set(a) & set(b)) if a[n] != b[n]]


def changes(old_dir: Path, new_dir: Path) -> list[str]:
    """What differs between two visits of one vehicle, file by file. Never a VIN."""
    out = []
    for name in ("ecus.json", "modules.json"):
        a, b = _load(old_dir / name), _load(new_dir / name)
        if a and b:
            out += snapshots.compare(a, b)
    for name, fn in (("dtc.json", _code_changes), ("module-dtc.json", _module_code_changes),
                     ("obd-tests.json", _test_changes), ("service.json", _service_changes)):
        a, b = _load(old_dir / name), _load(new_dir / name)
        if a and b:
            out += fn(a, b)
    live = 0
    for path in sorted(new_dir.glob("sweep-*.json")):
        a, b = _load(old_dir / path.name), _load(path)
        if a and b:
            try:
                lines = snapshots.compare(a, b)
            except ValueError as e:
                out.append(f"{path.name}: {e}")
                continue
            values = [x for x in lines if re.search(r" group \d{3} field \d+:", x)]
            live += len(values)
            out += [x for x in lines if x not in values]
    if live:
        out.append(f"{live} measuring block value(s) in the sweeps differ (live data; `compare` the sweep files to see them)")
    for path in sorted(new_dir.glob("backup-*.json")):
        a, b = _load(old_dir / path.name), _load(path)
        if a and b:
            try:
                out += backup.compare(a, b)
            except ValueError as e:
                out.append(f"{path.name}: {e}")
    return out


# -- the summary --------------------------------------------------------------------------------------

def describe(summary: dict, folder: Path) -> list[str]:
    out = [f"== Visit summary: {summary['vehicle']}, {summary['folder']} ==" ]
    for st in summary["steps"]:
        name = st["step"] + (f" {st['module']}" if st["module"] else "")
        out.append(f"  {st['status'].upper() if st['status'] == 'failed' else st['status']:8} {name:28} {st['reason']}".rstrip())
    out.append("Modules answering: " + (", ".join(summary["modules_answering"]) or "none"))
    if summary["modules_not_in_profile"]:
        out.append("Also answering, not in the profile: " + ", ".join(summary["modules_not_in_profile"]))
    codes = summary["codes"]
    obd_codes = [f"{label} {ecu}: {', '.join(c)}" for label, per in codes["obd"].items() for ecu, c in per.items() if c]
    mod_codes = [f"{m}: {', '.join(c)}" for m, c in codes["modules"].items() if c]
    out.append("Codes: " + ("; ".join(obd_codes + mod_codes) or "none"))
    if summary["previous"] is None:
        out.append("Changes: no earlier visit of this vehicle to compare with")
    else:
        out.append(f"Changes since {summary['previous']}: " + ("none" if not summary["changes"] else ""))
        out += [f"  {c}" for c in summary["changes"]]
    if summary["interrupted"]:
        out.append("Interrupted: what was read until then is saved.")
    out.append(f"Saved in {folder} (may hold the VIN: it stays outside the repo)")
    return out


def command(s) -> None:
    """`visit --vehicle NAME`: `s` is the cli Session."""
    a = s.args
    if not 0 <= a.delay <= sweep.MAX_DELAY_MS:
        raise Obd2ToolError(f"--delay is 0 to {sweep.MAX_DELAY_MS:g} milliseconds.")
    items = plan(a.profile, a)
    folder = new_folder(a.profile.slug)
    print(f"Visit of {a.profile.slug}: {sum(not i.skip for i in items)} step(s), reads only. Saving to {folder}. "
          "Ctrl-C stops and keeps what was saved.", file=sys.stderr)
    v = Visit(s, folder)
    try:
        v.run(items)
    finally:
        prev = previous(folder, a.profile.slug)
        if prev is not None:
            v.summary["previous"] = prev.name
            try:
                v.summary["changes"] = changes(prev, folder)
            except Exception as e:          # a damaged earlier visit does not lose this one
                v.summary["changes"] = [f"could not compare with {prev.name}: {e}"]
        v.summary["finished"] = _taken()
        v.save_summary()
        print()
        print("\n".join(describe(v.summary, folder)))
    failed = [st["step"] + (f" {st['module']}" if st["module"] else "") for st in v.summary["steps"]
              if st["status"] == "failed"]
    if failed and not v.summary["interrupted"]:
        raise Obd2ToolError(f"The visit finished with {len(failed)} failed step(s): {', '.join(failed)}. "
                            "The rest is saved.")


def add_parser(sub) -> None:
    p = sub.add_parser("visit", help="the whole read-only baseline of one vehicle, from its profile, saved in "
                       "one dated folder with a summary and what changed since the last visit")
    p.add_argument("--vehicle", metavar="NAME", required=True, help="the vehicle profile (see `profile list`)")
    p.add_argument("--list", action="store_true", help="show the plan; connect to nothing")
    p.add_argument("--only", metavar="STEP,...", help=f"only these steps ({', '.join(STEPS)})")
    p.add_argument("--skip", metavar="STEP,...", help="all steps but these")
    p.add_argument("--sweep", action="store_true", help="sweep every module, not only those the profile marks")
    p.add_argument("--extended", action="store_true", help="UDS modules: start an extended session (10 03) "
                   "before reading identifiers, counters, sweeps and backups")
    p.add_argument("--delay", metavar="MS", type=float, default=sweep.DEFAULT_DELAY_MS,
                   help=f"sweeps and backups: pause between two requests, milliseconds (default {sweep.DEFAULT_DELAY_MS:g})")
