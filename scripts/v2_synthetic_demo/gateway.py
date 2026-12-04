"""Loopback dashboard and same-origin backend proxy, adapted from the V2 demo."""
import argparse
import http.server
import re
import threading
import time
import urllib.error
import urllib.request
from functools import partial

DIAGNOSTICS = "/api/v2/diagnostics/"
MAX_BODY = 65536
# Dashboard reads that make the backend read the twins from Ditto. Answered from a short
# cache so repeated polls (several tabs, overlapping refreshes) add no Ditto load.
CACHEABLE = re.compile(r"/api/v2/(fleet|vehicles/vehicle-00[1-3]/state)")


def cacheable(path):
    return CACHEABLE.fullmatch(path) is not None


def needs_token(path):
    return path.split("?", 1)[0].startswith(DIAGNOSTICS)


class Gateway(http.server.SimpleHTTPRequestHandler):
    backend = "http://127.0.0.1:8082"
    token = ""
    port = 3000
    cache_seconds = 2.0
    cache = {}          # path -> (stored at, status, payload, content type); 200 only
    cache_lock = threading.Lock()
    clock = staticmethod(time.monotonic)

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
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self.send_error(400)
            return
        if length < 0:
            self.send_error(400)
            return
        if length > MAX_BODY:
            self.send_error(413)
            return
        body = self.rfile.read(length) if length else None
        cached = method == "GET" and cacheable(self.path)
        if cached:
            with self.cache_lock:
                hit = self.cache.get(self.path)
            if hit is not None and self.clock() - hit[0] < self.cache_seconds:
                self._reply(*hit[1:])
                return
        url = self.backend + self.path
        request = urllib.request.Request(url, data=body, method=method)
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
        if cached and status == 200:
            with self.cache_lock:
                self.cache[self.path] = (self.clock(), status, payload, ctype)
        self._reply(status, payload, ctype)

    def _reply(self, status, payload, ctype):
        self.send_response(status)
        if ctype:
            self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if self.path.startswith("/api/"):
            self._proxy("GET")
        elif self._same_origin():
            super().do_GET()
        else:
            self.send_error(403)

    def do_POST(self):
        if self.path.startswith(DIAGNOSTICS):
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
    parser.add_argument("--cache-seconds", type=float, default=2.0,
                        help="serve repeated fleet/vehicle-state reads from cache (0 = off)")
    args = parser.parse_args()
    Gateway.backend = args.backend.rstrip("/")
    Gateway.port = args.port
    Gateway.cache_seconds = args.cache_seconds
    with open(args.token_file) as handle:
        Gateway.token = handle.read().strip()
    handler = partial(Gateway, directory=args.static_dir)
    http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler).serve_forever()


if __name__ == "__main__":
    main()
