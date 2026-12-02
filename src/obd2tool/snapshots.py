"""Snapshots (`ecus --save`, `modules --save`, `sweep`) and comparing two of the same kind, offline. A changed
calibration ID, CVN or software version means a reflash; a changed VIN or serial, or a new or missing
module, suggests a module was replaced. This is part of the provenance record ADR-0007 relies on; it
reads files only and never talks to a vehicle.

A discovery sweep (`sweep`, ADR-0021) is a third kind of file: everything one module answered. Two sweeps
of the same module compare here too; the provenance register does not take them.

Values that identify the vehicle (the VIN) are never printed: only that they changed.
"""

import json
import re
from pathlib import Path

KINDS = {"ecu-identity": ("ecus", "can_id"), "module-scan": ("modules", "id")}   # identity snapshots
SWEEP = "module-sweep"                                                           # ADR-0021
SWEEP_TP20, SWEEP_UDS = "kwp2000-tp20", "uds"                                    # a sweep's `protocol`
VIN_SHAPE = re.compile(r"[A-HJ-NPR-Z0-9]{17}")       # 17 characters of the VIN alphabet (no I, O, Q)
NOT_SHOWN = "changed (values not shown)"


def looks_like_vin(text) -> bool:
    return isinstance(text, str) and bool(VIN_SHAPE.fullmatch(text.strip()))


def spells_vin(groups: list[dict], vins=()) -> bool:
    """Whether the data bytes of swept measuring blocks, read as characters in order, hold something
    shaped like a VIN, or one of `vins`."""
    chars = "".join(chr(f["a"]) + chr(f["b"]) for g in groups for f in g["fields"])
    return bool(VIN_SHAPE.search(chars)) or any(v in chars for v in vins if v)


def load(path: str | Path) -> dict:
    doc = json.loads(Path(path).read_text())
    if not isinstance(doc, dict) or (doc.get("kind") not in KINDS and doc.get("kind") != SWEEP):
        raise ValueError(f"{path} is not a snapshot (from `ecus --save`, `modules --save` or `sweep`)")
    return doc


def compare(old: dict, new: dict) -> list[str]:
    """Differences per ECU or module, as lines for people. Empty if nothing changed."""
    if old.get("kind") != new.get("kind"):
        raise ValueError(f"Can't compare a {old.get('kind')} snapshot with a {new.get('kind')} one")
    if old["kind"] == SWEEP:
        return _compare_sweeps(old, new)
    list_key, id_key = KINDS[old["kind"]]
    label = "ECU " if old["kind"] == "ecu-identity" else ""
    before = {e[id_key]: e for e in old[list_key]}
    after = {e[id_key]: e for e in new[list_key]}
    out = []
    for key in sorted(set(before) | set(after)):
        a, b = before.get(key), after.get(key)
        if a is None or b is None:
            e = a or b
            name = e.get("name") or e.get("part_number") or e.get("spare_part_number") or "no name"
            out.append(f"{label}{key}: {'new' if a is None else 'no longer answers'} ({name})")
            continue
        for field in dict.fromkeys([*a, *b]):
            if field == id_key or a.get(field) == b.get(field):
                continue
            if field == "vin":
                out.append(f"{label}{key}: VIN changed (values not shown)")
            else:
                out.append(f"{label}{key}: {_label(field)} {a.get(field)!r} -> {b.get(field)!r}")
    return out


def _label(field: str) -> str:
    return {"calibration_ids": "calibration IDs", "cvns": "CVNs"}.get(field, field)


# -- discovery sweeps (ADR-0021) ----------------------------------------------------------------------

def _span(text: str | None, base: int) -> set[int]:
    """"1-120" or "F180-F19F" (what a sweep tried) as the set of numbers."""
    if not text:
        return set()
    lo, _, hi = text.partition("-")
    return set(range(int(lo, base), int(hi or lo, base) + 1))


