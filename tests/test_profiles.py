"""Vehicle profiles (ADR-0019). The example profile below is made up; it describes no real vehicle."""

import re

import pytest

from obd2tool import approvals, cli, profiles, sim, writes

EXAMPLE = """
[vehicle]
slug = "test-car"
name = "Synthetic test car"
make = "None"
model = "Simulator"
year = 2000
source = "synthetic, for tests"
verified = false

[[fact]]
about = "engine"
text = "made up"
source = "synthetic, for tests"
verified = false

[[module]]
id = "engine"
name = "Engine (simulated)"
protocol = "uds"
tx = 0x7E0
rx = 0x7E8
source = "synthetic, for tests"
verified = false

[[module]]
id = "dash"
name = "Instruments (simulated)"
protocol = "kwp-tp20"
address = 0x17
source = "synthetic, for tests"
verified = false

[[identifier]]
module = "engine"
did = 0x0600
name = "test_coding"
meaning = "three made-up coding bytes"
values = "byte 2: FF = on"
source = "synthetic, for tests"
verified = false

[[output]]
module = "engine"
did = 0x0100
name = "test_lamp"
does = "lights a made-up lamp"
safe_state = "00 (off)"
duration = "a few seconds"
source = "synthetic, for tests"
verified = true

[[routine]]
module = "engine"
rid = 0x0203
name = "test_routine"
does = "a made-up self test"
source = "synthetic, for tests"
verified = false

[[security_access]]
module = "engine"
method = "made-up method A"
source = "synthetic, for tests"
verified = false

[[security_access]]
module = "dash"
method = "made-up method B"
owner_ok = "2026-12-02"
source = "synthetic, for tests"
verified = false

[[block_field]]
module = "dash"
group = 3
field = 2
name = "made-up field"
source = "synthetic, for tests"
verified = false
"""


def errors_of(text, slug="test-car"):
    with pytest.raises(profiles.ProfileError) as e:
        profiles.parse(text, slug)
    return "\n".join(e.value.errors)


# --- schema ---

def test_the_example_parses():
    p = profiles.parse(EXAMPLE, "test-car")
    assert (p.slug, p.year, len(p.modules), len(p.identifiers)) == ("test-car", 2000, 2, 1)


@pytest.mark.parametrize("table", ["vehicle", "fact", "module", "identifier", "output", "routine", "security_access",
                                   "block_field"])
@pytest.mark.parametrize("key", ["source", "verified"])
def test_every_row_needs_source_and_verified(table, key):
    head, sep, rest = EXAMPLE.partition(f"[{table}]")
    line = 'source = "synthetic, for tests"\n' if key == "source" else re.search(r"verified = \w+\n", rest).group()
    text = head + sep + rest.replace(line, "", 1)
    assert f"{table}" in errors_of(text) and f"missing `{key}`" in errors_of(text)


def test_source_and_verified_must_be_real():
    assert "`source` is empty" in errors_of(EXAMPLE.replace('source = "synthetic, for tests"', 'source = " "', 1))
    assert "`verified` must be bool" in errors_of(EXAMPLE.replace("verified = false", 'verified = "yes"', 1))


@pytest.mark.parametrize("line", ['vin = "x"', 'VIN = "x"'])
def test_a_vin_key_is_rejected_anywhere(line):
    assert "never holds a VIN" in errors_of(EXAMPLE.replace('name = "Synthetic test car"', f'name = "x"\n{line}'))
    assert "never holds a VIN" in errors_of(EXAMPLE.replace('about = "engine"', f'about = "engine"\n{line}'))
    assert "never holds a VIN" in errors_of(f"[vin]\nvalue = 1\n{EXAMPLE}")


def test_a_value_that_looks_like_a_vin_is_rejected():
    assert "looks like a VIN" in errors_of(EXAMPLE.replace('text = "made up"', 'text = "it is REDACTED000000000"'))


