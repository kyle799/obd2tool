"""Log files: one JSON object per line, under $OBD2TOOL_DATA_DIR/logs (default
~/.local/share/obd2tool/logs). Never inside the repo; no location data is recorded."""

import json
import os
from datetime import datetime, timezone
from pathlib import Path


def data_dir() -> Path:
    env = os.environ.get("OBD2TOOL_DATA_DIR")
    return Path(env) if env else Path.home() / ".local/share/obd2tool"


class JsonlLog:
    def __init__(self, path: Path | None = None):
        if path is None:
            stamp = datetime.now().strftime("%Y-%m-%dT%H%M%S")
            path = data_dir() / "logs" / f"{stamp}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._f = path.open("a", encoding="utf-8")

    def write(self, record: dict) -> None:
        record = {"t": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), **record}
        self._f.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._f.flush()

    def close(self) -> None:
        self._f.close()
