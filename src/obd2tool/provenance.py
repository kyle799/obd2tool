"""The local provenance register (ADR-0007 section 4, ADR-0018): per vehicle, per module, when it was
first and last seen, what it says it is, how that changed, whether the VIN it reports is the vehicle's,
where the owner says it came from, and the owner's evidence notes.

Offline: it reads snapshot files (`ecus --save`, `modules --save`) and never talks to an adapter. The
register is `$OBD2TOOL_DATA_DIR/provenance.json`, outside the repo. No VIN is stored or printed: a vehicle
is named by a hash of its VIN (`approvals.vehicle_key`) and an optional label the owner gives it.

The file keeps one observation per module per snapshot; first seen, last seen, the current identifiers
and the history are worked out from the observations in date order each time, so a snapshot added twice
changes nothing and an older snapshot added later lands where it belongs.
"""

import argparse
import json
import os
import sys
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

from obd2tool import snapshots
from obd2tool.approvals import vehicle_key
from obd2tool.logfile import data_dir

ORIGINS = ("original", "replacement", "donor", "unknown")
NO_VIN = "no-vin"
NOT_IDENTIFIERS = {"vin", "kind", "error"}     # besides the id itself
WITHHELD = "(contains a VIN, not stored)"
LABELS = {"calibration_ids": "calibration IDs", "cvns": "CVNs"}


def _when(taken: str) -> datetime:
    t = datetime.fromisoformat(taken)
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _empty(value) -> bool:
    return value is None or value == "" or value == []