def test_other_schema_errors():
    assert "unknown key `colour`" in errors_of(EXAMPLE.replace("year = 2000", "year = 2000\ncolour = 'red'"))
    assert "unknown table `adaptation`" in errors_of(EXAMPLE + "\n[[adaptation]]\nmodule = 'engine'\n")
    assert "but the file is other.toml" in errors_of(EXAMPLE, "other")
    assert "`protocol` must be one of" in errors_of(EXAMPLE.replace('"uds"', '"can"'))
    assert "has `address`" in errors_of(EXAMPLE.replace("address = 0x17", "tx = 0x717"))
    assert "has `tx`" in errors_of(EXAMPLE.replace("tx = 0x7E0\nrx = 0x7E8\n", ""))
    assert "duplicate module id" in errors_of(EXAMPLE.replace('id = "dash"', 'id = "engine"'))
    assert "is not a [[module]] id" in errors_of(EXAMPLE.replace('module = "engine"\ndid = 0x0600', 'module = "abs"\ndid = 0x0600'))
    assert "`did` must be int" in errors_of(EXAMPLE.replace("did = 0x0600", 'did = "0600"'))
    assert "more than FFFF" in errors_of(EXAMPLE.replace("rid = 0x0203", "rid = 0x10203"))
    assert "`owner_ok` must be a date" in errors_of(EXAMPLE.replace('"2026-12-02"', '"yes"'))
    assert "duplicate of an earlier" in errors_of(EXAMPLE.replace("did = 0x0100", "did = 0x0600").replace(
        "[[output]]", "[[identifier]]").replace("does =", "meaning =").replace(
        'safe_state = "00 (off)"\nduration = "a few seconds"\n', ""))
    assert "`group` must be 1 to 255" in errors_of(EXAMPLE.replace("group = 3", "group = 0"))
    assert "`group` must be 1 to 255" in errors_of(EXAMPLE.replace("group = 3", "group = 256"))
    assert "`field` counts from 1" in errors_of(EXAMPLE.replace("field = 2", "field = 0"))
    assert "is not a kwp-tp20 module" in errors_of(EXAMPLE.replace('module = "dash"\ngroup', 'module = "engine"\ngroup'))
    assert "is not a [[module]] id" in errors_of(EXAMPLE.replace('module = "dash"\ngroup', 'module = "abs"\ngroup'))
    block = EXAMPLE[EXAMPLE.index("[[block_field]]"):]
    assert "duplicate of an earlier [[block_field]] row" in errors_of(EXAMPLE + block)
    assert "missing [vehicle]" in errors_of("")
    assert "not valid TOML" in errors_of("[vehicle")


def test_all_problems_are_reported_together():
    text = EXAMPLE.replace('source = "synthetic, for tests"\n', "")
    with pytest.raises(profiles.ProfileError) as e:
        profiles.parse(text, "test-car")
    assert len(e.value.errors) == 10 and all("missing `source`" in x for x in e.value.errors)


# --- lookups ---

def test_lookups_by_module_id_request_id_and_address():
    p = profiles.parse(EXAMPLE)
    assert p.module("engine") is p.module(0x7E0) and p.module(0x17).id == "dash" and p.module(0x7E1) is None
    assert p.identifier("engine", 0x0600).name == "test_coding" and p.identifier(0x7E0, 0x0600).values == "byte 2: FF = on"
    assert p.identifier(0x7E0, 0x0601) is None and p.identifier("dash", 0x0600) is None and p.identifier(0x999, 0x0600) is None
    assert p.output(0x7E0, 0x0100).safe_state == "00 (off)" and p.output(0x7E0, 0x0600) is None
    assert p.routine(0x7E0, 0x0203).does == "a made-up self test" and p.routine(0x7E0, 0x0100) is None
    assert p.tp20_module(0x17).id == "dash" and p.tp20_module(0x7E0) is None and p.tp20_module(0x01) is None
    assert p.block_field(0x17, 3, 2).label() == "made-up field (UNVERIFIED)"
    assert p.block_field(0x17, 3, 1) is None and p.block_field(0x01, 3, 2) is None


def test_security_access_without_owner_ok_is_not_usable():
    p = profiles.parse(EXAMPLE)
    assert [e.usable for e in p.security_access] == [False, True]
    assert p.security("engine") is None and p.security(0x7E0) is None
    assert p.security("dash").owner_ok == "2026-12-02" and p.security(0x17).method == "made-up method B"


def test_describe_says_what_is_known_and_what_is_not():
    p = profiles.parse(EXAMPLE)
    known = p.describe("identifier", 0x7E0, 0x0600)
    assert "identifier 0600 in module Engine (simulated): test_coding: three made-up coding bytes" in known
    assert "UNVERIFIED; source: synthetic, for tests" in known and "values: byte 2: FF = on" in known
    out = p.describe("output", 0x7E0, 0x0100)
    assert "(verified; source:" in out and "safe state: 00 (off)" in out and "duration: a few seconds" in out
    assert p.describe("routine", 0x7E0, 0x0999).endswith("routine 0999 in module Engine (simulated): not in the profile (meaning unknown)")
    assert p.describe("identifier", 0x7E5, 0x0600).endswith("in module 7E5: not in the profile (meaning unknown)")


