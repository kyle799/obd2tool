"""Plans for hardware state changes (ADR-0007 section 3; format 1 in ADR-0009, format 2 in ADR-0043): the
file format, its validation, the SHA-256 digest and the confirmation bound to it.

Offline only. Nothing here talks to an adapter; the runner for format 2 is flash.py. `CAPABILITIES` holds
one entry, `programming` (ADR-0043), whose plans are format 2. Registering another needs its own ADR.

A format 1 plan is a JSON object:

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

A format 2 plan (ADR-0043) is one UDS programming run. Its requests follow from the plan and the images it
names by SHA-256, so the digest covers every byte that will be sent:

    kind "plan", format 2, name, capability "programming", class "W2",
    target        {vehicle, access, protocol "uds", tx, rx, identity {"F187": "...", "F189": "...", ...}}
    preconditions {engine, stationary true, min_voltage}
    sequence      {security {level, algorithm}, erase_routine "FF00", check {routine, data, expect},
                   reset "01", pre_check? {routine, data, expect}, tester_present_s?, reset_wait_s?,
                   erase_timeout_ms?, check_timeout_ms?, transfer_timeout_ms?, max_block_length?}
    blocks        [{name, file, sha256, bytes, address, data_format, address_and_length_format, erase?}]
    backup?       {method "upload" | "read-memory", session "programming" | "extended", security bool,
                   address_and_length_format, data_format, chunk?, ranges [{address, size}]}
    verify?       "upload" | "read-memory" | "none"
    identity_after?  {"F189": "...", ...}
    recovery      ["...", ...]
    notes?

Identity keys are UDS data identifiers (4 hex digits) read with 22; values are compared as text. Addresses
and sizes are hex strings; `file` is relative to the plan file's folder.
"""

import hashlib
import json
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path

from obd2tool import keys, safety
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
    plan_format: int = 1


# Each entry is added by that operation's own ADR.
CAPABILITIES: dict[str, Capability] = {
    # ADR-0043: the UDS programming runner (flash.py); every request it sends also passes safety's
    # `programming` list, which validate_flash checks.
    "programming": Capability("programming", "W2", "RO-8",
                              {"uds": frozenset({0x10, 0x11, 0x23, 0x27, 0x31, 0x34, 0x35, 0x36, 0x37})}, 2),
}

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
    if isinstance(doc, dict) and doc.get("format") == 2:
        return validate_flash(doc, capabilities)
    errors: list[str] = []
    if not _shape(doc, _TOP, _TOP_OPTIONAL, "plan", errors):
        return errors
    if doc["kind"] != "plan" or doc["format"] != FORMAT:
        return [f"plan: not a format {FORMAT} plan"]
    cap = capabilities.get(doc["capability"])
    if cap is not None and cap.plan_format != FORMAT:
        return [f"plan: capability '{cap.name}' uses format {cap.plan_format} plans"]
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
    if doc.get("format") == 2:
        return describe_flash(doc)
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
            capabilities: dict[str, Capability] | None = None, allow_mismatch: bool = False) -> dict:
    """The owner's confirmation of one run: bound to the plan's digest, the live target and the session.
    `typed_name` is the plan's name typed exactly or, since ADR-0043, the plan's full SHA-256.
    `allow_mismatch`: the owner's `--force` on a module whose identity differs (ADR-0031, ADR-0043); the
    confirmation is still bound to the identity the module reports now."""
    errors = validate(doc, capabilities)
    if errors:
        raise PlanRejected("The plan is not valid: " + "; ".join(errors))
    wrong = identity_mismatches(doc, live_identity)
    if wrong and not allow_mismatch:
        raise PlanRejected(f"The module is not the plan's target: {', '.join(wrong)} differ.")
    if typed_name.strip() not in (doc["name"], digest(doc)):
        raise PlanRejected("Not confirmed: the plan's name was not typed exactly, nor its SHA-256 given.")
    return {"kind": "confirmation", "plan": doc["name"], "plan_sha256": digest(doc),
            "identity_sha256": hashlib.sha256(_canonical(live_identity)).hexdigest(),
            "session": session, "time": now}


