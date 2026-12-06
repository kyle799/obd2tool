"""`obd2tool relay` (ADR-0052): a phone passes the adapter's bytes; the tool reaches it at socket://."""

import json
import socket
import threading
import time

import pytest

from obd2tool import relay, sim
from obd2tool.cli import main


class FakePhone:
    """A phone with the practice car as its Bluetooth ELM327: bytes in, the adapter's bytes out."""

    def __init__(self, port: int, hello: dict | None = None):
        self.car = sim.practice_car()
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        self.sock.sendall(json.dumps(hello or {"hello": "obd2tool-phone", "adapter": "OBDII"}).encode() + b"\n")
        self.reply = json.loads(self._line())

    def _line(self) -> bytes:
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = self.sock.recv(1)
            if not chunk:
                break
            buf += chunk
        return buf

    def run(self) -> None:
        buf = b""
        self.sock.settimeout(None)
        while True:
            try:
                chunk = self.sock.recv(4096)
            except OSError:
                return
            if not chunk:
                return
            buf += chunk
            while b"\r" in buf:
                cmd, _, buf = buf.partition(b"\r")
                lines = self.car.request(cmd.decode().strip())
                self.sock.sendall(("\r".join(lines) + "\r\r>").encode())

    def start(self) -> "FakePhone":
        threading.Thread(target=self.run, daemon=True).start()
        return self

    def close(self) -> None:
        try:
            self.sock.shutdown(socket.SHUT_RDWR)     # wakes the reading thread; close alone would not
        except OSError:
            pass
        self.sock.close()


@pytest.fixture
def rel(tmp_path):
    r = relay.Relay(("127.0.0.1", 0), ("127.0.0.1", 0), tmp_path / "relay.json")
    threading.Thread(target=r.serve_forever, daemon=True).start()
    yield r
    r.close()


def wait_for(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def state(r):
    return json.loads(r.state_file.read_text())


def test_no_phone_no_adapter(rel, capsys):
    assert state(rel)["phone"] is False
    code = main(["--port", f"socket://127.0.0.1:{rel.tool_port}", "info"])
    assert code == 2 and "obd2tool:" in capsys.readouterr().err


def test_dtc_through_the_phone(rel, capsys):
    phone = FakePhone(rel.phone_port).start()
    assert phone.reply == {"ok": True}
    assert wait_for(lambda: state(rel)["phone"])
    assert state(rel)["adapter"] == "OBDII"
    code = main(["--port", f"socket://127.0.0.1:{rel.tool_port}", "dtc"])
    out = capsys.readouterr().out
    assert code == 0 and "P0133" in out
    assert wait_for(lambda: rel.tool is None)          # the tool's run ended; the phone stays
    assert rel.phone is not None and rel.to_phone > 0 and rel.from_phone > 0
    code = main(["--port", f"socket://127.0.0.1:{rel.tool_port}", "info"])
    assert code == 0                                     # a second run through the same phone
    phone.close()
    assert wait_for(lambda: not state(rel)["phone"])


def test_one_phone_at_a_time(rel):
    first = FakePhone(rel.phone_port).start()
    assert first.reply["ok"] is True and wait_for(lambda: rel.phone is not None)
    second = FakePhone(rel.phone_port)
    assert second.reply == {"ok": False, "error": "another phone is connected"}
    first.close()
    assert wait_for(lambda: rel.phone is None)
    third = FakePhone(rel.phone_port)
    assert third.reply["ok"] is True
    third.close()


@pytest.mark.parametrize("hello", [{"hello": "something-else"}, {"adapter": "x"}])
def test_a_phone_must_say_hello(rel, hello):
    phone = FakePhone(rel.phone_port, hello)
    assert phone.reply["ok"] is False
    assert rel.phone is None


def test_garbage_instead_of_hello(rel):
    s = socket.create_connection(("127.0.0.1", rel.phone_port), timeout=5)
    s.sendall(b"ATZ\r\n")
    assert json.loads(s.recv(200))["ok"] is False
    s.close()
    assert rel.phone is None


def test_phone_leaving_mid_run_is_a_link_error(rel, capsys):
    phone = FakePhone(rel.phone_port)            # says hello, then never answers
    assert phone.reply["ok"] is True
    threading.Timer(0.5, phone.close).start()
    code = main(["--port", f"socket://127.0.0.1:{rel.tool_port}", "info"])
    assert code == 2
