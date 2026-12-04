from typing import Protocol


class Transport(Protocol):
    """A line-oriented connection to an ELM327-style adapter: send one command, get the response lines
    up to the '>' prompt (without the echo, the prompt and blank lines)."""

    def request(self, cmd: str, timeout: float = 5.0) -> list[str]: ...

    def close(self) -> None: ...


class MonitorTransport(Transport, Protocol):
    """A transport that can also stream: send `cmd` (ATMA), hand each line to `on_line` until `seconds` pass
    or the adapter stops by itself, then stop it and wait for the prompt (ADR-0048). Returns True if the
    adapter stopped by itself (BUFFER FULL, for example) before the time was up."""

    def monitor(self, cmd: str, seconds: float, on_line) -> bool: ...
