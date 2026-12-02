from typing import Protocol


class Transport(Protocol):
    """A line-oriented connection to an ELM327-style adapter: send one command, get the response lines
    up to the '>' prompt (without the echo, the prompt and blank lines)."""

    def request(self, cmd: str, timeout: float = 5.0) -> list[str]: ...

    def close(self) -> None: ...
