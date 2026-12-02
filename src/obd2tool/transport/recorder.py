"""Records an adapter session as a transcript the fake ELM327 can replay (ADR-0006).

The VIN is replaced with REDACTED_VIN before anything is written: in the mode 09 PID 02 answer and in
UDS ReadDataByIdentifier F190 answers, byte for byte, inside the CAN frames. Nothing is written if a VIN
answer can't be parsed.
"""

import json
from pathlib import Path

from obd2tool.elm327 import check_lines, parse_frame
from obd2tool.errors import LinkError
from obd2tool.transport.base import Transport

REDACTED_VIN = b"REDACTED000000000"  # 17 characters, like a VIN
# Requests whose answer is a 3-byte header then the VIN: 49 02 01 <VIN>, 62 F1 90 <VIN>.
VIN_REQUESTS = {"0902", "22F190"}


class RecordingTransport:
    def __init__(self, inner: Transport):
        self.inner = inner
        self.exchanges: list[dict] = []

    def request(self, cmd: str, timeout: float = 5.0) -> list[str]:
        lines = self.inner.request(cmd, timeout)
        self.exchanges.append({"cmd": cmd, "lines": list(lines)})
        return lines

    def close(self) -> None:
        self.inner.close()

    def save(self, path: str | Path, description: str) -> None:
        exchanges = [
            {"cmd": ex["cmd"], "lines": redact_vin_lines(ex["lines"])}
            if ex["cmd"].replace(" ", "").upper() in VIN_REQUESTS
            else ex
            for ex in self.exchanges
        ]
        doc = {"description": description, "source": "recorded, VIN redacted", "exchanges": exchanges}
        Path(path).write_text(json.dumps(doc, indent=1) + "\n")


def redact_vin_lines(lines: list[str]) -> list[str]:
    """Rewrite a 0902 answer so each ECU's VIN bytes (message bytes 3..19: after 49 02 01) read
    REDACTED_VIN. Header, ISO-TP bytes and padding are kept as they were."""
    frame_lines = check_lines(lines)
    pos: dict[int, int] = {}  # message byte index of the next data byte, per sender
    out = []
    for ln in lines:
        if ln not in frame_lines:
            out.append(ln)
            continue
        tokens = ln.split()
        frame = parse_frame(ln)
        head = len(tokens) - len(frame.data)
        pci = frame.data[0] >> 4
        if pci == 0:
            start, idx, end = 1, 0, 1 + (frame.data[0] & 0x0F)
        elif pci == 1:
            start, idx, end = 2, 0, len(frame.data)
        elif pci == 2:
            if frame.can_id not in pos:
                raise LinkError("VIN answer starts with a consecutive frame; not redacting, not saving")
            start, idx, end = 1, pos[frame.can_id], len(frame.data)
        else:
            raise LinkError(f"Unexpected frame in the VIN answer: {ln!r}; not saving")
        for i in range(start, end):
            vin_i = idx + (i - start) - 3
            if 0 <= vin_i < len(REDACTED_VIN):
                tokens[head + i] = f"{REDACTED_VIN[vin_i]:02X}"
        pos[frame.can_id] = idx + (end - start)
        out.append(" ".join(tokens))
    return out
