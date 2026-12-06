"""`obd2tool serve` (ADR-0051): the app's local API runs only the tool's own read commands, locally."""

import http.client
import json
import threading
import time

import pytest

from obd2tool import serve


@pytest.fixture
def server():
    srv = serve.make_server("127.0.0.1", 0, serve.Runner(sim=True))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    for run in srv.RequestHandlerClass.runner.runs.values():
        if run.exit_code is None:
            run.proc.kill()


def call(srv, method, path, body=None, host=None, ctype="application/json"):
    conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
    headers = {"Host": host or f"127.0.0.1:{srv.server_address[1]}"}
    data = None
    if body is not None:
        data = json.dumps(body)
        headers["Content-Type"] = ctype
    conn.request(method, path, body=data, headers=headers)
    resp = conn.getresponse()
    out = json.loads(resp.read() or b"{}")
    conn.close()
    return resp.status, out


def wait_done(srv, run_id, timeout=60):
    lines, start, end = [], 0, time.time() + timeout
    while time.time() < end:
        _, r = call(srv, "GET", f"/api/runs/{run_id}?from={start}")
        lines += r["lines"]
        start = r["next"]
        if r["done"]:
            return r["exit_code"], lines
        time.sleep(0.1)
    raise AssertionError("run did not finish")


def test_argv_maps_to_fixed_read_commands():
    assert serve.argv("dtc") == ["dtc"]
    assert serve.argv("ecus") == ["ecus", "--save"]
    assert serve.argv("live", count=5) == ["live", "--count", "5"]
    assert serve.argv("visit", vehicle="sim-practice") == ["visit", "--vehicle", "sim-practice"]


@pytest.mark.parametrize("command,kw", [
    ("clear-codes", {}), ("send", {}), ("approve", {}), ("flash", {}), ("serve", {}),
    ("live", {"count": 0}), ("live", {"count": "5"}), ("live", {"count": True}),
    ("visit", {}), ("visit", {"vehicle": "--sim"}), ("visit", {"vehicle": "no-such-car"}),
])
def test_argv_refuses_anything_else(command, kw):
    with pytest.raises(ValueError):
        serve.argv(command, **kw)


def test_no_write_command_is_offered():
    from obd2tool.cli import WRITE_COMMANDS
    assert not set(serve.COMMANDS) & set(WRITE_COMMANDS)
    assert not set(serve.COMMANDS) & {"flash", "fw", "regen", "procedure", "backup", "sweep"}


def test_health_and_commands(server):
    status, health = call(server, "GET", "/api/health")
    assert status == 200 and health["sim"] is True and health["busy"] is False
    status, cmds = call(server, "GET", "/api/commands")
    assert status == 200 and "sim-practice" in cmds["vehicles"]
    assert [c["name"] for c in cmds["commands"]] == list(serve.COMMANDS)


def test_run_dtc_on_the_practice_car(server):
    status, r = call(server, "POST", "/api/runs", {"command": "dtc"})
    assert status == 201 and r["command"] == ["dtc"]
    code, lines = wait_done(server, r["id"])
    assert code == 0
    assert any("SIMULATOR" in ln for ln in lines)


def test_one_run_at_a_time_and_stop(server):
    _, r = call(server, "POST", "/api/runs", {"command": "live", "count": 3600})
    status, busy = call(server, "POST", "/api/runs", {"command": "dtc"})
    assert status == 409
    status, _ = call(server, "POST", "/api/restart", {})
    assert status == 409
    end = time.time() + 30
    while not call(server, "GET", f"/api/runs/{r['id']}?from=0")[1]["lines"] and time.time() < end:
        time.sleep(0.1)                    # Python has its Ctrl-C handler once it prints
    _, s = call(server, "POST", f"/api/runs/{r['id']}/stop", {})
    assert s["stopped"] is True
    code, _ = wait_done(server, r["id"])
    assert code == 0                       # Ctrl-C ends a live run cleanly


def test_bad_requests(server):
    assert call(server, "POST", "/api/runs", {"command": "clear-codes"})[0] == 400
    assert call(server, "GET", "/api/runs/99")[0] == 404
    assert call(server, "GET", "/api/nothing")[0] == 404


