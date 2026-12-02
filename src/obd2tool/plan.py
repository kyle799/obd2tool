"""Plans for hardware state changes (ADR-0007 section 3; format in ADR-0009): the file format, its
validation, the SHA-256 digest and the confirmation bound to it.

Offline only. Nothing here talks to an adapter and there is no runner yet. `CAPABILITIES` is empty: no
write operation is registered, so no plan validates outside the tests. Registering one needs its own ADR.

A plan is a JSON object:

    kind "plan", format 1, name (slug), capability, class ("W1" | "W2"),
    target        {vehicle, access, protocol, address, identity {field: value, ...}}
    preconditions {engine "off" | "idle", stationary true, min_voltage}
    backup        [{what, request}]            reads saved before anything changes
    steps         [{request, expect, effect, lasting?, artifact?}]   sent in order, nothing else is
    artifacts     [{name, sha256, bytes}]      payloads the steps refer to (required for W2)
    readback      [{request, expect}]          reads that prove the result
    recovery      ["...", ...]                 what to do if a step fails
    notes         optional text

Requests and expected answers are hex strings ("14 FF FF FF"). `expect` is the prefix the answer must
start with.
"""

import hashlib
import json
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path

from obd2tool import safety
from obd2tool.errors import PlanRejected, WriteBlocked

FORMAT = 1
CLASSES = ("W1", "W2")
ACCESS_METHODS = ("obd-port", "gateway-bypass", "bench", "simulator")  # docs/access-methods.md
READ_GUARDS = {
    "obd": lambda payload: safety.check_obd_request(payload[0]),
    "uds": safety.check_uds_request,
    "kwp-tp20": safety.check_kwp_request,
}
CONFIRMATION_MAX_AGE_S = 900


@dataclass(frozen=True)
class Capability:
    """One registered state-changing operation: its class and the services its steps may use."""
    name: str
    cls: str
    restricted_operation: str  # RO-n in docs/restricted-operations.md
    services: dict[str, frozenset[int]] = field(default_factory=dict)  # protocol -> service ids


# Empty on purpose. Each entry is added by that operation's own ADR.
CAPABILITIES: dict[str, Capability] = {}

_TOP = {"kind": str, "format": int, "name": str, "capability": str, "class": str, "target": dict,
        "preconditions": dict, "backup": list, "steps": list, "readback": list, "recovery": list}
_TOP_OPTIONAL = {"artifacts": list, "notes": str}
_TARGET = {"vehicle": str, "access": str, "protocol": str, "address": str, "identity": dict}
_PRECONDITIONS = {"engine": str, "stationary": bool, "min_voltage": (int, float)}
_NAME = re.compile(r"[a-z0-9][a-z0-9-]{2,63}")
_SHA256 = re.compile(r"[0-9a-f]{64}")


def load(path: str | Path) -> dict:
    doc = json.loads(Path(path).read_text())
    if not isinstance(doc, dict) or doc.get("kind") != "plan":
        raise ValueError(f"{path} is not a plan")
    return doc


def digest(doc: dict) -> str:
    """SHA-256 of the plan's canonical JSON: any change to its content changes it, formatting doesn't."""
    return hashlib.sha256(_canonical(doc)).hexdigest()


def _canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _hex(text) -> bytes | None:
    try:
        return bytes.fromhex(text) or None
    except (ValueError, TypeError):
        return None


def _shape(obj: dict, required: dict, optional: dict, where: str, errors: list[str]) -> bool:
    ok = True
    for key, kind in required.items():
        if key not in obj:
            errors.append(f"{where}: missing '{key}'")
            ok = False
    for key, value in obj.items():
        kind = required.get(key) or optional.get(key)
        if kind is None:
            errors.append(f"{where}: unknown field '{key}'")
            ok = False
        elif not isinstance(value, kind) or (kind is not bool and isinstance(value, bool)):
            errors.append(f"{where}: '{key}' has the wrong type")
            ok = False
    return ok


def _is_read(protocol: str, payload: bytes) -> bool:
    try:
        READ_GUARDS[protocol](payload)
        return True
    except WriteBlocked:
        return False


