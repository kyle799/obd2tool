"""KWP2000 (ISO 14230-3) on plain ISO-TP (ISO 15765-2): one module reached by its physical CAN ids, with no
TP2.0 channel (ADR-0049). Some VW/Audi engine computers of the TP2.0 years answer only this way.

`KwpIsoTp` has the shape of an open `Tp20` channel (`request`, `request_uds`, `keepalive`, a context
manager), so the reads in kwp.py work on it unchanged. Every request goes through `ObdLink.kwp` or
`ObdLink.uds`, and so through the guard in safety.py.
"""

from obd2tool import safety
from obd2tool.errors import LinkError, WriteBlocked
from obd2tool.link import ObdLink, Target


class KwpIsoTp:
    def __init__(self, link: ObdLink, target: Target, timeout_ms: int | None = None):
        self.link, self.target, self.timeout_ms = link, target, timeout_ms

    def open(self) -> "KwpIsoTp":
        return self

    def close(self) -> None:
        pass

    def __enter__(self) -> "KwpIsoTp":
        return self.open()

    def __exit__(self, *exc) -> None:
        self.close()

    def request(self, payload: bytes, grant: safety.Grant | None = None) -> bytes:
        """One KWP2000 message; the module's answer. Raises LinkError when it doesn't answer."""
        resp = self.link.kwp(self.target, payload, self.timeout_ms, grant)
        if resp is None:
            raise LinkError(f"{self.target}: no answer to KWP2000 {payload[:1].hex().upper()}")
        return resp

    def request_uds(self, payload: bytes, grant: safety.Grant | None = None) -> bytes:
        if grant is not None:
            raise WriteBlocked("Refused: changes go to a UDS module with --tx, not through this channel.")
        resp = self.link.uds(self.target, payload, self.timeout_ms)
        if resp is None:
            raise LinkError(f"{self.target}: no answer to UDS {payload[:1].hex().upper()}")
        return resp

    def keepalive(self) -> None:
        """testerPresent 3E 01 (KWP2000), so a started session does not lapse between reads."""
        try:
            self.request(b"\x3e\x01")
        except LinkError:
            pass
