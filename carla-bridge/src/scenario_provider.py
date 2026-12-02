"""Scenario provider HTTP endpoints, one server per vehicle (standard library only).

POST /api/v1/scenarios/actions  -> ScenarioControl.handle_post
GET  /actions/{actionId}        -> ScenarioControl.handle_result
POST /api/v1/view               -> ScenarioControl.request_view (demo: window camera only)
POST /api/v1/fault              -> ScenarioControl.request_fault (demo: sensor fault / source pause)
Loopback-only mock boundary (V2-C7): no authentication, bodies capped at 64 KiB.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from scenario_control import MAX_BODY

ACTIONS_PATH = "/api/v1/scenarios/actions"
RESULT_PREFIX = "/actions/"
VIEW_PATH = "/api/v1/view"
FAULT_PATH = "/api/v1/fault"


def _handler(control):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status, payload):
            data = json.dumps(payload, separators=(",", ":")).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            if self.path == VIEW_PATH:
                self.close_connection = True
                if self.headers.get("Origin") is not None:
                    # Only the demo gateway (server side, no Origin) may move the camera,
                    # not a web page in the presenter's browser.
                    self._send(403, {"error": "browser origin refused"})
                    return
                control.request_view()
                self._send(202, {"vehicleId": control.vehicle_id, "view": "requested"})
                return
            if self.path == FAULT_PATH:
                self._fault()
                return
            if self.path != ACTIONS_PATH:
                self._send(404, {"error": "not found"})
                return
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                self._send(400, {"error": "Content-Length required"})
                return
            if length < 0 or length > MAX_BODY:
                self.close_connection = True
                self._send(400, {"error": "body too large"})
                return
            self._send(*control.handle_post(self.rfile.read(length)))

        def _fault(self):
            if self.headers.get("Origin") is not None:  # only the demo gateway, server side
                self.close_connection = True
                self._send(403, {"error": "browser origin refused"})
                return
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                length = -1
            if length < 0 or length > MAX_BODY:
                self.close_connection = True
                self._send(400, {"error": "bad Content-Length"})
                return
            try:
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise ValueError("expected an object")
                control.request_fault(data.get("fault"), data.get("action"))
            except ValueError as error:  # JSONDecodeError and UnicodeDecodeError included
                self._send(400, {"error": str(error)})
                return
            self._send(202, {"vehicleId": control.vehicle_id, "fault": data["fault"],
                             "action": data["action"]})

        def do_GET(self):
            action_id = self.path[len(RESULT_PREFIX):] if self.path.startswith(RESULT_PREFIX) else ""
            if not action_id or "/" in action_id:
                self._send(404, {"error": "not found"})
                return
            self._send(*control.handle_result(action_id))

        def log_message(self, fmt, *args):
            pass

    return Handler


def serve(control, port, host="0.0.0.0"):
    """Start a provider for one vehicle in a daemon thread; returns the server."""
    httpd = ThreadingHTTPServer((host, port), _handler(control))
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd
