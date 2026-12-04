"""ISO 15765-2 (ISO-TP): reassembly of received CAN frames into one message per sender, and the frames
of a message to send.

Used by the ELM327 link (headers on, so each frame is shown) and by the raw CAN link (canlink.py).
"""

from dataclasses import dataclass

from obd2tool.errors import LinkError


@dataclass(frozen=True)
class Frame:
    can_id: int
    data: bytes


def reassemble(frames: list[Frame]) -> dict[int, bytes]:
    """Group frames by CAN id and reassemble each sender's message. Frames of one sender must be in
    the order received. Padding after the declared length is dropped."""
    by_id: dict[int, list[Frame]] = {}
    for f in frames:
        by_id.setdefault(f.can_id, []).append(f)
    return {can_id: _one(can_id, fs) for can_id, fs in by_id.items()}


def _one(can_id: int, frames: list[Frame]) -> bytes:
    first = frames[0].data
    if not first:
        raise LinkError(f"Empty CAN frame from 0x{can_id:X}")
    kind = first[0] >> 4
    if kind == 0:  # single frame
        length = first[0] & 0x0F
        if length == 0 or length > len(first) - 1:
            raise LinkError(f"Bad single frame from 0x{can_id:X}: {first.hex(' ')}")
        if len(frames) > 1:
            if length == 3 and first[1] == 0x7F and first[3] == 0x78:
                return _one(can_id, frames[1:])  # "response pending", then the answer (Ram, 2026-12-03)
            raise LinkError(f"0x{can_id:X} sent more than one single frame")
        return bytes(first[1 : 1 + length])
    if kind == 1:  # first frame
        length = ((first[0] & 0x0F) << 8) | first[1]
        out = bytearray(first[2:])
        expected_seq = 1
        for f in frames[1:]:
            if not f.data or f.data[0] >> 4 != 2:
                raise LinkError(f"Expected a consecutive frame from 0x{can_id:X}: {f.data.hex(' ')}")
            seq = f.data[0] & 0x0F
            if seq != expected_seq:
                raise LinkError(f"0x{can_id:X}: frame sequence {seq}, expected {expected_seq}")
            expected_seq = (expected_seq + 1) & 0x0F
            out += f.data[1:]
        if len(out) < length:
            raise LinkError(f"0x{can_id:X}: message cut short ({len(out)} of {length} bytes)")
        return bytes(out[:length])
    raise LinkError(f"Unexpected frame type from 0x{can_id:X}: {first.hex(' ')}")


def encode(payload: bytes) -> list[bytes]:
    """The frames of one message: a single frame up to 7 bytes, else a first frame and consecutive
    frames (sequence 1, 2, ... 15, 0, ...). Not padded. Up to 4095 bytes."""
    if not payload or len(payload) > 0xFFF:
        raise LinkError(f"ISO-TP message of {len(payload)} bytes can't be sent")
    if len(payload) <= 7:
        return [bytes([len(payload)]) + payload]
    out = [bytes([0x10 | (len(payload) >> 8), len(payload) & 0xFF]) + payload[:6]]
    rest, seq = payload[6:], 1
    while rest:
        out.append(bytes([0x20 | seq]) + rest[:7])
        rest, seq = rest[7:], (seq + 1) & 0x0F
    return out


def is_pending(data: bytes) -> bool:
    """A single frame carrying 7F xx 78: "response pending", the answer follows."""
    return len(data) >= 4 and data[0] == 0x03 and data[1] == 0x7F and data[3] == 0x78


def complete(frames: list[Frame]) -> bool:
    """Whether one sender's frames, in order, already hold its whole message."""
    frames = list(frames)
    while frames and is_pending(frames[0].data):
        frames = frames[1:]
    if not frames or not frames[0].data:
        return False
    first = frames[0].data
    if first[0] >> 4 == 0:
        return True
    if first[0] >> 4 == 1 and len(first) >= 2:
        length = ((first[0] & 0x0F) << 8) | first[1]
        return len(first) - 2 + sum(len(f.data) - 1 for f in frames[1:]) >= length
    return True   # not a frame that starts a message: reassemble() reports it
