"""`obd2tool relay` (ADR-0052): the phone is the adapter's Bluetooth bridge; this joins it to the tool.

Two listeners:
  the phone side (the workstation's tailnet address, TCP 8766): one phone at a time. It sends one JSON line,
      {"hello": "obd2tool-phone", "adapter": "NAME"}, gets {"ok": true} back, then passes bytes both ways
      between this socket and the ELM327;
  the tool side (127.0.0.1:8767): the adapter as a raw byte stream, for `--port socket://127.0.0.1:8767`.
      A connection made while no phone is there is closed at once, so the tool reports no adapter.

The bytes are not looked at or changed: what the tool sends has already passed `safety.py`. The state
(phone connected, its adapter name, since when, bytes each way) is written to `relay.json` in the data
directory, where `obd2tool serve` reads it.
"""

import argparse
import json
import os
import select
import socket
import sys
import threading
import time
from pathlib import Path

from obd2tool.logfile import data_dir

PHONE_PORT = 8766
TOOL_PORT = 8767
HELLO = "obd2tool-phone"
HELLO_TIMEOUT = 10.0
MAX_HELLO = 512


def state_path() -> Path:
    return data_dir() / "relay.json"


def read_state() -> dict | None:
    try:
        return json.loads(state_path().read_text())
    except (OSError, ValueError):
        return None


class Relay:
    def __init__(self, phone_addr: tuple[str, int], tool_addr: tuple[str, int], state_file: Path | None = None):
        self.phone_srv = self._listen(phone_addr)
        self.tool_srv = self._listen(tool_addr)
        self.state_file = state_file
        self.lock = threading.Lock()
        self.state_lock = threading.Lock()    # the phone's hello thread and the loop both write the state
        self.phone: socket.socket | None = None
        self.tool: socket.socket | None = None
        self.adapter = ""
        self.since = ""
        self.to_phone = 0
        self.from_phone = 0
        self.stopping = False
        self._write_state()

    @staticmethod
    def _listen(addr: tuple[str, int]) -> socket.socket:
        s = socket.socket(socket.AF_INET6 if ":" in addr[0] else socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(addr)
        s.listen(4)
        return s

    @property
    def phone_port(self) -> int:
        return self.phone_srv.getsockname()[1]

    @property
    def tool_port(self) -> int:
        return self.tool_srv.getsockname()[1]

    def _write_state(self) -> None:
        if self.state_file is None:
            return
        state = {"phone": self.phone is not None, "adapter": self.adapter, "since": self.since,
                 "tool": self.tool is not None, "to_phone": self.to_phone, "from_phone": self.from_phone,
                 "updated": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        with self.state_lock:
            tmp = self.state_file.with_suffix(".tmp")
            tmp.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(state) + "\n")
            os.replace(tmp, self.state_file)

    # The phone side

    def _hello(self, conn: socket.socket) -> str | None:
        conn.settimeout(HELLO_TIMEOUT)
        buf = b""
        try:
            while b"\n" not in buf and len(buf) <= MAX_HELLO:
                chunk = conn.recv(MAX_HELLO)
                if not chunk:
                    return None
                buf += chunk
        except OSError:
            return None
        line, _, rest = buf.partition(b"\n")
        try:
            msg = json.loads(line)
        except ValueError:
            return None
        if not isinstance(msg, dict) or msg.get("hello") != HELLO or rest:
            return None
        name = msg.get("adapter")
        return name[:64] if isinstance(name, str) and name.isprintable() else "adapter"

    def _on_phone(self, conn: socket.socket) -> None:
        name = self._hello(conn)
        if name is None:
            self._reply(conn, {"ok": False, "error": "send the obd2tool-phone hello first"})
            conn.close()
            return
        with self.lock:
            if self.phone is not None:
                busy = True
            else:
                busy = False
                conn.settimeout(None)
                self.phone, self.adapter = conn, name
                self.since = time.strftime("%Y-%m-%dT%H:%M:%S%z")
                self.to_phone = self.from_phone = 0
        if busy:
            self._reply(conn, {"ok": False, "error": "another phone is connected"})
            conn.close()
            return
        self._reply(conn, {"ok": True})
        self._write_state()

    @staticmethod
    def _reply(conn: socket.socket, msg: dict) -> None:
        try:
            conn.sendall(json.dumps(msg).encode() + b"\n")
        except OSError:
            pass

    def _drop_phone(self) -> None:
        with self.lock:
            phone, tool = self.phone, self.tool
            self.phone = self.tool = None
            self.adapter = self.since = ""
        for s in (phone, tool):
            if s is not None:
                s.close()
        self._write_state()

    def _drop_tool(self) -> None:
        with self.lock:
            tool, self.tool = self.tool, None
        if tool is not None:
            tool.close()
        self._write_state()

    # The tool side

    def _on_tool(self, conn: socket.socket) -> None:
        with self.lock:
            ok = self.phone is not None and self.tool is None
            if ok:
                self.tool = conn
        if not ok:
            conn.close()
            return
        self._write_state()

    # The loop

    def serve_forever(self) -> None:
        last_write, last_counts = time.monotonic(), (0, 0)
        while not self.stopping:
            counts = (self.to_phone, self.from_phone)
            if counts != last_counts and time.monotonic() - last_write > 2:
                self._write_state()
                last_write, last_counts = time.monotonic(), counts
            with self.lock:
                phone, tool = self.phone, self.tool
            watch = [self.phone_srv, self.tool_srv] + [s for s in (phone, tool) if s is not None]
            try:
                ready, _, _ = select.select(watch, [], [], 0.5)
            except (OSError, ValueError):
                continue
            for s in ready:
                if s is self.phone_srv:
                    try:
                        conn, _ = s.accept()
                    except OSError:
                        continue
                    threading.Thread(target=self._on_phone, args=(conn,), daemon=True).start()
                elif s is self.tool_srv:
                    try:
                        conn, _ = s.accept()
                    except OSError:
                        continue
                    self._on_tool(conn)
                elif s is phone:
                    data = self._recv(phone)
                    if data is None:
                        self._drop_phone()
                        break
                    self.from_phone += len(data)
                    if tool is not None and not self._send(tool, data):
                        self._drop_tool()
                elif s is tool:
                    data = self._recv(tool)
                    if data is None:
                        self._drop_tool()
                        continue
                    self.to_phone += len(data)
                    if not self._send(phone, data):
                        self._drop_phone()
                        break

    @staticmethod
    def _recv(s: socket.socket) -> bytes | None:
        try:
            data = s.recv(4096)
        except OSError:
            return None
        return data or None

    @staticmethod
    def _send(s: socket.socket, data: bytes) -> bool:
        try:
            s.sendall(data)
            return True
        except OSError:
            return False

    def close(self) -> None:
        self.stopping = True
        for s in (self.phone_srv, self.tool_srv, self.phone, self.tool):
            if s is not None:
                s.close()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="obd2tool relay", description="The phone's adapter link (ADR-0052)")
    p.add_argument("--phone-host", required=True, help="the address phones connect to (the tailnet address)")
    p.add_argument("--phone-port", type=int, default=PHONE_PORT)
    p.add_argument("--tool-port", type=int, default=TOOL_PORT, help="on 127.0.0.1")
    a = p.parse_args(argv)
    relay = Relay((a.phone_host, a.phone_port), ("127.0.0.1", a.tool_port), state_path())
    print(f"obd2tool relay: phones on {a.phone_host}:{a.phone_port}, the tool on "
          f"socket://127.0.0.1:{a.tool_port}", flush=True)
    try:
        relay.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        relay.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
