"""DEMO BRANCH ONLY: loopback gateway for the V2 dashboard.

Serves the dashboard files and forwards /api/* to the backend. Only V2 diagnostics
requests get the backend's action token as a Bearer header, read from a secret file;
the token never reaches the browser. Binds 127.0.0.1 only.

    python scripts/v2_e2e_gateway.py <static-dir> <token-file> [--port 3000] [--backend http://127.0.0.1:8082]
"""

import argparse
import http.server
import urllib.error
import urllib.request
from functools import partial

DIAGNOSTICS = "/api/v2/diagnostics/"
MAX_BODY = 65536


def needs_token(path):
    return path.split("?", 1)[0].startswith(DIAGNOSTICS)


class Gateway(http.server.SimpleHTTPRequestHandler):
    backend = "http://127.0.0.1:8082"
    token = ""
    port = 3000

    def _same_origin(self):
        """Refuse other sites' pages and DNS rebinding: Host must be this loopback
        gateway, and a browser-sent Origin must match it."""
        allowed = {f"localhost:{self.port}", f"127.0.0.1:{self.port}"}
        if self.headers.get("Host") not in allowed:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in {"http://" + a for a in allowed}

    def _proxy(self, method):
        if not self._same_origin():
            self.send_error(403, "cross-origin request refused")
            return
        if method == "POST" and not (self.headers.get("Content-Type") or "").startswith("application/json"):
            self.send_error(415, "application/json required")
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            self.send_error(413)
            return
        body = self.rfile.read(length) if length else None
        request = urllib.request.Request(self.backend + self.path, data=body, method=method)
        if self.headers.get("Content-Type"):
            request.add_header("Content-Type", self.headers["Content-Type"])
        request.add_header("Accept", self.headers.get("Accept", "application/json"))
        if needs_token(self.path):
            request.add_header("Authorization", "Bearer " + self.token)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                status, payload, ctype = response.status, response.read(), response.headers.get("Content-Type")
        except urllib.error.HTTPError as error:
            status, payload, ctype = error.code, error.read(), error.headers.get("Content-Type")
        except OSError:
            self.send_error(502, "backend unavailable")
            return
        self.send_response(status)
        if ctype:
            self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if self.path.startswith("/api/"):
            self._proxy("GET")
        else:
            super().do_GET()

    def do_POST(self):
        if self.path.startswith("/api/"):
            self._proxy("POST")
        else:
            self.send_error(405)

    def log_message(self, fmt, *args):  # no request bodies or headers in logs
        super().log_message(fmt, *args)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("static_dir")
    parser.add_argument("token_file")
    parser.add_argument("--port", type=int, default=3000)
    parser.add_argument("--backend", default="http://127.0.0.1:8082")
    args = parser.parse_args()
    Gateway.backend = args.backend.rstrip("/")
    Gateway.port = args.port
    with open(args.token_file) as handle:
        Gateway.token = handle.read().strip()
    handler = partial(Gateway, directory=args.static_dir)
    http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler).serve_forever()


if __name__ == "__main__":
    main()
