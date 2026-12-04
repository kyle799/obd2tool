"""Plan format, digest and confirmation (ADR-0009). Everything here is offline and synthetic: the
capability below exists only in these tests; none is registered in the package."""

import json
from pathlib import Path

import pytest

from obd2tool import plan
from obd2tool.cli import main
from obd2tool.errors import PlanRejected

TEST_CAPS = {
    "test-clear": plan.Capability("test-clear", "W1", "RO-1", {"uds": frozenset({0x14})}),
    "test-program": plan.Capability("test-program", "W2", "RO-8", {"uds": frozenset({0x34, 0x36, 0x37})}),
}
IDENTITY = {"part_number": "SYNTHETIC-0001", "software_version": "0001"}


def good():
    return {
        "kind": "plan", "format": 1, "name": "synthetic-clear", "capability": "test-clear", "class": "W1",
        "target": {"vehicle": "synthetic", "access": "simulator", "protocol": "uds", "address": "7E0",
                   "identity": dict(IDENTITY)},
        "preconditions": {"engine": "off", "stationary": True, "min_voltage": 12.0},
        "backup": [{"what": "stored codes", "request": "19 02 FF"}],
        "steps": [{"request": "14 FF FF FF", "expect": "54", "effect": "Clears all stored codes",
                   "lasting": "Freeze frames and readiness monitors are reset"}],
        "readback": [{"request": "19 02 FF", "expect": "59 02"}],
        "recovery": ["Nothing to undo; the saved codes stay in the run log"],
    }


def errors(doc):
    return plan.validate(doc, TEST_CAPS)


def test_good_plan_validates_and_describes():
    doc = good()
    assert errors(doc) == []
    text = "\n".join(plan.describe(doc))
    assert "14 FF FF FF" in text and "Freeze frames" in text and plan.digest(doc) in text


def test_only_programming_is_registered_in_the_package():
    assert set(plan.CAPABILITIES) == {"programming"}      # ADR-0043, format 2 plans (tests/test_flash.py)
    assert "plan: capability 'test-clear' is not registered" in plan.validate(good())


def test_digest_ignores_formatting_and_key_order_but_not_content():
    doc = good()
    reordered = json.loads(json.dumps(dict(reversed(list(doc.items()))), indent=4))
    assert plan.digest(reordered) == plan.digest(doc)
    changed = good()
    changed["steps"][0]["request"] = "14 FF FF FE"
    assert plan.digest(changed) != plan.digest(doc)


def edit(path, value):
    doc = good()
    node = doc
    for key in path[:-1]:
        node = node[key]
    if value is ...:
        del node[path[-1]]
    else:
        node[path[-1]] = value
    return doc


@pytest.mark.parametrize("path, value, message", [
    (["steps", 0, "request"], "2E F1 90 00", "service 0x2E is not part of capability"),
    (["steps", 0, "request"], "zz", "request must be hex"),
    (["steps", 0, "effect"], " ", "effect must say"),
    (["steps", 0, "surprise"], "x", "unknown field 'surprise'"),
    (["steps"], [], "no steps"),
    (["backup", 0, "request"], "14 FF FF FF", "not a read on the read allowlist"),
    (["readback", 0, "request"], "10 02", "not a read on the read allowlist"),
    (["backup"], [], "no backup"),
    (["readback"], [], "no readback"),
    (["recovery"], [], "recovery must list"),
    (["preconditions", "stationary"], False, "stationary must be true"),
    (["preconditions", "engine"], "driving", "engine must be"),
    (["preconditions", "min_voltage"], True, "wrong type"),
    (["target", "identity"], {}, "identity needs at least one field"),
    (["target", "access"], "wifi", "access must be one of"),
    (["target", "protocol"], "j1850", "protocol must be one of"),
    (["class"], "W2", "is class W1, the plan says W2"),
    (["class"], "R", "class must be one of"),
    (["capability"], "delete-dpf", "is not registered"),
    (["name"], "Bad Name", "'name' must be"),
    (["format"], 3, "not a format 1 plan"),          # format 2 is a programming plan (test_flash.py)
    (["raw"], "anything", "unknown field 'raw'"),
    (["recovery"], ..., "missing 'recovery'"),
])
def test_invalid_plans_are_rejected(path, value, message):
    found = errors(edit(path, value))
    assert any(message in e for e in found), found


def test_a_read_step_is_allowed_inside_a_plan():
    doc = good()
    doc["steps"].insert(0, {"request": "3E 00", "expect": "7E", "effect": "Keeps the session awake"})
    assert errors(doc) == []


