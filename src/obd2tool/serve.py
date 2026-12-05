"""`obd2tool serve` (ADR-0051): a small HTTP API on the local machine for the obd2tool app.

The app asks for one of the tool's own read commands (`COMMANDS`); the server runs it as
`python -m obd2tool ...`, one run at a time (there is one adapter), and hands the output lines to the app.
The command goes through `cli.py` and `safety.py` exactly as at a terminal: the API adds no request of
its own and runs nothing outside `COMMANDS`. Changes and approvals stay at the terminal for now.

Local only: it listens on 127.0.0.1 (in the container on 0.0.0.0, published by Docker on 127.0.0.1 only).
Every request must name a local Host (no DNS rebinding) and a POST must send `application/json` (a web page
cannot send that to another origin without a preflight, which this server never answers).

Endpoints (JSON):
  GET  /api/health              version, sim, adapter (the port or null), busy
  GET  /api/commands            the commands the app can run, and the vehicle profiles
  POST /api/runs                {"command": "dtc", "vehicle": "...", "count": 5}  -> {"id": 1}
  GET  /api/runs/ID?from=N      {"lines": [...], "next": N, "done": bool, "exit_code": int|null}
  POST /api/runs/ID/stop        Ctrl-C to the run (a visit keeps what it saved)
  POST /api/restart             the server exits; its service starts it again (to find a new adapter)
"""

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from obd2tool import __version__, profiles
from obd2tool.transport.serial_port import list_ports

DEFAULT_PORT = 8765
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
VEHICLE_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")


@dataclass(frozen=True)
class Command:
    name: str
    label: str
    about: str
    needs_vehicle: bool = False
    takes_count: bool = False


# The tool's own read commands, as the app offers them. Each maps to one fixed argument list (`argv`).
COMMANDS = {c.name: c for c in (
    Command("info", "Adapter and car", "adapter, protocol, VIN"),
    Command("dtc", "Trouble codes", "stored, pending and permanent codes, freeze frame, readiness"),
    Command("ecus", "Engine computers", "ECUs answering, calibration IDs and CVNs; saved as a snapshot"),
    Command("obd-tests", "Monitor tests", "service 06 test results against their limits"),
    Command("live", "Live data", "engine rpm, speed, coolant, load, voltage", takes_count=True),
    Command("visit", "Car visit", "the whole read-only visit the vehicle's profile describes",
            needs_vehicle=True),
)}


def argv(command: str, vehicle: str | None = None, count: int | None = None) -> list[str]:
    """The obd2tool arguments for one app request; ValueError if the request is not one of `COMMANDS`."""
    cmd = COMMANDS.get(command)
    if cmd is None:
        raise ValueError(f"unknown command {command!r}")
    args = [command]
    if command == "ecus":
        args.append("--save")
    if cmd.takes_count:
        n = 10 if count is None else count
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= 3600:
            raise ValueError("count must be a whole number from 1 to 3600")
        args += ["--count", str(n)]
    if cmd.needs_vehicle:
        if not isinstance(vehicle, str) or not VEHICLE_RE.fullmatch(vehicle):
            raise ValueError("this command needs a vehicle profile name")
        if vehicle not in vehicle_names():
            raise ValueError(f"no vehicle profile {vehicle!r}")
        args += ["--vehicle", vehicle]
    return args


def vehicle_names() -> list[str]:
    return profiles.names()


@dataclass
class Run:
    id: int
    command: list[str]
    proc: subprocess.Popen
    lines: list[str] = field(default_factory=list)
    exit_code: int | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)

    def pump(self) -> None:
        for line in self.proc.stdout:
            with self.lock:
                self.lines.append(line.rstrip("\n"))
        code = self.proc.wait()
        with self.lock:
            self.exit_code = code

    def since(self, start: int) -> dict:
        with self.lock:
            return {"id": self.id, "command": self.command, "lines": self.lines[start:], "next": len(self.lines),
                    "done": self.exit_code is not None, "exit_code": self.exit_code}


