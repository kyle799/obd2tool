"""Snapshots (`ecus --save`, `modules --save`) and comparing two of the same kind, offline. A changed
calibration ID, CVN or software version means a reflash; a changed VIN or serial, or a new or missing
module, suggests a module was replaced. This is part of the provenance record ADR-0007 relies on; it
reads files only and never talks to a vehicle.

Values that identify the vehicle (the VIN) are never printed: only that they changed.
"""

import json
from pathlib import Path

KINDS = {"ecu-identity": ("ecus", "can_id"), "module-scan": ("modules", "id")}


def load(path: str | Path) -> dict:
    doc = json.loads(Path(path).read_text())
    if doc.get("kind") not in KINDS:
        raise ValueError(f"{path} is not a snapshot (from `ecus --save` or `modules --save`)")
    return doc


def compare(old: dict, new: dict) -> list[str]:
    """Differences per ECU or module, as lines for people. Empty if nothing changed."""
    if old.get("kind") != new.get("kind"):
        raise ValueError(f"Can't compare a {old.get('kind')} snapshot with a {new.get('kind')} one")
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
