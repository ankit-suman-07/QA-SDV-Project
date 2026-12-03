"""Demo gateway: forwards /api to the backend and adds the token only for V2 diagnostics."""

import json
import threading
import urllib.error
import urllib.request
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from scripts.v2_e2e_gateway import Gateway, carla_target, needs_token


def test_only_v2_diagnostics_paths_get_the_token():
    assert needs_token("/api/v2/diagnostics/actions")
    assert needs_token("/api/v2/diagnostics/actions/abc?x=1")
    assert not needs_token("/api/v2/fleet")
    assert not needs_token("/api/v2/vehicles/vehicle-001/state")


@pytest.fixture
def servers(tmp_path, monkeypatch):
    seen = []

    class Backend(BaseHTTPRequestHandler):
        def _reply(self):
            seen.append((self.command, self.path, self.headers.get("Authorization")))
            body = json.dumps({"ok": True}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        do_GET = do_POST = _reply

        def log_message(self, *a):
            pass

    backend = ThreadingHTTPServer(("127.0.0.1", 0), Backend)
    (tmp_path / "index.html").write_text("<html>dash</html>")
    monkeypatch.setattr(Gateway, "backend", f"http://127.0.0.1:{backend.server_port}")
    monkeypatch.setattr(Gateway, "token", "s3cret-token")
    monkeypatch.setattr(Gateway, "log_message", lambda *a: None)
    gateway = ThreadingHTTPServer(("127.0.0.1", 0), partial(Gateway, directory=str(tmp_path)))
    monkeypatch.setattr(Gateway, "port", gateway.server_port)
    for server in (backend, gateway):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{gateway.server_port}", seen
    backend.shutdown(); gateway.shutdown()


def test_gateway_serves_files_and_proxies_with_token_only_for_diagnostics(servers):
    base, seen = servers
    assert b"dash" in urllib.request.urlopen(base + "/").read()
    urllib.request.urlopen(base + "/api/v2/fleet").read()
    post = urllib.request.Request(base + "/api/v2/diagnostics/actions", data=b"{}",
                                  headers={"Content-Type": "application/json"}, method="POST")
    urllib.request.urlopen(post).read()
    assert seen == [("GET", "/api/v2/fleet", None),
                    ("POST", "/api/v2/diagnostics/actions", "Bearer s3cret-token")]


def _status(request):
    try:
        return urllib.request.urlopen(request).status
    except urllib.error.HTTPError as error:
        return error.code


def test_cross_origin_and_rebinding_requests_are_refused_without_reaching_the_backend(servers):
    base, seen = servers
    action = base + "/api/v2/diagnostics/actions"
    json_headers = {"Content-Type": "application/json"}
    evil = urllib.request.Request(action, data=b"{}", method="POST",
                                  headers={**json_headers, "Origin": "http://evil.example"})
    rebound = urllib.request.Request(action, data=b"{}", method="POST",
                                     headers={**json_headers, "Host": "evil.example:3000"})
    form = urllib.request.Request(action, data=b"a=1", method="POST",
                                  headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert [_status(r) for r in (evil, rebound, form)] == [403, 403, 415]
    assert seen == []


def test_carla_paths_map_only_to_the_three_carla_providers():
    providers = Gateway.carla_providers
    assert carla_target("/carla/view/vehicle-002", providers) == "http://127.0.0.1:8192/api/v1/view"
    assert carla_target("/carla/view/vehicle-001", providers) == "http://127.0.0.1:8191/api/v1/view"
    assert carla_target("/carla/fault/vehicle-003", providers) == "http://127.0.0.1:8193/api/v1/fault"
    for path in ("/carla/view/vehicle-004", "/carla/view/../api", "/carla/view/vehicle-002/x",
                 "/carla/view/vehicle-002?x=1", "/carla/view/", "/carla/views/vehicle-001",
                 "/carla/fault/vehicle-004", "/carla/scenarios/vehicle-001", "/carla/vehicle-001"):
        assert carla_target(path, providers) is None


def test_view_is_forwarded_to_that_vehicles_carla_provider_without_the_token(servers, monkeypatch):
    base, seen = servers
    monkeypatch.setattr(Gateway, "carla_providers", {"vehicle-002": Gateway.backend})
    view = urllib.request.Request(base + "/carla/view/vehicle-002", data=b"{}", method="POST",
                                  headers={"Content-Type": "application/json"})
    assert _status(view) == 200
    unknown = urllib.request.Request(base + "/carla/view/vehicle-003", data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json"})
    evil = urllib.request.Request(base + "/carla/view/vehicle-002", data=b"{}", method="POST",
                                  headers={"Content-Type": "application/json",
                                           "Origin": "http://evil.example"})
    assert [_status(r) for r in (unknown, evil)] == [404, 403]
    assert seen == [("POST", "/api/v1/view", None)]


def test_fault_body_is_forwarded_to_the_carla_provider(servers, monkeypatch):
    base, seen = servers
    monkeypatch.setattr(Gateway, "carla_providers", {"vehicle-002": Gateway.backend})
    fault = urllib.request.Request(base + "/carla/fault/vehicle-002", method="POST",
                                   data=b'{"fault":"SENSOR_FAILURE","action":"INJECT"}',
                                   headers={"Content-Type": "application/json"})
    form = urllib.request.Request(base + "/carla/fault/vehicle-002", method="POST", data=b"a=1",
                                  headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert [_status(r) for r in (fault, form)] == [200, 415]
    assert seen == [("POST", "/api/v1/fault", None)]


def test_fleet_and_state_reads_are_cached_briefly_and_nothing_else_is(servers, monkeypatch):
    base, seen = servers
    now = [100.0]
    monkeypatch.setattr(Gateway, "clock", staticmethod(lambda: now[0]))
    monkeypatch.setattr(Gateway, "cache_seconds", 2.0)
    Gateway.cache.clear()
    get = lambda path: urllib.request.urlopen(base + path).read()
    for _ in range(3):
        assert b'"ok"' in get("/api/v2/fleet")
        get("/api/v2/vehicles/vehicle-001/state")
        get("/api/v2/diagnostics/vehicles/vehicle-001/actions")   # never cached
    now[0] += 2.5                                                   # cache expired
    get("/api/v2/fleet")
    assert [p for _, p, _ in seen].count("/api/v2/fleet") == 2
    assert [p for _, p, _ in seen].count("/api/v2/vehicles/vehicle-001/state") == 1
    assert [p for _, p, _ in seen].count("/api/v2/diagnostics/vehicles/vehicle-001/actions") == 3


def test_only_the_exact_read_paths_are_cacheable():
    from scripts.v2_e2e_gateway import cacheable
    assert cacheable("/api/v2/fleet") and cacheable("/api/v2/vehicles/vehicle-003/state")
    for path in ("/api/v2/fleet?x=1", "/api/v2/vehicles/vehicle-004/state", "/api/v1/fleet",
                 "/api/v2/diagnostics/actions", "/api/v2/vehicles/vehicle-001/state/x"):
        assert not cacheable(path)