def program():
    doc = good()
    doc.update({"name": "synthetic-program", "capability": "test-program", "class": "W2"})
    doc["steps"] = [{"request": "34 00 44 00 00 00 00 00 00 10 00", "expect": "74", "effect": "Starts the download"},
                    {"request": "36 01", "expect": "76", "effect": "Sends the image", "artifact": "image"},
                    {"request": "37", "expect": "77", "effect": "Ends the transfer"}]
    doc["artifacts"] = [{"name": "image", "sha256": "ab" * 32, "bytes": 4096}]
    return doc


def test_w2_plan_needs_a_hashed_artifact_that_a_step_uses():
    assert errors(program()) == []
    doc = program()
    del doc["artifacts"]
    assert any("W2 plan names the artifact" in e for e in errors(doc))
    doc = program()
    doc["artifacts"][0]["sha256"] = "abc"
    assert any("sha256 must be" in e for e in errors(doc))
    doc = program()
    doc["artifacts"].append({"name": "spare", "sha256": "cd" * 32, "bytes": 1})
    assert any("no step uses it" in e for e in errors(doc))
    doc = program()
    doc["steps"][1]["artifact"] = "other"
    assert any("artifact 'other' is not listed" in e for e in errors(doc))


def confirmed(doc=None, session="s1", now=1000.0):
    return plan.confirm(doc or good(), "synthetic-clear", IDENTITY, session, now, TEST_CAPS)


def check(doc, conf, identity=IDENTITY, session="s1", now=1010.0):
    plan.check_confirmation(doc, conf, identity, session, now, TEST_CAPS)


def test_confirmation_covers_exactly_one_plan_target_and_session():
    conf = confirmed()
    check(good(), conf)
    assert conf["plan_sha256"] == plan.digest(good())


def test_confirm_needs_the_exact_name_a_valid_plan_and_the_right_module():
    with pytest.raises(PlanRejected, match="name was not typed"):
        plan.confirm(good(), "yes", IDENTITY, "s1", 0.0, TEST_CAPS)
    with pytest.raises(PlanRejected, match="not valid"):
        plan.confirm(good(), "synthetic-clear", IDENTITY, "s1", 0.0)  # nothing registered
    with pytest.raises(PlanRejected, match="software_version differ"):
        plan.confirm(good(), "synthetic-clear", {**IDENTITY, "software_version": "0002"}, "s1", 0.0, TEST_CAPS)


def test_altered_plan_is_rejected():
    conf = confirmed()
    doc = good()
    doc["steps"].append({"request": "14 FF FF FF", "expect": "54", "effect": "Again"})
    with pytest.raises(PlanRejected, match="changed after it was confirmed"):
        check(doc, conf)


def test_wrong_target_other_session_and_expiry_are_rejected():
    conf = confirmed()
    with pytest.raises(PlanRejected, match="part_number differ"):
        check(good(), conf, identity={**IDENTITY, "part_number": "SYNTHETIC-0002"})
    with pytest.raises(PlanRejected, match="identity changed"):
        check(good(), conf, identity={**IDENTITY, "serial": "new"})
    with pytest.raises(PlanRejected, match="another session"):
        check(good(), conf, session=plan.new_session())
    with pytest.raises(PlanRejected, match="expired"):
        check(good(), conf, now=1000.0 + plan.CONFIRMATION_MAX_AGE_S + 1)
    with pytest.raises(PlanRejected, match="expired"):
        check(good(), conf, now=999.0)


def test_mismatch_message_names_fields_not_values():
    with pytest.raises(PlanRejected) as e:
        check(good(), confirmed(), identity={**IDENTITY, "part_number": "SECRETVALUE"})
    assert "SECRETVALUE" not in str(e.value) and "SYNTHETIC-0001" not in str(e.value)


def test_plan_module_has_no_path_to_the_adapter():
    source = (Path(plan.__file__)).read_text()
    for name in ("elm327", "link", "transport", "tp20", "serial"):
        assert f"import {name}" not in source and f"obd2tool.{name}" not in source


def test_plan_command(tmp_path, capsys):
    p = tmp_path / "p.json"
    p.write_text(json.dumps(good()))
    assert main(["plan", str(p)]) == 1  # no capability is registered, so nothing validates yet
    out = capsys.readouterr().out
    assert "is not registered" in out and plan.digest(good()) in out
    assert main(["plan", str(tmp_path / "missing.json")]) == 2
    (tmp_path / "x.json").write_text(json.dumps({"kind": "ecu-identity"}))
    assert main(["plan", str(tmp_path / "x.json")]) == 2