def check_confirmation(doc: dict, confirmation: dict, live_identity: dict, session: str, now: float,
                       capabilities: dict[str, Capability] | None = None, allow_mismatch: bool = False) -> None:
    """Raise PlanRejected unless this confirmation covers this plan, this module and this session, now.
    The runner calls it immediately before the first request and uses a confirmation once."""
    errors = validate(doc, capabilities)
    if errors:
        raise PlanRejected("The plan is not valid: " + "; ".join(errors))
    if confirmation.get("kind") != "confirmation" or confirmation.get("plan_sha256") != digest(doc):
        raise PlanRejected("The plan changed after it was confirmed, or this confirmation is for another plan.")
    wrong = identity_mismatches(doc, live_identity)
    if wrong and not allow_mismatch:
        raise PlanRejected(f"The module is not the plan's target: {', '.join(wrong)} differ.")
    if confirmation.get("identity_sha256") != hashlib.sha256(_canonical(live_identity)).hexdigest():
        raise PlanRejected("The module's identity changed since the confirmation.")
    if confirmation.get("session") != session:
        raise PlanRejected("The confirmation belongs to another session.")
    age = now - confirmation.get("time", 0)
    if not 0 <= age <= CONFIRMATION_MAX_AGE_S:
        raise PlanRejected("The confirmation has expired.")


# --- format 2: one UDS programming run (ADR-0043) ---

_F2_TOP = {"kind": str, "format": int, "name": str, "capability": str, "class": str, "target": dict,
           "preconditions": dict, "sequence": dict, "blocks": list, "recovery": list}
_F2_TOP_OPTIONAL = {"backup": dict, "verify": str, "identity_after": dict, "notes": str}
_F2_TARGET = {"vehicle": str, "access": str, "protocol": str, "tx": str, "rx": str, "identity": dict}
_F2_SEQUENCE = {"security": dict, "erase_routine": str, "check": dict, "reset": str}
_F2_SEQUENCE_OPTIONAL = {"pre_check": dict, "tester_present_s": (int, float), "reset_wait_s": (int, float),
                         "erase_timeout_ms": int, "check_timeout_ms": int, "transfer_timeout_ms": int,
                         "max_block_length": int}
_F2_ROUTINE = {"routine": str, "data": str, "expect": str}
_F2_BLOCK = {"name": str, "file": str, "sha256": str, "bytes": int, "address": str, "data_format": str,
             "address_and_length_format": str}
_F2_BACKUP = {"method": str, "session": str, "security": bool, "address_and_length_format": str,
              "data_format": str, "ranges": list}
_DID = re.compile(r"[0-9A-Fa-f]{4}")
READ_METHODS = ("upload", "read-memory")
BACKUP_SESSIONS = ("programming", "extended")
PROGRAMMING_GRANT = safety.Grant("programming", "plan-check", float("inf"))


def _hexbytes(text) -> bytes | None:
    """Hex text to bytes; "" is b"" (an empty option record); None if it is not hex."""
    try:
        return bytes.fromhex(text)
    except (ValueError, TypeError):
        return None


def memory_record(alfid: int, address: int, size: int) -> bytes:
    """addressAndLengthFormatIdentifier, memoryAddress, memorySize (ISO 14229-1): the low nibble of the
    identifier is the address's length in bytes, the high nibble the size's."""
    a_len, s_len = alfid & 0x0F, alfid >> 4
    if not (1 <= a_len <= 5 and 1 <= s_len <= 4):
        raise ValueError(f"address and length format {alfid:02X}: lengths must be 1-5 and 1-4 bytes")
    if address < 0 or size <= 0 or address >= 1 << (8 * a_len) or size >= 1 << (8 * s_len):
        raise ValueError(f"address {address:X} or size {size:X} does not fit format {alfid:02X}")
    return bytes([alfid]) + address.to_bytes(a_len, "big") + size.to_bytes(s_len, "big")


def flash_block_requests(seq: dict, block: dict) -> dict[str, bytes]:
    """The fixed requests for one block: its erase and its RequestDownload."""
    alfid, address = int(block["address_and_length_format"], 16), int(block["address"], 16)
    record = memory_record(alfid, address, block["bytes"])
    erase_data = bytes.fromhex(block["erase"]) if "erase" in block else record
    return {"erase": b"\x31\x01" + bytes.fromhex(seq["erase_routine"]) + erase_data,
            "download": b"\x34" + bytes.fromhex(block["data_format"]) + record}


def verify_request(doc: dict, block: dict) -> bytes:
    """The first read-back request of a block: RequestUpload (35) or ReadMemoryByAddress (23)."""
    record = memory_record(int(block["address_and_length_format"], 16), int(block["address"], 16), block["bytes"])
    return (b"\x35" + bytes.fromhex(block["data_format"]) + record) if doc["verify"] == "upload" else b"\x23" + record


