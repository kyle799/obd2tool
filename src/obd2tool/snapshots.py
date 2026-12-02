"""ECU identity snapshots (`ecus --save`) and comparing two of them, offline. A changed calibration ID or
CVN means a reflash; a changed VIN or a new/missing ECU suggests a module was replaced. This is part of the
provenance record ADR-0007 relies on; it reads files only and never talks to a vehicle.

Values that identify the vehicle (the VIN) are never printed: only that they changed.
"""

import json
from pathlib import Path


def load(path: str | Path) -> dict:
    doc = json.loads(Path(path).read_text())
    if doc.get("kind") != "ecu-identity":
        raise ValueError(f"{path} is not an ECU identity snapshot (from `ecus --save`)")
    return doc


def compare(old: dict, new: dict) -> list[str]:
    """Differences per ECU, as lines for people. Empty if nothing changed."""
    before = {e["can_id"]: e for e in old["ecus"]}
    after = {e["can_id"]: e for e in new["ecus"]}
    out = []
    for can_id in sorted(set(before) | set(after)):
        a, b = before.get(can_id), after.get(can_id)
        if a is None:
            out.append(f"ECU {can_id}: new ({b.get('name') or 'no name'})")
            continue
        if b is None:
            out.append(f"ECU {can_id}: no longer answers ({a.get('name') or 'no name'})")
            continue
        for field, label in (("name", "name"), ("calibration_ids", "calibration IDs"), ("cvns", "CVNs")):
            if a.get(field) != b.get(field):
                out.append(f"ECU {can_id}: {label} {a.get(field)} -> {b.get(field)}")
        if a.get("vin") != b.get("vin"):
            out.append(f"ECU {can_id}: VIN changed (values not shown)")
    return out