def validate(doc: dict, capabilities: dict[str, Capability] | None = None) -> list[str]:
    """Everything wrong with a plan, as lines for people. Empty means it may be shown for confirmation."""
    capabilities = CAPABILITIES if capabilities is None else capabilities
    errors: list[str] = []
    if not _shape(doc, _TOP, _TOP_OPTIONAL, "plan", errors):
        return errors
    if doc["kind"] != "plan" or doc["format"] != FORMAT:
        return [f"plan: not a format {FORMAT} plan"]
    if not _NAME.fullmatch(doc["name"]):
        errors.append("plan: 'name' must be 3-64 characters of a-z, 0-9 and '-'")

    cap = capabilities.get(doc["capability"])
    if cap is None:
        errors.append(f"plan: capability '{doc['capability']}' is not registered")
    if doc["class"] not in CLASSES:
        errors.append(f"plan: class must be one of {', '.join(CLASSES)}")
    elif cap and cap.cls != doc["class"]:
        errors.append(f"plan: capability '{cap.name}' is class {cap.cls}, the plan says {doc['class']}")

    target, protocol = doc["target"], None
    if _shape(target, _TARGET, {}, "target", errors):
        if target["access"] not in ACCESS_METHODS:
            errors.append(f"target: access must be one of {', '.join(ACCESS_METHODS)}")
        if target["protocol"] in READ_GUARDS:
            protocol = target["protocol"]
        else:
            errors.append(f"target: protocol must be one of {', '.join(READ_GUARDS)}")
        if _hex(target["address"]) is None and not re.fullmatch(r"[0-9A-Fa-f]{2,8}", target["address"]):
            errors.append("target: address must be hex")
        ident = target["identity"]
        if not ident or not all(isinstance(k, str) and isinstance(v, str) and v for k, v in ident.items()):
            errors.append("target: identity needs at least one field, each a non-empty string")

    pre = doc["preconditions"]
    if _shape(pre, _PRECONDITIONS, {}, "preconditions", errors):
        if pre["engine"] not in ("off", "idle"):
            errors.append("preconditions: engine must be 'off' or 'idle'")
        if pre["stationary"] is not True:
            errors.append("preconditions: stationary must be true")
        if pre["min_voltage"] <= 0:
            errors.append("preconditions: min_voltage must be above 0")

    artifacts = {}
    for i, art in enumerate(doc.get("artifacts", []), 1):
        where = f"artifact {i}"
        if not isinstance(art, dict) or not _shape(art, {"name": str, "sha256": str, "bytes": int}, {}, where, errors):
            if not isinstance(art, dict):
                errors.append(f"{where}: must be an object")
            continue
        if not _SHA256.fullmatch(art["sha256"]):
            errors.append(f"{where}: sha256 must be 64 lower-case hex digits")
        if art["bytes"] <= 0:
            errors.append(f"{where}: bytes must be above 0")
        if art["name"] in artifacts:
            errors.append(f"{where}: duplicate name '{art['name']}'")
        artifacts[art["name"]] = art

    def reads(key: str, fields: dict) -> None:
        for i, item in enumerate(doc[key], 1):
            where = f"{key} {i}"
            if not isinstance(item, dict):
                errors.append(f"{where}: must be an object")
                continue
            if not _shape(item, fields, {}, where, errors):
                continue
            payload = _hex(item["request"])
            if payload is None:
                errors.append(f"{where}: request must be hex")
            elif protocol and not _is_read(protocol, payload):
                errors.append(f"{where}: request {item['request']} is not a read on the read allowlist")
            if "expect" in item and _hex(item["expect"]) is None:
                errors.append(f"{where}: expect must be hex")

    reads("backup", {"what": str, "request": str})
    reads("readback", {"request": str, "expect": str})

    if not doc["steps"]:
        errors.append("plan: no steps")
    used = set()
    for i, step in enumerate(doc["steps"], 1):
        where = f"step {i}"
        if not isinstance(step, dict):
            errors.append(f"{where}: must be an object")
            continue
        if not _shape(step, {"request": str, "expect": str, "effect": str},
                      {"lasting": str, "artifact": str}, where, errors):
            continue
        payload = _hex(step["request"])
        if payload is None:
            errors.append(f"{where}: request must be hex")
        elif cap and protocol and not (payload[0] in cap.services.get(protocol, ()) or _is_read(protocol, payload)):
            errors.append(f"{where}: service 0x{payload[0]:02X} is not part of capability '{cap.name}' on {protocol}")
        if _hex(step["expect"]) is None:
            errors.append(f"{where}: expect must be hex")
        if not step["effect"].strip():
            errors.append(f"{where}: effect must say what the request does")
        if "artifact" in step:
            used.add(step["artifact"])
            if step["artifact"] not in artifacts:
                errors.append(f"{where}: artifact '{step['artifact']}' is not listed")
    for name in artifacts.keys() - used:
        errors.append(f"artifact '{name}': no step uses it")

    if not doc["backup"]:
        errors.append("plan: no backup (the state read and saved before the change)")
    if not doc["readback"]:
        errors.append("plan: no readback")
    if not doc["recovery"] or not all(isinstance(s, str) and s.strip() for s in doc["recovery"]):
        errors.append("plan: recovery must list at least one step, each as text")
    if doc["class"] == "W2" and not artifacts:
        errors.append("plan: a W2 plan names the artifact it programs, with its SHA-256")
    return errors