# --- the shipped profiles ---

def test_shipped_profiles_all_validate():
    assert len(profiles.names()) == 6          # five vehicles and the made-up practice car (ADR-0036)
    assert profiles.check_all() == {name: [] for name in profiles.names()}
    for name in profiles.names():
        p = profiles.load(name)
        assert p.slug == name and str(p.year) in p.name


def test_shipped_profiles_hold_no_vin_like_strings():
    for f in profiles._dir().iterdir():
        text = f.read_text("utf-8")
        assert not re.search(r"\b[A-Za-z0-9]{17}\b", text), f.name
        assert not re.search(r"(?im)^\s*vin\s*=", text), f.name


def test_starter_profiles_hold_only_what_docs_vehicles_md_states():
    """Car findings go to the local file first (ADR-0022): nothing in a packaged profile is verified beyond
    the owner's statements. Only the Ram and the Jetta (and the made-up practice car) have module rows, all
    from cited public sources and unverified; the Q5 has its parking brake module (ADR-0040)."""
    for name in profiles.names():
        p = profiles.load(name)
        assert (p.routines, p.security_access) == ((), ())
        assert not any(row.verified for row in (*p.modules, *p.identifiers, *p.outputs, *p.block_fields, *p.regens,
                                                *p.procedures))
        if name not in ("ram-2500-2022", "vw-jetta-tdi-2013", "sim-practice", "audi-q5-2011"):
            assert (p.modules, p.identifiers, p.outputs, p.regens, p.procedures) == ((), (), (), (), ())
    q5 = profiles.load("audi-q5-2011")
    assert [m.id for m in q5.modules] == ["parking-brake"] and (q5.identifiers, q5.outputs) == ((), ())
    ram = profiles.load("ram-2500-2022")
    assert ram.module(0x742).rx == 0x4C2
    assert (ram.module(0x7E0).rx, ram.module(0x7E1).rx) == (0x7E8, 0x7E9)     # opendbc (ADR-0019 rows, 2026-12-03)
    f132 = {i.module for i in ram.identifiers if i.did == 0xF132}
    assert f132 == {"engine", "cluster", "airbag", "abs", "radar", "steering"}
    assert {i.module for i in ram.identifiers if i.did == 0xF195} == {"engine", "transmission"}
    assert all("Rating:" in i.source for i in ram.identifiers if i.did in (0xF132, 0xF195))
    assert all("opendbc" in m.source or "JLS" in m.source for m in ram.modules)
    assert all(o.module == "bcm" and o.safe_state for o in ram.outputs)
    assert all(profiles.load(n).block_fields == () for n in profiles.names()
               if n not in ("vw-jetta-tdi-2013", "sim-practice"))
    jetta = profiles.load("vw-jetta-tdi-2013")             # the DPF readings, from the Ross-Tech wiki (ADR-0036)
    assert [m.address for m in jetta.modules] == [0x01] and all("RT" in f.source for f in jetta.block_fields)
    q7 = profiles.load("audi-q7-2009")
    assert {f.about: f.verified for f in q7.facts}["immobilizer"] is True
    assert {f.about: f.verified for f in q7.facts}["protocol"] is False


def test_unknown_profile_name():
    for name in ("no-such-car", "../../pyproject"):
        with pytest.raises(profiles.Obd2ToolError, match="No vehicle profile"):
            profiles.load(name)


# --- CLI ---

def test_profile_list_show_check(capsys):
    assert cli.main(["profile", "list"]) == 0
    out = capsys.readouterr().out
    assert "audi-q7-2009" in out and "2022 Ram 2500" in out and len(out.splitlines()) == 6
    assert cli.main(["profile", "show", "ram-2500-2022"]) == 0
    out = capsys.readouterr().out
    assert "6.7 L Cummins diesel  (verified; source: the owner, 2026-12-02" in out
    assert "UNVERIFIED" in out and "Instrument cluster" in out and "Security access: (none)" in out
    assert cli.main(["profile", "show", "nope"]) == 2 and "No vehicle profile" in capsys.readouterr().err
    assert cli.main(["profile", "check"]) == 0
    assert capsys.readouterr().out.count(": ok") == 6