class Runner:
    """Starts runs of `python -m obd2tool`, one at a time."""

    def __init__(self, sim: bool = False, python: str = sys.executable):
        self.sim = sim
        self.python = python
        self.runs: dict[int, Run] = {}
        self.lock = threading.Lock()

    def busy(self) -> bool:
        with self.lock:
            return any(r.exit_code is None for r in self.runs.values())

    def start(self, args: list[str]) -> Run:
        with self.lock:
            if any(r.exit_code is None for r in self.runs.values()):
                raise RuntimeError("a run is still going: stop it first")
            run_id = max(self.runs, default=0) + 1
            full = [self.python, "-m", "obd2tool", *(["--sim"] if self.sim else []), *args]
            proc = subprocess.Popen(full, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                    text=True, bufsize=1, env={**os.environ, "PYTHONUNBUFFERED": "1"})
            run = Run(run_id, args, proc)
            self.runs = {k: v for k, v in self.runs.items() if k > run_id - 20}   # keep the last 20
            self.runs[run_id] = run
        threading.Thread(target=run.pump, daemon=True).start()
        return run

    def get(self, run_id: int) -> Run | None:
        with self.lock:
            return self.runs.get(run_id)

    def stop(self, run_id: int) -> bool:
        run = self.get(run_id)
        if run is None or run.exit_code is not None:
            return False
        run.proc.send_signal(signal.SIGINT)
        return True


def adapter() -> str | None:
    return os.environ.get("OBD2TOOL_PORT") or next(iter(list_ports()), None)


class Handler(BaseHTTPRequestHandler):
    runner: Runner
    server_version = f"obd2tool/{__version__}"

    def log_message(self, fmt, *args):       # quiet: the run log is the tool's own
        pass

    def _send(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _local_host(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        if host.startswith("["):
            name = host[:host.find("]") + 1]
        else:
            name = host.split(":")[0]
        return name in LOCAL_HOSTS

    def _guard(self, post: bool) -> bool:
        if not self._local_host():
            self._send(403, {"error": "local requests only"})
            return False
        if post and (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json":
            self._send(415, {"error": "send application/json"})
            return False
        return True

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > 4096:
            raise ValueError("request too large")
        data = json.loads(self.rfile.read(length) or b"{}")
        if not isinstance(data, dict):
            raise ValueError("send a JSON object")
        return data

    def do_GET(self):
        if not self._guard(post=False):
            return
        url = urlparse(self.path)
        parts = url.path.strip("/").split("/")
        if url.path == "/api/health":
            self._send(200, {"version": __version__, "sim": self.runner.sim, "adapter": adapter(),
                             "busy": self.runner.busy()})
        elif url.path == "/api/commands":
            self._send(200, {"commands": [vars(c) for c in COMMANDS.values()], "vehicles": vehicle_names()})
        elif len(parts) == 3 and parts[:2] == ["api", "runs"] and parts[2].isdigit():
            run = self.runner.get(int(parts[2]))
            if run is None:
                self._send(404, {"error": "no such run"})
                return
            start = parse_qs(url.query).get("from", ["0"])[0]
            self._send(200, run.since(int(start) if start.isdigit() else 0))
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self._guard(post=True):
            return
        parts = urlparse(self.path).path.strip("/").split("/")
        try:
            body = self._body()
        except (ValueError, json.JSONDecodeError) as e:
            self._send(400, {"error": str(e)})
            return
        if parts == ["api", "runs"]:
            try:
                args = argv(body.get("command"), body.get("vehicle"), body.get("count"))
            except ValueError as e:
                self._send(400, {"error": str(e)})
                return
            try:
                run = self.runner.start(args)
            except RuntimeError as e:
                self._send(409, {"error": str(e)})
                return
            self._send(201, {"id": run.id, "command": args})
        elif len(parts) == 4 and parts[:2] == ["api", "runs"] and parts[2].isdigit() and parts[3] == "stop":
            self._send(200, {"stopped": self.runner.stop(int(parts[2]))})
        elif parts == ["api", "restart"]:
            if self.runner.busy():
                self._send(409, {"error": "a run is still going: stop it first"})
                return
            self._send(200, {"restarting": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        else:
            self._send(404, {"error": "not found"})


def make_server(host: str, port: int, runner: Runner) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {"runner": runner})
    return ThreadingHTTPServer((host, port), handler)


def main(argv_: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="obd2tool-serve", description="Local HTTP API for the obd2tool app (ADR-0051)")
    p.add_argument("--host", default="127.0.0.1", help="address to listen on (default 127.0.0.1)")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--sim", action="store_true", help="every run uses the built-in practice car")
    a = p.parse_args(argv_)
    server = make_server(a.host, a.port, Runner(sim=a.sim))
    print(f"obd2tool serve: http://{a.host}:{a.port}/api/health  sim={a.sim}  adapter={adapter()}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
