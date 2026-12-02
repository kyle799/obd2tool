"""No fixture may hold a real VIN (ADR-0006): every one replays to the redacted VIN or to none."""

import json
from pathlib import Path

import pytest

from obd2tool import obd
from obd2tool.elm327 import Elm327Link
from obd2tool.transport.fake import FakeElm327
from obd2tool.transport.recorder import REDACTED_VIN

FIXTURES = sorted((Path(__file__).parent / "fixtures").glob("*.json"))


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.name)
def test_fixture_has_no_real_vin(path):
    doc = json.loads(path.read_text())
    assert doc["source"].startswith(("synthetic", "recorded, VIN redacted"))
    for vin in obd.read_vin(Elm327Link(FakeElm327.from_file(path))).values():
        assert vin == REDACTED_VIN.decode()