class Register:
    def __init__(self, path: Path | None = None):
        self.path = path or data_dir() / "provenance.json"
        self.vehicles: dict[str, dict] = {}
        if self.path.exists():
            doc = json.loads(self.path.read_text())
            if not isinstance(doc, dict) or doc.get("kind") != "provenance":
                raise ValueError(f"{self.path} is not a provenance register")
            self.vehicles = doc.get("vehicles", {})

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps({"kind": "provenance", "version": 1, "vehicles": self.vehicles}, indent=1) + "\n")
        os.replace(tmp, self.path)

    # -- vehicles ---------------------------------------------------------------------------------

    def by_label(self, label: str) -> tuple[str, dict]:
        for key, v in self.vehicles.items():
            if v.get("label") == label:
                return key, v
        raise ValueError(f"No vehicle labelled '{label}' in the register")

    def _vehicle(self, vin: str | None, label: str | None) -> tuple[str, dict]:
        """The vehicle a snapshot belongs to: by the hash of its VIN, else by the label."""
        labelled = next((k for k, v in self.vehicles.items() if label and v.get("label") == label), None)
        if vin:
            key = vehicle_key(vin)
            if labelled and labelled != key:
                if not labelled.startswith(NO_VIN) or key in self.vehicles:
                    raise ValueError(f"The label '{label}' is already on another vehicle")
                self.vehicles[key] = self.vehicles.pop(labelled)     # first snapshot of it with a VIN
        elif labelled:
            key = labelled
        elif label:
            key = f"{NO_VIN}:{label}"
        else:
            raise ValueError("no single VIN in the snapshot to tell the vehicle by: give --label")
        vehicle = self.vehicles.setdefault(key, {"label": None, "modules": {}})
        if label:
            vehicle["label"] = label
        return key, vehicle

    # -- ingest -----------------------------------------------------------------------------------

    def add(self, snapshot: dict, label: str | None = None) -> dict:
        """Take one snapshot in. Returns what it did: the vehicle key and label, and the module ids that
        were new, changed (an observation was added) or already there; `mismatch` lists the modules of
        this snapshot whose VIN is not the vehicle's."""
        if snapshot.get("kind") == snapshots.SWEEP:
            raise ValueError("a discovery sweep (`sweep`), not an identity snapshot: the register takes "
                             "`ecus --save` and `modules --save` files. Compare two sweeps with `compare`")
        list_key, id_key = snapshots.KINDS[snapshot["kind"]]
        taken = snapshot.get("taken")
        if not taken:
            raise ValueError("the snapshot has no `taken` date")
        _when(taken)
        entries = snapshot[list_key]
        vins = {e["vin"] for e in entries if e.get("vin")}
        key, vehicle = self._vehicle(_majority([e["vin"] for e in entries if e.get("vin")]), label)
        result = {"vehicle": key, "label": vehicle["label"], "new": [], "added": [], "same": [], "mismatch": []}
        for e in entries:
            mid = str(e[id_key])
            obs = {"taken": taken, "source": snapshot["kind"],
                   "vin_hash": vehicle_key(e["vin"]) if e.get("vin") else None,
                   "identifiers": {k: _scrub(v, vins) for k, v in e.items()
                                   if k != id_key and k not in NOT_IDENTIFIERS and not _empty(v)}}
            module = vehicle["modules"].get(mid)
            if module is None:
                module = vehicle["modules"][mid] = {"origin": "unknown", "notes": [], "observations": []}
                result["new"].append(mid)
            elif obs in module["observations"]:
                result["same"].append(mid)
            else:
                result["added"].append(mid)
            if obs not in module["observations"]:
                module["observations"].append(obs)
            if obs["vin_hash"] and obs["vin_hash"] != key:
                result["mismatch"].append(mid)
        for module in vehicle["modules"].values():
            _derive(module, key)
        return result

    # -- the owner's part -------------------------------------------------------------------------

    def _module(self, label: str, module_id: str) -> dict:
        _, vehicle = self.by_label(label)
        for mid, module in vehicle["modules"].items():
            if mid.upper() == module_id.upper():
                return module
        raise ValueError(f"No module '{module_id}' on '{label}' (ids: {', '.join(vehicle['modules']) or 'none'})")

    def set_origin(self, label: str, module_id: str, origin: str, note: str | None = None,
                   today: str | None = None) -> None:
        if origin not in ORIGINS:
            raise ValueError(f"origin is one of: {', '.join(ORIGINS)}")
        module = self._module(label, module_id)
        module["origin"] = origin
        text = f"origin set to {origin}" + (f": {note}" if note else "")
        module["notes"].append({"date": today or date.today().isoformat(), "text": text})

    def note(self, label: str, module_id: str, text: str, today: str | None = None) -> None:
        self._module(label, module_id)["notes"].append({"date": today or date.today().isoformat(), "text": text})

    # -- showing ----------------------------------------------------------------------------------

    def describe(self, label: str | None = None) -> list[str]:
        """Lines for people. No VIN: the register holds none."""
        chosen = [self.by_label(label)] if label else list(self.vehicles.items())
        out = []
        for key, v in chosen:
            out.append(f"Vehicle {v.get('label') or '(no label)'}  [{key}]  {len(v['modules'])} module(s)")
            for mid in sorted(v["modules"]):
                m = v["modules"][mid]
                out.append(f"{mid}: origin {m['origin']}; VIN {m['vin']}; "
                           f"first seen {m['first_seen'][:10]}, last seen {m['last_seen'][:10]}")
                if m["vin"] == "mismatch":
                    out.append("  reports a VIN that is not this vehicle's: look into where it came from")
                out += [f"  {LABELS.get(k, k):24} {val}" for k, val in m["identifiers"].items()]
                out += [f"  changed {h['date'][:10]}: {_change(h)}" for h in m["history"]]
                out += [f"  note {n['date']}: {n['text']}" for n in m["notes"]]
        return out or ["The register is empty."]


def _majority(vins: list[str]) -> str | None:
    """The VIN most entries report; None with no VIN or a tie (as `obd.vin_disagreements`)."""
    top = Counter(vins).most_common(2)
    if not top or (len(top) == 2 and top[0][1] == top[1][1]):
        return None
    return top[0][0]


def _scrub(value, vins: set[str]):
    """An identifier that carries a VIN of this snapshot inside it is not stored."""
    return WITHHELD if any(v in json.dumps(value) for v in vins) else value


def _vin_status(vin_hash: str | None, vehicle: str) -> str:
    return "not reported" if not vin_hash else "match" if vin_hash == vehicle else "mismatch"


