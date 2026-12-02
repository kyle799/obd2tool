"""Local findings laid over the packaged profiles, names for measuring block fields, and the commands that
record a finding (ADR-0022). Everything here is made up; it describes no real vehicle."""

import time

import pytest

from obd2tool import cli, profiles, sim
from test_blocks import SIM_BLOCKS
from test_profiles import EXAMPLE

SRC = 'source = "synthetic, for tests"\nverified = false\n'
LOCAL = f"""
[[fact]]
about = "engine"
text = "made up, again"
source = "synthetic, read back"
verified = true

[[module]]
id = "abs"
name = "Brakes (simulated)"
protocol = "uds"
tx = 0x713
{SRC}
[[identifier]]
module = "engine"
did = 0x0600
name = "local_coding"
meaning = "the local row wins"
{SRC}
[[identifier]]
module = "abs"
did = 0x0601
name = "abs_thing"
meaning = "on a module only the local file has"
{SRC}
[[block_field]]
module = "dash"
group = 1
field = 1
name = "Made-up speed"
unit_note = "as shown on the dial"
source = "synthetic, read back"
verified = true
"""


@pytest.fixture
def home(monkeypatch, tmp_path):
    """The example profile as the only packaged one, and an empty place for the data directory."""
    (tmp_path / "packaged").mkdir()
    (tmp_path / "packaged" / "test-car.toml").write_text(EXAMPLE)
    monkeypatch.setattr(profiles, "_dir", lambda: tmp_path / "packaged")
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(tmp_path / "data"))
    return tmp_path


def local_file(home, text, slug="test-car", sub=""):
    path = home / "data" / sub / "vehicles" / f"{slug}.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, "utf-8")
    return path


def packaged_bytes(home):
    return {f.name: f.read_bytes() for f in (home / "packaged").iterdir()}


# --- the overlay ---

def test_loading_works_with_no_data_directory(home, capsys):
    assert not (home / "data").exists()
    p = profiles.load("test-car")
    assert p.local_file == "" and p.local_rows == 0 and {m.origin for m in p.modules} == {"repo"}
    assert profiles.local_names() == [] and profiles.check_all() == {"test-car": []}
    assert cli.main(["profile", "show", "test-car"]) == 0
    assert "local findings: none" in capsys.readouterr().out
    assert not (home / "data").exists()                     # reading creates nothing


def test_local_rows_are_added_and_replace_the_packaged_row_with_the_same_key(home):
    path = local_file(home, LOCAL)
    plain, p = profiles.load("test-car", local=False), profiles.load("test-car")
    assert plain.identifier(0x7E0, 0x0600).name == "test_coding" and plain.module("abs") is None
    assert p.local_file == str(path) and p.local_rows == 5
    assert [(m.id, m.origin) for m in p.modules] == [("engine", "repo"), ("dash", "repo"), ("abs", "local")]
    assert [(i.name, i.origin) for i in p.identifiers] == [("local_coding", "local"), ("abs_thing", "local")]
    assert p.identifier(0x7E0, 0x0600).meaning == "the local row wins"
    assert p.identifier(0x713, 0x0601).name == "abs_thing"
    assert [(f.text, f.verified, f.origin) for f in p.facts] == [("made up, again", True, "local")]
    assert p.block_field(0x17, 1, 1).label() == "Made-up speed, as shown on the dial"
    assert p.block_field(0x17, 3, 2).origin == "repo"       # the packaged rows that were not replaced stay
    assert p.output(0x7E0, 0x0100).origin == "repo" and len(p.security_access) == 2


