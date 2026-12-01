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

    def _proxy(self, method):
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
    with open(args.token_file) as handle:
        Gateway.token = handle.read().strip()
    handler = partial(Gateway, directory=args.static_dir)
    http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler).serve_forever()


if __name__ == "__main__":
    main()
