"""Demo gateway: forwards /api to the backend and adds the token only for V2 diagnostics."""

import json
import threading
import urllib.error
import urllib.request
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from scripts.v2_e2e_gateway import Gateway, needs_token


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