def test_show_marks_each_row_repo_or_local(home, capsys):
    path = local_file(home, LOCAL)
    assert cli.main(["profile", "show", "test-car"]) == 0
    out = capsys.readouterr().out
    assert f"local findings: {path} (5 row(s)" in out
    assert "  local  engine 0600 local_coding: the local row wins  (UNVERIFIED; source: synthetic, for tests)" in out
    assert "  repo   engine 0100 test_lamp: lights a made-up lamp  (verified; source: synthetic, for tests)" in out
    assert "  local  dash group 001 field 1 Made-up speed, as shown on the dial  (verified;" in out
    assert "  repo   dash group 003 field 2 made-up field  (UNVERIFIED;" in out
    assert "test_coding" not in out
    rows = [line for line in out.splitlines() if line.startswith(("  repo   ", "  local  "))]
    assert len(rows) == 12 and sum(line.startswith("  local  ") for line in rows) == 5


def test_list_says_which_vehicles_have_local_findings(home, capsys):
    assert cli.main(["profile", "list"]) == 0
    assert capsys.readouterr().out.strip().endswith("Synthetic test car")
    local_file(home, LOCAL)
    local_file(home, "", slug="ghost-car")
    assert cli.main(["profile", "list"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].endswith("Synthetic test car  [local findings: 5 row(s)]")
    assert out[1].startswith("ghost-car") and "LOCAL FILE WITHOUT A PROFILE" in out[1]


# --- validation of local files ---

def local_errors(home, text):
    path = local_file(home, text)
    with pytest.raises(profiles.ProfileError) as e:
        profiles.load("test-car")
    assert str(path) in str(e.value)
    return "\n".join(e.value.errors)


def test_local_files_get_the_same_validation(home):
    assert "[[module]] #1: missing `source`" in local_errors(home, LOCAL.replace(SRC, "verified = false\n", 1))
    assert "[[fact]] #1: missing `verified`" in local_errors(home, LOCAL.replace("verified = true\n", "", 1))
    assert "module 'gearbox' is not a [[module]] id" in local_errors(home, LOCAL.replace('module = "dash"', 'module = "gearbox"'))
    assert "unknown key `colour`" in local_errors(home, LOCAL.replace("group = 1", "group = 1\ncolour = 'red'"))
    assert "unknown table `adaptation`" in local_errors(home, LOCAL + "\n[[adaptation]]\nmodule = 'engine'\n")
    assert "`group` must be 1 to 255" in local_errors(home, LOCAL.replace("group = 1", "group = 300"))
    assert "is not a kwp-tp20 module" in local_errors(home, LOCAL.replace('module = "dash"', 'module = "abs"'))
    assert "duplicate of an earlier [[identifier]] row" in local_errors(home, LOCAL.replace(
        'module = "abs"\ndid = 0x0601', 'module = "engine"\ndid = 0x0600'))
    assert "not valid TOML" in local_errors(home, "[[module")
    assert "holds findings only" in local_errors(home, EXAMPLE)       # no [vehicle] table in a local file
    # a local module that would break a packaged row is caught too
    moved = '[[module]]\nid = "dash"\nname = "x"\nprotocol = "uds"\ntx = 0x714\n' + SRC
    assert "laid over the packaged profile: [[block_field]] #1" in local_errors(home, moved)


@pytest.mark.parametrize("change", [('about = "engine"', 'about = "engine"\nvin = "x"'),
                                    ('text = "made up, again"', 'text = "it is REDACTED000000000"'),
                                    ('name = "Made-up speed"', 'name = "REDACTED000000000"')])
def test_a_vin_is_rejected_in_a_local_file(home, change, capsys):
    errors = local_errors(home, LOCAL.replace(*change))
    assert "never holds" in errors
    assert cli.main(["profile", "check"]) == 1 and "never holds" in capsys.readouterr().out
    assert cli.main(["profile", "show", "test-car"]) == 2 and "is not valid" in capsys.readouterr().err


def test_check_validates_local_files(home, capsys):
    good = local_file(home, LOCAL)
    assert cli.main(["profile", "check"]) == 0
    assert capsys.readouterr().out.splitlines() == ["test-car: ok", f"{good}: ok"]
    local_file(home, LOCAL.replace(SRC, "", 1))
    assert cli.main(["profile", "check"]) == 1
    out = capsys.readouterr().out
    assert "test-car: ok" in out and f"{good}: not valid (3)" in out and "[[module]] #1: missing `source`" in out


def test_a_local_file_without_a_packaged_profile_is_an_error_that_names_the_fix(home, capsys):
    path = local_file(home, LOCAL, slug="ghost-car")
    with pytest.raises(profiles.Obd2ToolError) as e:
        profiles.load("ghost-car")
    for text in (str(path), "Add src/obd2tool/data/vehicles/ghost-car.toml", "rename the local file", "test-car"):
        assert text in str(e.value)
    assert cli.main(["profile", "check"]) == 1
    out = capsys.readouterr().out
    assert f"{path}: not valid (1)" in out and "Add src/obd2tool/data/vehicles/ghost-car.toml" in out
    assert cli.main(["profile", "name-did", "ghost-car", "--tx", "7E0", "0600", "x", "--verified"]) == 2
    assert "has no packaged profile" in capsys.readouterr().err
    assert path.read_text() == LOCAL
    assert profiles.load("test-car").local_file == ""      # the other vehicles still load


# --- writing ---

NASTY = ['plain', 'quote " and \\ backslash', "tab\tnewline\nreturn\r", "bell \x07 escape \x1b del \x7f",
         "°C, µ, ж, 速度, 🚗", "# not a comment", "[[module]]", "'single' \"\"\"triple\"\"\"", " lead and trail ", "\\n"]


@pytest.mark.parametrize("text", NASTY)
def test_written_strings_read_back_the_same(home, text):
    path, replaced = profiles.add_local("test-car", "block_field", {
        "module": "dash", "group": 7, "field": 2, "name": text, "notes": text, "source": text + " src",
        "verified": False})
    assert replaced is None
    row = profiles.load("test-car").block_field(0x17, 7, 2)
    assert (row.name, row.notes, row.source, row.verified, row.origin) == (text, text, text + " src", False, "local")
    assert path.read_text("utf-8").count("\n[[") == 1


def test_numbers_and_booleans_are_written_as_toml(home):
    profiles.add_local("test-car", "module", {"id": "abs", "name": "Brakes", "protocol": "uds", "tx": 0x713,
                                              "rx": 0x77D, "source": "s", "verified": True})
    profiles.add_local("test-car", "identifier", {"module": "abs", "did": 0x6, "name": "n", "meaning": "m",
                                                  "source": "s", "verified": False})
    text = profiles.local_path("test-car").read_text()
    assert text.startswith("# Local findings for test-car")
    for line in ("tx = 0x713", "rx = 0x77D", "did = 0x0006", "verified = true", "verified = false"):
        assert f"\n{line}\n" in text
    assert text.index("[[module]]") < text.index("[[identifier]]")
    p = profiles.load("test-car")
    assert (p.module("abs").tx, p.module("abs").rx, p.identifier(0x713, 6).name) == (0x713, 0x77D, "n")


def test_a_row_with_the_same_key_replaces_the_local_one_and_hand_written_rows_are_kept(home):
    path = local_file(home, LOCAL)
    row = {"module": "dash", "group": 1, "field": 1, "name": "Better name", "source": "s", "verified": True}
    _, replaced = profiles.add_local("test-car", "block_field", row)
    assert replaced["name"] == "Made-up speed"
    p = profiles.load("test-car")
    assert p.local_rows == 5 and p.block_field(0x17, 1, 1).label() == "Better name"
    assert p.identifier(0x7E0, 0x0600).name == "local_coding" and p.module("abs").tx == 0x713
    assert path.read_text().count("[[block_field]]") == 1


@pytest.mark.parametrize("existing", [None, LOCAL])
def test_a_failed_write_leaves_the_old_file(home, monkeypatch, existing):
    path = profiles.local_path("test-car")
    if existing is not None:
        local_file(home, existing)
    before = path.read_bytes() if path.exists() else None

    def unchanged():
        now = path.read_bytes() if path.exists() else None
        left = [f.name for f in path.parent.iterdir()] if path.parent.exists() else []
        return now == before and left == ([path.name] if before is not None else [])

    good = {"module": "dash", "group": 9, "field": 1, "name": "fine", "source": "s", "verified": False}
    for bad in ({**good, "name": "REDACTED000000000"},            # VIN-shaped
                {**good, "module": "gearbox"},                    # no such module
                {**good, "group": 0},
                {k: v for k, v in good.items() if k != "source"},
                {**good, "name": "\udcff"}):                      # cannot be written as UTF-8
        with pytest.raises(profiles.Obd2ToolError, match="nothing was written"):
            profiles.add_local("test-car", "block_field", bad)
        assert unchanged(), bad
    # the new file is complete and valid, but putting it in place fails
    monkeypatch.setattr(profiles.os, "replace", lambda a, b: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(profiles.Obd2ToolError, match="disk full; nothing was written"):
        profiles.add_local("test-car", "block_field", good)
    assert unchanged()
    # what is validated is the file as written: a writer that produces a bad file changes nothing
    monkeypatch.undo()
    monkeypatch.setattr(profiles, "_dir", lambda: home / "packaged")
    monkeypatch.setenv("OBD2TOOL_DATA_DIR", str(home / "data"))
    monkeypatch.setattr(profiles, "local_file_text", lambda name, doc: "[[block_field]]\nmodule = 'dash'\n")
    with pytest.raises(profiles.ProfileError, match="nothing was written"):
        profiles.add_local("test-car", "block_field", good)
    assert unchanged()


def test_an_invalid_local_file_is_not_written_over(home):
    path = local_file(home, LOCAL.replace(SRC, "", 1))
    with pytest.raises(profiles.ProfileError, match="missing `source`"):
        profiles.add_local("test-car", "fact", {"about": "a", "text": "t", "source": "s", "verified": False})
    assert path.read_text() == LOCAL.replace(SRC, "", 1)


# --- the commands ---

def test_add_module_name_field_and_name_did(home, capsys):
    shipped = packaged_bytes(home)
    today = time.strftime("%Y-%m-%d")
    path = profiles.local_path("test-car")
    assert cli.main(["profile", "add-module", "test-car", "engine-tp", "Engine over TP2.0", "--tp20", "01",
                     "--verified", "--notes", "made up"]) == 0
    out = capsys.readouterr().out
    assert f"Recorded in {path} (local, outside the repo):" in out and 'id = "engine-tp"' in out
    assert f'source = "the car, {today}"' in out and "address = 0x01" in out
    assert cli.main(["profile", "add-module", "test-car", "abs", "Brakes", "--tx", "713", "--rx", "77D",
                     "--source", "a made-up wiring diagram"]) == 0
    assert cli.main(["profile", "name-field", "test-car", "--tp20", "01", "1", "1", "Engine speed",
                     "--source", "a guess from the dial", "--unit-note", "idle about 800"]) == 0
    assert cli.main(["profile", "name-field", "test-car", "--tp20", "17", "1", "2", "Fuel level", "--verified"]) == 0
    assert cli.main(["profile", "name-did", "test-car", "--tx", "713", "0601", "abs_coding",
                     "--meaning", "made-up coding bytes", "--verified", "--source", "the owner, in the car"]) == 0
    assert cli.main(["profile", "name-did", "test-car", "--tx", "7E0", "0601", "Odd byte", "--source", "guess"]) == 0
    capsys.readouterr()
    p = profiles.load("test-car")
    m = p.tp20_module(0x01)
    assert (m.id, m.name, m.notes, m.verified, m.source, m.origin) == (
        "engine-tp", "Engine over TP2.0", "made up", True, f"the car, {today}", "local")
    assert (p.module("abs").protocol, p.module("abs").rx, p.module("abs").verified) == ("uds", 0x77D, False)
    f = p.block_field(0x01, 1, 1)
    assert (f.label(), f.source, f.verified) == ("Engine speed, idle about 800 (UNVERIFIED)", "a guess from the dial", False)
    assert p.block_field(0x17, 1, 2).label() == "Fuel level" and p.block_field(0x17, 1, 2).source == f"the car, {today}"
    d = p.identifier(0x713, 0x0601)
    assert (d.name, d.meaning, d.verified, d.source) == ("abs_coding", "made-up coding bytes", True, "the owner, in the car")
    assert p.identifier(0x7E0, 0x0601).meaning == "Odd byte" and p.identifier(0x7E0, 0x0600).origin == "repo"
    assert p.local_rows == 6 and packaged_bytes(home) == shipped       # never the packaged files
    assert cli.main(["profile", "check"]) == 0
    # confirming a guess later replaces it
    assert cli.main(["profile", "name-field", "test-car", "--tp20", "01", "1", "1", "Engine speed", "--verified"]) == 0
    out = capsys.readouterr().out
    assert "It replaces the local row:" in out and 'source = "a guess from the dial"' in out
    assert profiles.load("test-car").block_field(0x01, 1, 1).label() == "Engine speed"
    assert profiles.load("test-car").local_rows == 6


def test_the_commands_refuse_what_they_cannot_record(home, capsys):
    def refused(*argv):
        assert cli.main(["profile", *argv]) == 2
        return capsys.readouterr().err

    assert "Give --source TEXT" in refused("name-field", "test-car", "--tp20", "17", "1", "1", "x")
    assert "Give --source TEXT" in refused("name-field", "test-car", "--tp20", "17", "1", "1", "x", "--source", " ")
    err = refused("name-field", "test-car", "--tp20", "01", "1", "1", "x", "--verified")
    assert "no kwp-tp20 module at address 01" in err and "profile add-module test-car" in err
    assert "no module with request id 713" in refused("name-did", "test-car", "--tx", "713", "0600", "x", "--verified")
    assert "one of them" in refused("add-module", "test-car", "abs", "Brakes", "--verified")
    assert "one of them" in refused("add-module", "test-car", "abs", "Brakes", "--tp20", "03", "--tx", "713", "--verified")
    assert "hex numbers" in refused("add-module", "test-car", "abs", "Brakes", "--tx", "xyz", "--verified")
    assert "No vehicle profile 'nope'" in refused("add-module", "nope", "abs", "Brakes", "--tx", "713", "--verified")
    assert "`group` must be 1 to 255" in refused("name-field", "test-car", "--tp20", "17", "0", "1", "x", "--verified")
    assert "looks like a VIN" in refused("name-field", "test-car", "--tp20", "17", "1", "1", "REDACTED000000000", "--verified")
    assert "duplicate" not in refused("add-module", "test-car", "x", "REDACTED000000000", "--tp20", "05", "--verified")
    assert not (home / "data").exists()                    # none of them left a file behind


# --- blocks --vehicle ---

@pytest.fixture
def blocks_car(home, monkeypatch):
    car = sim.SimElm327([], [sim.Tp20Module(0x01, 0x740, blocks=dict(SIM_BLOCKS), block_size=2),
                             sim.Tp20Module(0x17, 0x741, blocks=dict(SIM_BLOCKS), needs_session=True)])
    monkeypatch.setattr(cli, "open_serial", lambda port, baud: car)
    monkeypatch.setattr(cli.time, "sleep", lambda s: None)
    monkeypatch.setenv("OBD2TOOL_PORT", "/dev/sim")
    return car


def run(car, capsys, *argv):
    car.sent.clear()
    code = cli.main(list(argv))
    return code, list(car.sent), capsys.readouterr().out.splitlines()


def test_blocks_prints_the_names_and_sends_the_same(home, blocks_car, capsys):
    local_file(home, LOCAL + '\n[[block_field]]\nmodule = "dash"\ngroup = 1\nfield = 2\nname = "Made-up temp"\n' + SRC)
    argv = ("blocks", "--tp20", "17", "1", "3", "2")
    code, sent_plain, plain = run(blocks_car, capsys, *argv)
    assert code == 0 and not any("= " in line for line in plain)
    code, sent, out = run(blocks_car, capsys, *argv, "--vehicle", "test-car")
    assert code == 0 and sent == sent_plain and sent
    assert out[1].split("  ")[-2:] == ["= Made-up speed, as shown on the dial",
                                       "formula from kw1281test (MIT), unverified on a car"]
    assert "20.0 °C" in out[2] and "  = Made-up temp (UNVERIFIED)  formula from" in out[2]
    # the packaged row: group 3, field 2
    assert out[7].endswith("  = made-up field (UNVERIFIED)  formula from kw1281test (MIT), unverified on a car")
    # a field the profile does not name is printed as without --vehicle
    assert len(out) == len(plain) and [i for i, (a, b) in enumerate(zip(out, plain)) if a != b] == [1, 2, 7]
    for i in (1, 2, 7):
        assert out[i].startswith(plain[i].split("  formula from")[0].rstrip())


def test_blocks_says_once_when_the_profile_has_no_such_module(home, blocks_car, capsys):
    argv = ("blocks", "--tp20", "01", "1", "3", "--count", "2", "--interval", "0")
    code, sent_plain, plain = run(blocks_car, capsys, *argv)
    code, sent, out = run(blocks_car, capsys, *argv, "--vehicle", "test-car")
    assert code == 0 and sent == sent_plain
    assert out[0] == "Profile test-car: no kwp-tp20 module at address 01; the fields are not named."
    assert out[1:] == plain and sum("no kwp-tp20 module" in line for line in out) == 1


def test_blocks_with_an_unknown_or_invalid_profile_stops_before_the_adapter(home, blocks_car, capsys):
    assert cli.main(["blocks", "--tp20", "17", "1", "--vehicle", "nope"]) == 2
    assert blocks_car.sent == [] and "No vehicle profile 'nope'" in capsys.readouterr().err
    local_file(home, LOCAL.replace(SRC, "", 1))
    assert cli.main(["blocks", "--tp20", "17", "1", "--vehicle", "test-car"]) == 2
    assert blocks_car.sent == [] and "missing `source`" in capsys.readouterr().err
    assert cli.main(["blocks", "--tp20", "17", "1"]) == 0          # without --vehicle the local file is not read


# --- practice mode ---

def test_practice_mode_keeps_its_findings_under_sim(home, monkeypatch, capsys):
    monkeypatch.delenv("OBD2TOOL_PORT", raising=False)
    monkeypatch.setattr(cli, "list_ports", lambda: [])
    monkeypatch.setattr(cli, "open_serial", lambda port, baud: pytest.fail("--sim opened a serial port"))
    real = local_file(home, LOCAL)
    assert cli.main(["--sim", "profile", "add-module", "test-car", "engine-tp", "Practice engine", "--tp20", "01",
                     "--source", "practice"]) == 0
    assert cli.main(["--sim", "profile", "name-field", "test-car", "--tp20", "01", "1", "1", "Practice speed",
                     "--source", "practice"]) == 0
    practice = home / "data" / "sim" / "vehicles" / "test-car.toml"
    assert f"Recorded in {practice}" in capsys.readouterr().out
    assert practice.exists() and real.read_text() == LOCAL
    assert sorted(str(p.relative_to(home / "data")) for p in (home / "data").rglob("*.toml")) == [
        "sim/vehicles/test-car.toml", "vehicles/test-car.toml"]
    assert cli.main(["--sim", "blocks", "--tp20", "01", "1", "--vehicle", "test-car"]) == 0
    assert "= Practice speed (UNVERIFIED)" in capsys.readouterr().out
    assert cli.main(["--sim", "profile", "show", "test-car"]) == 0
    out = capsys.readouterr().out
    assert "Practice speed" in out and "local_coding" not in out and str(practice) in out
    assert cli.main(["--sim", "profile", "check"]) == 0 and f"{practice}: ok" in capsys.readouterr().out
    # outside practice mode the real findings are there and the practice ones are not
    p = profiles.load("test-car")
    assert p.local_file == str(real) and p.tp20_module(0x01) is None and p.identifier(0x7E0, 0x0600).name == "local_coding"