def flash_requests(doc: dict) -> list[tuple[str, bytes]]:
    """Every request of a format 2 plan that is known before the module answers (the key and the data
    blocks depend on the seed and the module's block length), in order."""
    seq = doc["sequence"]
    out: list[tuple[str, bytes]] = [(f"identity {d}", bytes.fromhex("22" + d)) for d in doc["target"]["identity"]]
    out.append(("extended session", b"\x10\x03"))
    if "pre_check" in seq:
        pc = seq["pre_check"]
        out.append(("pre-check routine", b"\x31\x01" + bytes.fromhex(pc["routine"] + pc["data"])))
    level = seq["security"]["level"]
    out += [("programming session", b"\x10\x02"), ("security access: seed", bytes([0x27, level]))]
    for block in doc["blocks"]:
        reqs = flash_block_requests(seq, block)
        out += [(f"erase '{block['name']}'", reqs["erase"]),
                (f"request download '{block['name']}'", reqs["download"]), ("request transfer exit", b"\x37")]
    ck = seq["check"]
    out.append(("check routine", b"\x31\x01" + bytes.fromhex(ck["routine"] + ck["data"])))
    if doc.get("verify", "none") != "none":
        out += [(f"verify '{b['name']}'", verify_request(doc, b)) for b in doc["blocks"]]
    out.append(("ECU reset", b"\x11" + bytes.fromhex(seq["reset"])))
    return out


def _routine_ok(r: dict, where: str, errors: list[str]) -> bool:
    if not _shape(r, _F2_ROUTINE, {}, where, errors):
        return False
    ok = True
    if not re.fullmatch(r"[0-9A-Fa-f]{4}", r["routine"]):
        errors.append(f"{where}: routine must be 4 hex digits")
        ok = False
    if _hexbytes(r["data"]) is None or _hexbytes(r["expect"]) is None:
        errors.append(f"{where}: data and expect must be hex (may be empty)")
        ok = False
    return ok


