"""Session approvals (ADR-0011): the owner approves one capability on one vehicle once; it then holds for
that vehicle until it expires (two hours unless asked otherwise) or is revoked. Each change is still
printed and logged, but not asked again.

The answer must come from a person at a terminal: with no terminal on stdin, nothing is granted. Grants are
kept in `$OBD2TOOL_DATA_DIR/approvals.json`. A vehicle is named by a hash of its VIN, never the VIN.
"""

import hashlib
import json
import sys
import time
from pathlib import Path

from obd2tool.errors import WriteBlocked
from obd2tool.logfile import data_dir
from obd2tool.safety import WRITE_CAPABILITIES, Grant

DEFAULT_HOURS = 2.0
MAX_HOURS = 12.0


def vehicle_key(vin: str | None) -> str:
    return hashlib.sha256(vin.encode()).hexdigest()[:16] if vin else "no-vin"


def ask_at_terminal(prompt: str) -> str:
    if not sys.stdin.isatty():
        raise WriteBlocked("Approval needs a person at a terminal; nothing was sent.")
    return input(prompt)


class Approvals:
    def __init__(self, path: Path | None = None):
        self.path = path or data_dir() / "approvals.json"

    def _load(self, now: float) -> list[dict]:
        try:
            grants = json.loads(self.path.read_text())["grants"]
        except (OSError, ValueError, KeyError):
            return []
        return [g for g in grants if g.get("expires", 0) > now]

    def _save(self, grants: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"kind": "approvals", "grants": grants}, indent=1) + "\n")

    def active(self, now: float | None = None) -> list[Grant]:
        return [Grant(g["capability"], g["vehicle"], g["expires"]) for g in self._load(now or time.time())]

    def find(self, capability: str, vehicle: str, now: float | None = None) -> Grant | None:
        return next((g for g in self.active(now) if (g.capability, g.vehicle) == (capability, vehicle)), None)

    def require(self, capability: str, vehicle: str, ask=ask_at_terminal, hours: float = DEFAULT_HOURS,
                now: float | None = None) -> Grant:
        """The grant for this capability on this vehicle: the one already given, or a new one if the
        owner answers "y". Raises WriteBlocked otherwise."""
        now = now or time.time()
        cap = WRITE_CAPABILITIES.get(capability)
        if cap is None:
            raise WriteBlocked(f"'{capability}' is not a registered capability.")
        found = self.find(capability, vehicle, now)
        if found:
            return found
        hours = max(0.1, min(hours, MAX_HOURS))
        answer = ask(f"Approve '{capability}' on this vehicle for the next {hours:g} h? "
                     f"Each change is shown and logged, not asked again. [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            raise WriteBlocked("Not approved; nothing was sent.")
        grant = Grant(capability, vehicle, now + hours * 3600)
        self._save(self._load(now) + [{"capability": capability, "vehicle": vehicle, "granted": now,
                                       "expires": grant.expires}])
        return grant

    def revoke(self) -> int:
        n = len(self._load(time.time()))
        self._save([])
        return n
