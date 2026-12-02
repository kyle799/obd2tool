"""ObdLink: the boundary between how bytes reach the car and what they mean (ADR-0004).

The decoding in obd.py only uses `ObdLink.query`. An ELM327 adapter (elm327.py) is one link; a raw
CAN link (the ESP32 board later) would be another.
"""

from abc import ABC, abstractmethod

from obd2tool import safety


class ObdLink(ABC):
    def query(self, service: int, data: bytes = b"") -> dict[int, bytes]:
        """Send one OBD request; return each responding ECU's reassembled message, keyed by its CAN
        id. An empty dict means no ECU answered. Refuses anything that isn't read-only."""
        safety.check_obd_request(service)
        return self._query(service, data)

    @abstractmethod
    def _query(self, service: int, data: bytes) -> dict[int, bytes]: ...

    @abstractmethod
    def describe(self) -> dict[str, str]:
        """Adapter and protocol facts for `info`."""

    def close(self) -> None:
        pass