def validate_flash(doc: dict, capabilities: dict[str, Capability] | None = None) -> list[str]:
    """Everything wrong with a format 2 plan (ADR-0043). The images are checked against their SHA-256 by
    the runner, which has the files; here only the plan."""
    capabilities = CAPABILITIES if capabilities is None else capabilities
    errors: list[str] = []
    if not _shape(doc, _F2_TOP, _F2_TOP_OPTIONAL, "plan", errors):
        return errors
    if doc["kind"] != "plan":
        return ["plan: not a plan"]
    if not _NAME.fullmatch(doc["name"]):
        errors.append("plan: 'name' must be 3-64 characters of a-z, 0-9 and '-'")
    cap = capabilities.get(doc["capability"])
    if cap is None:
        errors.append(f"plan: capability '{doc['capability']}' is not registered")
    elif cap.plan_format != 2:
        errors.append(f"plan: capability '{cap.name}' uses format {cap.plan_format} plans")
    if doc["class"] != "W2":
        errors.append("plan: a format 2 plan is class W2")

    t = doc["target"]
    if _shape(t, _F2_TARGET, {}, "target", errors):
        if t["access"] not in ACCESS_METHODS:
            errors.append(f"target: access must be one of {', '.join(ACCESS_METHODS)}")
        if t["protocol"] != "uds":
            errors.append("target: protocol must be uds")
        for key in ("tx", "rx"):
            if not re.fullmatch(r"[0-9A-Fa-f]{3}|[0-9A-Fa-f]{8}", t[key]):
                errors.append(f"target: {key} must be a CAN id, 3 or 8 hex digits")
        ident = t["identity"]
        if not ident or not all(isinstance(k, str) and _DID.fullmatch(k) and isinstance(v, str) and v
                                for k, v in ident.items()):
            errors.append("target: identity needs at least one data identifier (4 hex digits) with its text")

    pre = doc["preconditions"]
    if _shape(pre, _PRECONDITIONS, {}, "preconditions", errors):
        if pre["engine"] not in ("off", "idle"):
            errors.append("preconditions: engine must be 'off' or 'idle'")
        if pre["stationary"] is not True:
            errors.append("preconditions: stationary must be true")
        if pre["min_voltage"] <= 0:
            errors.append("preconditions: min_voltage must be above 0")

    seq = doc["sequence"]
    seq_ok = _shape(seq, _F2_SEQUENCE, _F2_SEQUENCE_OPTIONAL, "sequence", errors)
    if seq_ok:
        sec = seq["security"]
        if _shape(sec, {"level": int, "algorithm": str}, {}, "sequence.security", errors):
            if not (1 <= sec["level"] <= 0x7D and sec["level"] % 2 == 1):
                errors.append("sequence.security: level must be odd, 01-7D (the seed request)")
            if sec["algorithm"] not in keys.ALGORITHMS:
                errors.append(f"sequence.security: no key algorithm '{sec['algorithm']}' in keys.py")
        else:
            seq_ok = False
        seq_ok = _routine_ok(seq["check"], "sequence.check", errors) and seq_ok
        if "pre_check" in seq:
            seq_ok = _routine_ok(seq["pre_check"], "sequence.pre_check", errors) and seq_ok
        if not re.fullmatch(r"[0-9A-Fa-f]{4}", seq["erase_routine"]):
            errors.append("sequence: erase_routine must be 4 hex digits")
            seq_ok = False
        if not re.fullmatch(r"[0-9A-Fa-f]{2}", seq["reset"]):
            errors.append("sequence: reset must be one hex byte")
            seq_ok = False
        for key in ("tester_present_s", "reset_wait_s", "erase_timeout_ms", "check_timeout_ms",
                    "transfer_timeout_ms"):
            if key in seq and seq[key] < 0:
                errors.append(f"sequence: {key} must not be negative")
        if "max_block_length" in seq and not 3 <= seq["max_block_length"] <= 4095:
            errors.append("sequence: max_block_length must be 3-4095 (bytes of one 36 request)")

    blocks_ok, names, spans = True, set(), []
    if not doc["blocks"]:
        errors.append("plan: no blocks (the images to program)")
    for i, b in enumerate(doc["blocks"], 1):
        where = f"block {i}"
        if not isinstance(b, dict):
            errors.append(f"{where}: must be an object")
            blocks_ok = False
            continue
        if not _shape(b, _F2_BLOCK, {"erase": str}, where, errors):
            blocks_ok = False
            continue
        if b["name"] in names:
            errors.append(f"{where}: duplicate name '{b['name']}'")
        names.add(b["name"])
        if not _SHA256.fullmatch(b["sha256"]):
            errors.append(f"{where}: sha256 must be 64 lower-case hex digits")
        if not b["file"] or Path(b["file"]).is_absolute() or ".." in Path(b["file"]).parts:
            errors.append(f"{where}: file must be a name relative to the plan's folder")
        if not re.fullmatch(r"[0-9A-Fa-f]{1,10}", b["address"]) \
                or not re.fullmatch(r"[0-9A-Fa-f]{2}", b["data_format"]) \
                or not re.fullmatch(r"[0-9A-Fa-f]{2}", b["address_and_length_format"]) \
                or ("erase" in b and _hexbytes(b["erase"]) is None):
            errors.append(f"{where}: address, data_format, address_and_length_format and erase must be hex")
            blocks_ok = False
            continue
        try:
            memory_record(int(b["address_and_length_format"], 16), int(b["address"], 16), b["bytes"])
        except ValueError as e:
            errors.append(f"{where}: {e}")
            blocks_ok = False
            continue
        start = int(b["address"], 16)
        spans.append((start, start + b["bytes"], b["name"]))
    spans.sort()
    for (_, e1, n1), (s2, _, n2) in zip(spans, spans[1:]):
        if s2 < e1:
            errors.append(f"blocks '{n1}' and '{n2}' overlap")

    if "backup" in doc:
        bk = doc["backup"]
        if _shape(bk, _F2_BACKUP, {"chunk": int}, "backup", errors):
            if bk["method"] not in READ_METHODS:
                errors.append(f"backup: method must be one of {', '.join(READ_METHODS)}")
            if bk["session"] not in BACKUP_SESSIONS:
                errors.append(f"backup: session must be one of {', '.join(BACKUP_SESSIONS)}")
            if not bk["ranges"]:
                errors.append("backup: no ranges")
            for j, r in enumerate(bk["ranges"], 1):
                where = f"backup range {j}"
                if not isinstance(r, dict) or not _shape(r, {"address": str, "size": str}, {}, where, errors):
                    continue
                try:
                    memory_record(int(bk["address_and_length_format"], 16), int(r["address"], 16), int(r["size"], 16))
                except ValueError as e:
                    errors.append(f"{where}: {e}")
    if doc.get("verify", "none") not in ("none", *READ_METHODS):
        errors.append("plan: verify must be none, upload or read-memory")
    after = doc.get("identity_after", {})
    if not all(isinstance(k, str) and _DID.fullmatch(k) and isinstance(v, str) and v for k, v in after.items()):
        errors.append("identity_after: data identifiers (4 hex digits) with their text")
    if not doc["recovery"] or not all(isinstance(s, str) and s.strip() for s in doc["recovery"]):
        errors.append("plan: recovery must list at least one step, each as text")

    if not errors and seq_ok and blocks_ok:
        for what, payload in flash_requests(doc):
            try:
                safety.check_uds_request(payload, PROGRAMMING_GRANT)
            except WriteBlocked:
                errors.append(f"{what}: request {payload.hex(' ').upper()} is not covered by capability "
                              "'programming' (safety.py)")
    return errors


