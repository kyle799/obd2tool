"""A fake ELM327 that replays a recorded transcript (ADR-0006).

Transcript format (JSON): {"description": "...", "source": "synthetic" | "recorded ...",
"exchanges": [{"cmd": "0100", "lines": ["7E8 06 41 00 ..."]}, ...]}. Recordings since 2026-12-03 also
carry "ms" and "took_ms" per exchange and a "tp20" report (ADR-0038); replay ignores them.

Each command replays its recorded answers in order; the last one repeats. A command that was never
recorded gets what a real ELM327 says: "?" for AT commands, "NO DATA" for OBD requests.
"""

import json
from pathlib import Path


def _norm(cmd: str) -> str:
    return cmd.replace(" ", "").upper()


class FakeElm327:
    def __init__(self, exchanges: list[dict]):
        self._answers: dict[str, list[list[str]]] = {}
        for ex in exchanges:
            self._answers.setdefault(_norm(ex["cmd"]), []).append(list(ex["lines"]))
        self._next: dict[str, int] = {}
        self.sent: list[str] = []

    @classmethod
    def from_file(cls, path: str | Path) -> "FakeElm327":
        return cls(json.loads(Path(path).read_text())["exchanges"])

    def request(self, cmd: str, timeout: float = 5.0) -> list[str]:
        key = _norm(cmd)
        self.sent.append(key)
        answers = self._answers.get(key)
        if not answers:
            return ["?"] if key.startswith("AT") else ["NO DATA"]
        i = self._next.get(key, 0)
        self._next[key] = i + 1
        return list(answers[min(i, len(answers) - 1)])

    def close(self) -> None:
        pass