def test_profile_check_fails_on_a_bad_file(capsys, tmp_path):
    good, bad = tmp_path / "test-car.toml", tmp_path / "bad-car.toml"
    good.write_text(EXAMPLE)
    bad.write_text(EXAMPLE.replace('slug = "test-car"', 'slug = "bad-car"\nvin = "x"').replace("verified = false\n", "", 1))
    assert cli.main(["profile", "check", str(good)]) == 0 and f"{good}: ok" in capsys.readouterr().out
    assert cli.main(["profile", "check", str(good), str(bad)]) == 1
    out = capsys.readouterr().out
    assert f"{bad}: not valid (3)" in out and "missing `verified`" in out and "never holds a VIN" in out
    assert cli.main(["profile", "check", str(tmp_path / "missing.toml")]) == 2


@pytest.fixture
def car(monkeypatch, tmp_path):
    """The simulator as the adapter, and the example profile as the only shipped one."""
    (tmp_path / "packaged").mkdir()      # not `vehicles`: that is where local findings go (ADR-0022)
    (tmp_path / "packaged" / "test-car.toml").write_text(EXAMPLE)
    monkeypatch.setattr(profiles, "_dir", lambda: tmp_path / "packaged")
    s = sim.SimElm327([sim.UdsModule(0x7E0, 0x7E8, obd=True, vin=b"REDACTED000000000",
                                     dids={0x0600: bytes.fromhex("0A0B0C"), 0x0601: b"\x01"},
                                     outputs={0x0100: b"\x00"}, routines={0x0203: b"\x01\x02"})], [])
    monkeypatch.setattr(cli, "open_serial", lambda port, baud: s)
    monkeypatch.setenv("OBD2TOOL_PORT", "/dev/sim")
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(approvals.Approvals.require, "__defaults__", (lambda prompt: "y", approvals.DEFAULT_HOURS, None))
    monkeypatch.setattr(writes.time, "sleep", lambda s: None)
    return s


def sent_by(car, capsys, *argv):
    """What a command sent to the adapter, and what it printed; approvals and state reset between runs."""
    approvals.Approvals().revoke()
    car.sent.clear()
    code = cli.main(list(argv))
    return code, list(car.sent), capsys.readouterr().out


COMMANDS = [
    (("did", "--tx", "7E0", "0600", "0601"), "identifier 0600 in module Engine (simulated): test_coding"),
    (("write-did", "--tx", "7E0", "0600", "0A0BFF"), "identifier 0600 in module Engine (simulated): test_coding"),
    (("io-control", "--tx", "7E0", "0100", "FF", "--seconds", "1"), "output 0100 in module Engine (simulated): test_lamp"),
    (("routine", "--tx", "7E0", "results", "0203"), "routine 0203 in module Engine (simulated): test_routine"),
]


@pytest.mark.parametrize("argv,meaning", COMMANDS)
def test_vehicle_option_prints_the_meaning_and_sends_the_same(car, capsys, argv, meaning):
    module = car.uds[0]
    before = dict(module.dids)
    code, plain, out = sent_by(car, capsys, *argv)
    assert code == 0 and "Profile" not in out
    module.dids.update(before)
    code, with_profile, out = sent_by(car, capsys, *argv, "--vehicle", "test-car")
    assert code == 0 and f"Profile test-car: {meaning}" in out
    assert with_profile == plain and plain


def test_vehicle_option_says_when_the_meaning_is_unknown(car, capsys):
    code, sent, out = sent_by(car, capsys, "did", "--tx", "7E0", "0600", "0601", "--vehicle", "test-car")
    assert code == 0 and "identifier 0601 in module Engine (simulated): not in the profile (meaning unknown)" in out
    code, sent, out = sent_by(car, capsys, "write-did", "--tx", "7E0", "0601", "02", "--vehicle", "test-car")
    assert code == 0 and "not in the profile (meaning unknown)" in out and any(c.startswith("2E0601") for c in sent)
    assert car.uds[0].dids[0x0601] == b"\x02"


def test_unknown_vehicle_name_stops_before_the_adapter(car, capsys):
    assert cli.main(["write-did", "--tx", "7E0", "0600", "0A0BFF", "--vehicle", "nope"]) == 2
    assert car.sent == [] and "No vehicle profile 'nope'" in capsys.readouterr().err