def describe_flash(doc: dict) -> list[str]:
    """A format 2 plan as the owner sees it before confirming: target, every request, effects, digest."""
    t, pre, seq = doc["target"], doc["preconditions"], doc["sequence"]
    sec, ck = seq["security"], seq["check"]
    h = lambda b: b.hex(" ").upper()
    out = [
        f"Plan {doc['name']}: {doc['capability']} (class {doc['class']}, format 2)",
        f"Target: {t['vehicle']}, UDS module {t['tx'].upper()}/{t['rx'].upper()}, through {t['access']}",
        f"Module must report: {', '.join(sorted(k.upper() for k in t['identity']))}",
        f"Preconditions: engine {pre['engine']}, stationary, at least {pre['min_voltage']} V",
        "Sent, in this order:",
    ]
    n = 0

    def line(req: str, what: str) -> None:
        nonlocal n
        n += 1
        out.append(f"  {n:2}. {req:34} {what}")

    ident = ", ".join(f"22 {d.upper()}" for d in t["identity"])
    line(ident, "read the identity (must match)")
    line("10 03", "extended session")
    if "pre_check" in seq:
        pc = seq["pre_check"]
        line(h(b"\x31\x01" + bytes.fromhex(pc["routine"] + pc["data"])),
             f"pre-check routine; its answer must start {pc['expect'].upper() or '(anything)'}")
    line("10 02", "programming session")
    line(f"27 {sec['level']:02X}, 27 {sec['level'] + 1:02X} <key>",
         f"security access; the key from algorithm '{sec['algorithm']}' (keys.py)")
    for b in doc["blocks"]:
        reqs = flash_block_requests(seq, b)
        start = int(b["address"], 16)
        out.append(f"  block '{b['name']}': {b['file']}, {b['bytes']} bytes at 0x{start:X}-0x{start + b['bytes'] - 1:X},"
                   f" SHA-256 {b['sha256']}")
        line(h(reqs["erase"]), "erase memory")
        line(h(reqs["download"]), "request download")
        line("36 01 ...", "transfer data: counter from 01, blocks of the module's maximum length")
        line("37", "request transfer exit")
    line(h(b"\x31\x01" + bytes.fromhex(ck["routine"] + ck["data"])),
         f"check routine; its answer must start {ck['expect'].upper() or '(anything)'}")
    if doc.get("verify", "none") != "none":
        line(f"{doc['verify']} of each block", "read back, compared with the image's SHA-256")
    line(f"11 {seq['reset'].upper()}", "ECU reset")
    line(ident, "read the identity after")
    if doc.get("identity_after"):
        out.append(f"Expected after: {', '.join(sorted(k.upper() for k in doc['identity_after']))} as the plan says")
    bk = doc.get("backup")
    if bk:
        out.append(f"Backup (fw read --plan): {bk['method']} in the {bk['session']} session, "
                   + ", ".join(f"0x{r['address'].upper()} +0x{r['size'].upper()}" for r in bk["ranges"]))
    out += ["Lasting effects:",
            *[f"  memory at 0x{int(b['address'], 16):X} ({b['bytes']} bytes) erased and rewritten with '{b['name']}'"
              for b in doc["blocks"]],
            "  the module runs the new software after the reset",
            "If a step fails:", *[f"  {x}" for x in doc["recovery"]],
            f"SHA-256 {digest(doc)}"]
    return out
