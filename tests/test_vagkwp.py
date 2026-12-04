"""VW/Audi KWP2000 requests as data (ADR-0044): the packaged file loads, every row is unverified and cited,
the loader refuses bad rows, and `safety.describe` names the requests. Naming changes nothing the guard
allows: these requests stay refused without an approval."""

import pytest

from obd2tool import safety, vagkwp
from obd2tool.errors import WriteBlocked


def test_packaged_file_loads_and_every_row_is_cited_and_unverified():
    t = vagkwp.load()
    assert len(t.requests) == 17 and len(t.kw1281) == 5
    assert {r.function for r in t.requests} == set(vagkwp.FUNCTIONS)
    assert all(not r.verified and r.rating and "kw1281test" in r.sources for r in t.requests)
    assert t.sources["kw1281test"]["license"] == "MIT" and t.sources["opentune"]["license"] == "GPL-3.0"
    assert not any("opentune" in r.sources for r in t.requests)     # not independent: never cited as a source
    coding = next(r for r in t.requests if r.function == "coding")
    assert coding.answer == "" and "not quote" in coding.note


@pytest.mark.parametrize("hexreq, label", [
    ("2703", "login seed"), ("2704AABBCCDD", "login key"),
    ("31B80005", "basic-settings start"), ("31BA0005", "basic-settings poll"), ("32B80005", "basic-settings stop"),
    ("31B80103", "adaptation enter 2"), ("31B9010307", "adaptation select channel"), ("31BA0103", "adaptation read"),
    ("31B901030102", "adaptation test"), ("31BB010301020102030405 06".replace(" ", ""), "adaptation save"),
    ("32B80103", "adaptation exit"),
    ("3B9A010203040506" + "30303031" + "03" + "000102", "coding write"),
    ("31B80102", "output-test enter"), ("31B90102", "output-test next"), ("31BA0102", "output-test status"),
    ("32B80102", "output-test exit"),
])
def test_each_request_matches_its_row_only(hexreq, label):
    rows = vagkwp.table().match(bytes.fromhex(hexreq))
    assert [r.label() for r in rows] == [label]


def test_shared_bytes_name_every_row():
    rows = vagkwp.table().match(bytes.fromhex("31B80000"))
    assert [r.label() for r in rows] == ["basic-settings start", "adaptation enter 1"]
    assert vagkwp.table().match(bytes.fromhex("31B9010307AABB")) == []   # too long for both B9 01 03 rows
    assert vagkwp.table().name(bytes.fromhex("1A9B")) == ""


def test_describe_names_the_requests_and_the_guard_is_unchanged():
    d = safety.describe("kwp", bytes.fromhex("2703"))
    assert d == "CHANGE: securityAccess (RO-3): VW/Audi login seed (kw1281test, openhaldex; unverified, ADR-0044)"
    assert safety.describe("kwp", bytes.fromhex("32B80005")).startswith(
        "CHANGE: stopRoutineByLocalIdentifier: VW/Audi basic-settings stop")
    assert "VW/Audi coding write" in safety.describe("kwp", bytes.fromhex("3B9A" + "00" * 6 + "30303031" + "03" + "000102"))
    assert safety.describe("kwp", bytes.fromhex("31B80000")).startswith(
        "read: startRoutineByLocalIdentifier (RO-2): VW/Audi basic-settings start or adaptation enter 1")
    assert safety.describe("kwp", bytes.fromhex("1A9B")) == "read: readEcuIdentification"
    for r in ("2703", "31B80005", "31B80103", "32B80103", "31BB0103000100000000000000"):
        with pytest.raises(WriteBlocked):
            safety.check_kwp_request(bytes.fromhex(r))


def test_login_key_is_a_32_bit_addition():
    assert vagkwp.login_key(bytes.fromhex("12345678"), 12233) == bytes.fromhex("12348641")
    assert vagkwp.login_key(bytes.fromhex("FFFFFFFF"), 2) == bytes.fromhex("00000001")
    with pytest.raises(ValueError):
        vagkwp.login_key(b"\x01\x02", 1)


GOOD = """
[source.a]
what = "x"
where = "y"
license = "MIT"
[placeholder.g]
bytes = 1
meaning = "group"
[placeholder.rest]
bytes = 0
meaning = "more"
[[request]]
function = "basic-settings"
step = "start"
request = "31 B8 00 {g}"
answer = "71 B8 {rest}"
does = "d"
sources = ["a"]
rating = "one source"
verified = false
"""


@pytest.mark.parametrize("change, message", [
    (('function = "basic-settings"', 'function = "flash"'), "`function` must be one of"),
    (('sources = ["a"]', 'sources = ["b"]'), "every source must be"),
    (('31 B8 00 {g}', '31 b8 00 {g}'), "bad token"),
    (('31 B8 00 {g}', '31 B8 00 {grp}'), "unknown placeholder"),
    (('31 B8 00 {g}', '31 B8 {rest}'), "may only end an answer"),
    (('verified = false', 'verified = "no"'), "`verified` must be true or false"),
    (('rating = "one source"', 'rating = " "'), "`rating` is empty"),
    (('does = "d"', 'does = "d"\ncolour = 1'), "keys must be"),
])
def test_loader_refuses_bad_rows(change, message):
    vagkwp.load(GOOD)
    with pytest.raises(ValueError, match=message):
        vagkwp.load(GOOD.replace(*change))
    with pytest.raises(ValueError, match="duplicate"):
        vagkwp.load(GOOD + GOOD[GOOD.index("[[request]]"):])