def test_only_local_hosts(server):
    assert call(server, "GET", "/api/health", host="evil.example:8765")[0] == 403
    assert call(server, "GET", "/api/health", host="localhost:8765")[0] == 200


def test_post_needs_json_content_type(server):
    assert call(server, "POST", "/api/runs", {"command": "dtc"}, ctype="text/plain")[0] == 415


def test_cli_serve_options_do_not_touch_the_serial_port(monkeypatch):
    from obd2tool import cli
    seen = {}
    monkeypatch.setattr(serve, "main", lambda a: seen.setdefault("argv", a) and 0)
    assert cli.main(["--sim", "serve", "--host", "0.0.0.0", "--port", "9000"]) == 0
    assert seen["argv"] == ["--host", "0.0.0.0", "--port", "9000", "--sim"]
    seen.clear()
    assert cli.main(["serve", "--host", "127.0.0.1", "--host", "100.64.0.9", "--allow-host", "ws.example"]) == 0
    assert seen["argv"] == ["--host", "127.0.0.1", "--host", "100.64.0.9", "--port", "8765",
                            "--allow-host", "ws.example"]
    args = cli.build_parser().parse_args(["serve", "--port", "9000"])
    assert args.port is None and args.serve_port == 9000


@pytest.mark.parametrize("addr,ok", [("127.0.0.1", True), ("::1", True), ("100.91.0.1", True),
                                     ("::ffff:100.64.0.2", True), ("fd7a:115c:a1e0::5", True),
                                     ("10.0.0.5", False), ("192.168.1.2", False), ("8.8.8.8", False),
                                     ("100.128.0.1", False), ("nonsense", False)])
def test_peers_are_this_machine_or_the_tailnet(addr, ok):
    assert serve.peer_allowed(addr) is ok


def test_allowed_host_names(server):
    srv = serve.make_server("127.0.0.1", 0, serve.Runner(sim=True), ("ws.tailnet.example",))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert call(srv, "GET", "/api/health", host="ws.tailnet.example")[0] == 200
        assert call(srv, "GET", "/api/health", host="other.example")[0] == 403
    finally:
        srv.shutdown()


def test_adapter_at_the_relay_needs_a_phone(monkeypatch, tmp_path):
    from obd2tool import relay
    monkeypatch.setenv("OBD2TOOL_PORT", "socket://127.0.0.1:8767")
    monkeypatch.setattr(relay, "state_path", lambda: tmp_path / "relay.json")
    assert serve.adapter() is None
    (tmp_path / "relay.json").write_text('{"phone": false}')
    assert serve.adapter() is None
    (tmp_path / "relay.json").write_text('{"phone": true, "adapter": "OBDII"}')
    assert serve.adapter() == "phone: OBDII"


def test_no_run_without_a_phone_at_the_relay(monkeypatch, tmp_path):
    from obd2tool import relay
    monkeypatch.setenv("OBD2TOOL_PORT", "socket://127.0.0.1:8767")
    monkeypatch.setattr(relay, "state_path", lambda: tmp_path / "relay.json")
    srv = serve.make_server("127.0.0.1", 0, serve.Runner(sim=False))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        status, r = call(srv, "POST", "/api/runs", {"command": "dtc"})
        assert status == 409 and "No phone" in r["error"]
    finally:
        srv.shutdown()


def test_practice_run_needs_no_phone(monkeypatch, tmp_path):
    from obd2tool import relay
    monkeypatch.setenv("OBD2TOOL_PORT", "socket://127.0.0.1:8767")
    monkeypatch.setattr(relay, "state_path", lambda: tmp_path / "relay.json")
    srv = serve.make_server("127.0.0.1", 0, serve.Runner(sim=False))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert call(srv, "POST", "/api/runs", {"command": "dtc", "practice": "yes"})[0] == 400
        status, r = call(srv, "POST", "/api/runs", {"command": "dtc", "practice": True})
        assert status == 201 and r["practice"] is True
        code, lines = wait_done(srv, r["id"])
        assert code == 0 and any("SIMULATOR" in ln for ln in lines)
    finally:
        srv.shutdown()