def _compare_sweeps(old: dict, new: dict) -> list[str]:
    """Two sweeps of the same module: what appeared, disappeared or changed value, over the part both
    tried. Measuring block values are live data: most of them differ between any two sweeps."""
    t = old.get("target")
    if t != new.get("target") or old.get("protocol") != new.get("protocol"):
        raise ValueError(f"Can't compare a sweep of {t} with a sweep of {new.get('target')}: not the same module")
    tp20 = old.get("protocol") == SWEEP_TP20
    both = _span(old.get("tried"), 10 if tp20 else 16) & _span(new.get("tried"), 10 if tp20 else 16)
    out = []
    if old.get("tried") != new.get("tried"):
        out.append(f"{t}: the sweeps did not try the same range ({old.get('tried') or 'nothing'}, then "
                   f"{new.get('tried') or 'nothing'}): only what both tried is compared")
    return out + (_tp20_changes(t, old, new, both) if tp20 else _uds_changes(t, old, new, both))


def _uds_changes(t: str, old: dict, new: dict, both: set[int]) -> list[str]:
    before = {int(e["did"], 16): e for e in old.get("identifiers", [])}
    after = {int(e["did"], 16): e for e in new.get("identifiers", [])}
    out = []
    for did in sorted((set(before) | set(after)) & both):
        a, b = before.get(did), after.get(did)
        name = (a or b).get("name") or "-"
        if a is None or b is None:
            out.append(f"{t} {did:04X} {name}: {'new' if a is None else 'no longer answers'}")
        elif a.get("hex") != b.get("hex"):
            hidden = a.get("vin") or b.get("vin") or looks_like_vin(a.get("text")) or looks_like_vin(b.get("text"))
            key = "text" if a.get("text") != b.get("text") else "hex"
            out.append(f"{t} {did:04X} {name}: " + (NOT_SHOWN if hidden else f"{a.get(key)!r} -> {b.get(key)!r}"))
    return out


def _field(f: dict | None) -> str:
    return "(none)" if f is None else f"{f.get('text')} [id {f['id']} a=0x{f['a']:02X} b=0x{f['b']:02X}]"


def _tp20_changes(t: str, old: dict, new: dict, both: set[int]) -> list[str]:
    out = []
    a, b = old.get("identification") or {}, new.get("identification") or {}
    withheld = {*old.get("vin_fields", []), *new.get("vin_fields", [])}
    for key in dict.fromkeys([*a, *b]):
        if a.get(key) != b.get(key):
            hidden = key in withheld or looks_like_vin(a.get(key)) or looks_like_vin(b.get(key))
            out.append(f"{t} {key}: " + (NOT_SHOWN if hidden else f"{a.get(key)!r} -> {b.get(key)!r}"))
    a = {d["code"]: d["status"] for d in old.get("dtcs") or []}
    b = {d["code"]: d["status"] for d in new.get("dtcs") or []}
    for code in sorted(set(a) | set(b)):
        if code not in a or code not in b:
            out.append(f"{t} code {code:05d}: {'new' if code not in a else 'gone'}")
        elif a[code] != b[code]:
            out.append(f"{t} code {code:05d}: status 0x{a[code]:02X} -> 0x{b[code]:02X}")
    a = {g["group"]: g["fields"] for g in old.get("groups", [])}
    b = {g["group"]: g["fields"] for g in new.get("groups", [])}
    hidden = (old.get("vin_in_groups") or new.get("vin_in_groups")
              or spells_vin(old.get("groups", [])) or spells_vin(new.get("groups", [])))
    raw = lambda f: f and (f["id"], f["a"], f["b"])
    for group in sorted((set(a) | set(b)) & both):
        if group not in a or group not in b:
            out.append(f"{t} group {group:03d}: {'new' if group not in a else 'no longer answers'}")
            continue
        fa, fb = a[group], b[group]
        for i in range(max(len(fa), len(fb))):
            x, y = (fa[i] if i < len(fa) else None), (fb[i] if i < len(fb) else None)
            if raw(x) != raw(y):
                out.append(f"{t} group {group:03d} field {i + 1}: "
                           + (NOT_SHOWN if hidden else f"{_field(x)} -> {_field(y)}"))
    return out