def _derive(module: dict, vehicle: str) -> None:
    """First and last seen, current identifiers, VIN status and history, from the observations in date
    order. A value that is missing in one observation (a read that failed) is not a change: a change is
    two different values."""
    module["observations"].sort(key=lambda o: (_when(o["taken"]), o["source"]))
    obs = module["observations"]
    module["first_seen"], module["last_seen"] = obs[0]["taken"], obs[-1]["taken"]
    current: dict = {}
    vin_hash = None
    history = []
    for o in obs:
        for field, value in o["identifiers"].items():
            if field in current and current[field] != value:
                history.append({"date": o["taken"], "field": field, "old": current[field], "new": value})
            current[field] = value
        if o["vin_hash"]:
            if vin_hash and vin_hash != o["vin_hash"]:
                history.append({"date": o["taken"], "field": "vin", "old": _vin_status(vin_hash, vehicle),
                                "new": _vin_status(o["vin_hash"], vehicle)})
            vin_hash = o["vin_hash"]
    module.update(identifiers=current, vin=_vin_status(vin_hash, vehicle), vin_hash=vin_hash, history=history)


def _change(h: dict) -> str:
    if h["field"] == "vin":
        return f"reported VIN changed ({h['old']} -> {h['new']}; values not kept)"
    return f"{LABELS.get(h['field'], h['field'])} {h['old']!r} -> {h['new']!r}"


# -- command line -------------------------------------------------------------------------------------

def add_parser(sub) -> None:
    p = sub.add_parser("provenance", help="the local provenance register: modules seen, changes, origin (offline)")
    actions = p.add_subparsers(dest="action", required=True)
    add = actions.add_parser("add", help="take in `ecus --save` and `modules --save` snapshots")
    add.add_argument("snapshots", nargs="+", metavar="SNAPSHOT")
    add.add_argument("--label", metavar="NAME", help="your name for the vehicle, e.g. q7")
    show = actions.add_parser("show", help="what the register holds (never a VIN)")
    show.add_argument("--label", metavar="NAME", help="only this vehicle")
    so = actions.add_parser("set-origin", help="say where a module came from")
    so.add_argument("--label", metavar="NAME", required=True)
    so.add_argument("module_id", metavar="MODULE_ID", help="as `provenance show` prints it, e.g. 7E8 or 'tp20 01'")
    so.add_argument("origin", metavar="ORIGIN", choices=ORIGINS, help=", ".join(ORIGINS))
    so.add_argument("--note", metavar="TEXT", help="the evidence for it")
    note = actions.add_parser("note", help="add a dated evidence note to a module")
    note.add_argument("--label", metavar="NAME", required=True)
    note.add_argument("module_id", metavar="MODULE_ID")
    note.add_argument("text", metavar="TEXT")


def command(args: argparse.Namespace) -> int:
    try:
        reg = Register()
        if args.action == "show":
            print("\n".join(reg.describe(args.label)))
            return 0
        if args.action == "add":
            loaded = [(path, snapshots.load(path)) for path in args.snapshots]
            for path, snap in loaded:
                try:
                    r = reg.add(snap, args.label)
                except (KeyError, TypeError) as e:
                    raise ValueError(f"{path}: not a complete snapshot ({e!r})") from e
                except ValueError as e:
                    raise ValueError(f"{path}: {e}") from e
                print(f"{path}: vehicle {r['label'] or '(no label)'} [{r['vehicle']}]: {len(r['new'])} new, "
                      f"{len(r['added'])} seen again, {len(r['same'])} already in the register")
                for mid in r["mismatch"]:
                    print(f"  {mid}: reports a VIN that is not this vehicle's (values not shown): "
                          f"possibly a donor or replacement module")
        elif args.action == "set-origin":
            reg.set_origin(args.label, args.module_id, args.origin, args.note)
            print(f"{args.module_id} on {args.label}: origin {args.origin}.")
        else:
            reg.note(args.label, args.module_id, args.text)
            print(f"{args.module_id} on {args.label}: note added.")
        reg.save()
        return 0
    except (OSError, ValueError) as e:
        print(f"obd2tool: {e}", file=sys.stderr)
        return 2
