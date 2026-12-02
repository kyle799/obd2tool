from pathlib import Path

import pytest

from obd2tool.elm327 import Elm327Link
from obd2tool.pids import load_catalog
from obd2tool.transport.fake import FakeElm327

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def fake():
    return FakeElm327.from_file(FIXTURES / "synthetic_can11.json")


@pytest.fixture
def link(fake):
    return Elm327Link(fake)


@pytest.fixture
def catalog():
    return load_catalog()
