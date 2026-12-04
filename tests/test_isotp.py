import pytest

from obd2tool.errors import LinkError
from obd2tool.isotp import Frame, reassemble


def test_single_frame_drops_padding():
    assert reassemble([Frame(0x7E8, bytes.fromhex("0441 0C1AF8 AAAAAA"))]) == {0x7E8: bytes.fromhex("410C1AF8")}


def test_multi_frame():
    frames = [Frame(0x7E8, bytes.fromhex("1014490201313233")),
              Frame(0x7E8, bytes.fromhex("2134353637383930")),
              Frame(0x7E8, bytes.fromhex("2231323334353637"))]
    assert reassemble(frames)[0x7E8] == bytes.fromhex("490201") + b"12345678901234567"


def test_two_senders_interleaved():
    frames = [Frame(0x7E8, bytes.fromhex("1008490201414243")),
              Frame(0x7E9, bytes.fromhex("02410D00")),
              Frame(0x7E8, bytes.fromhex("2144450000000000"))]
    assert reassemble(frames) == {0x7E8: bytes.fromhex("4902014142434445"), 0x7E9: bytes.fromhex("410D")}


def test_wrong_sequence_raises():
    with pytest.raises(LinkError, match="sequence"):
        reassemble([Frame(0x7E8, bytes.fromhex("100A490201414243")), Frame(0x7E8, bytes.fromhex("2244454647"))])


def test_short_message_raises():
    with pytest.raises(LinkError, match="cut short"):
        reassemble([Frame(0x7E8, bytes.fromhex("1014490201414243"))])


def test_response_pending_then_answer_in_one_batch():
    frames = [Frame(0x4C4, bytes.fromhex("037F2278")), Frame(0x4C4, bytes.fromhex("100762F18C543532")),
              Frame(0x4C4, bytes.fromhex("214D44"))]
    assert reassemble(frames) == {0x4C4: bytes.fromhex("62F18C5435324D")}