def describe(doc: dict) -> list[str]:
    """What the owner is shown before confirming: the target, every request, the lasting effects, the digest."""
    t, pre = doc["target"], doc["preconditions"]
    out = [
        f"Plan {doc['name']}: {doc['capability']} (class {doc['class']})",
        f"Target: {t['vehicle']}, {t['protocol']} address {t['address']}, through {t['access']}",
        f"Module must report: {', '.join(sorted(t['identity']))}",
        f"Preconditions: engine {pre['engine']}, stationary, at least {pre['min_voltage']} V",
        "Saved first:",
        *[f"  {b['request']}  {b['what']}" for b in doc["backup"]],
        "Sent, in this order:",
    ]
    for i, s in enumerate(doc["steps"], 1):
        art = f" [artifact {s['artifact']}]" if "artifact" in s else ""
        out.append(f"  {i}. {s['request']}{art}  {s['effect']}")
    lasting = [s["lasting"] for s in doc["steps"] if s.get("lasting")]
    if lasting:
        out += ["Lasting effects:", *[f"  {x}" for x in lasting]]
    for a in doc.get("artifacts", []):
        out.append(f"Artifact {a['name']}: {a['bytes']} bytes, SHA-256 {a['sha256']}")
    out += ["Checked after:", *[f"  {r['request']} must answer {r['expect']}" for r in doc["readback"]],
            "If a step fails:", *[f"  {x}" for x in doc["recovery"]],
            f"SHA-256 {digest(doc)}"]
    return out


def identity_mismatches(doc: dict, live_identity: dict) -> list[str]:
    """Identity fields the live module doesn't match. Names only: a value may be a VIN."""
    return sorted(k for k, v in doc["target"]["identity"].items() if live_identity.get(k) != v)


def new_session() -> str:
    """An id for one execution session. A confirmation is good only inside the session it was given in."""
    return secrets.token_hex(8)


def confirm(doc: dict, typed_name: str, live_identity: dict, session: str, now: float,
            capabilities: dict[str, Capability] | None = None) -> dict:
    """The owner's confirmation of one run: bound to the plan's digest, the live target and the session."""
    errors = validate(doc, capabilities)
    if errors:
        raise PlanRejected("The plan is not valid: " + "; ".join(errors))
    wrong = identity_mismatches(doc, live_identity)
    if wrong:
        raise PlanRejected(f"The module is not the plan's target: {', '.join(wrong)} differ.")
    if typed_name != doc["name"]:
        raise PlanRejected("Not confirmed: the plan's name was not typed exactly.")
    return {"kind": "confirmation", "plan": doc["name"], "plan_sha256": digest(doc),
            "identity_sha256": hashlib.sha256(_canonical(live_identity)).hexdigest(),
            "session": session, "time": now}


def check_confirmation(doc: dict, confirmation: dict, live_identity: dict, session: str, now: float,
                       capabilities: dict[str, Capability] | None = None) -> None:
    """Raise PlanRejected unless this confirmation covers this plan, this module and this session, now.
    The runner calls it immediately before the first request and uses a confirmation once."""
    errors = validate(doc, capabilities)
    if errors:
        raise PlanRejected("The plan is not valid: " + "; ".join(errors))
    if confirmation.get("kind") != "confirmation" or confirmation.get("plan_sha256") != digest(doc):
        raise PlanRejected("The plan changed after it was confirmed, or this confirmation is for another plan.")
    wrong = identity_mismatches(doc, live_identity)
    if wrong:
        raise PlanRejected(f"The module is not the plan's target: {', '.join(wrong)} differ.")
    if confirmation.get("identity_sha256") != hashlib.sha256(_canonical(live_identity)).hexdigest():
        raise PlanRejected("The module's identity changed since the confirmation.")
    if confirmation.get("session") != session:
        raise PlanRejected("The confirmation belongs to another session.")
    age = now - confirmation.get("time", 0)
    if not 0 <= age <= CONFIRMATION_MAX_AGE_S:
        raise PlanRejected("The confirmation has expired.")
