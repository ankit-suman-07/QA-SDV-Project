"""Read-only project endpoint backed by the native OpenSOVD CDA fault read."""

import argparse
from dataclasses import dataclass
import fcntl
import hmac
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import re
from pathlib import Path
from threading import Lock
from time import monotonic


VEHICLES = ("vehicle-001", "vehicle-002", "vehicle-003")
FAULTS = {
    "LIDAR_OBSTRUCTION": ("lidar-obstruction", "F1D001"),
    "LIDAR_SENSOR_FAILURE": ("lidar-sensor-failure", "F1D002"),
}
CDA_ROOT = "/vehicle/v15"
NATIVE_FAULTS = CDA_ROOT + "/components/flxc1000/faults?status%5BtestFailed%5D=true"
MEMORY = "/flxc1000/dtc/Standard"
PROJECTION = ("availability", "healthStatus", "recoveryState", "recoveryStartedAt",
              "sourceTimestamp", "sourceSilent", "sessionId", "sessionGeneration",
              "lastEventId", "sequence", "frame")


class DiagnosticError(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status = status
        self.code = code


def remaining(deadline):
    timeout = deadline - monotonic()
    if timeout <= 0:
        raise DiagnosticError(504, "diagnostic-deadline")
    return timeout


def request_json(port, method, path, deadline, *, body=None, token=None, expected=(200,)):
    headers = {"Connection": "close"}
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    if body is not None:
        headers["Content-Type"] = "application/json"
    connection = HTTPConnection("127.0.0.1", port, timeout=remaining(deadline))
    try:
        connection.request(method, path, json.dumps(body) if body is not None else None, headers)
        response = connection.getresponse()
        remaining(deadline)
        if response.status == 504:
            raise DiagnosticError(504, "provider-deadline")
        if response.status not in expected:
            raise DiagnosticError(502, "provider-response")
        raw = bytearray()
        while True:
            # read1 returns after a single buffered read so the overall deadline
            # is rechecked while receiving the body.
            time_left = remaining(deadline)
            if connection.sock is not None:
                connection.sock.settimeout(time_left)
            chunk = response.read1(min(8192, 65537 - len(raw)))
            if not chunk:
                break
            raw.extend(chunk)
            if len(raw) > 65536:
                raise DiagnosticError(502, "provider-body-too-large")
        remaining(deadline)
        return json.loads(raw) if raw else None
    except TimeoutError as error:
        raise DiagnosticError(504, "provider-deadline") from error
    except (OSError, HTTPException, ValueError, RecursionError) as error:
        raise DiagnosticError(502, "provider-unavailable") from error
    finally:
        connection.close()


@dataclass(frozen=True)
class Vehicle:
    id: str
    cda_port: int
    ecu_port: int
    read_token: str
    cda_secret: str


class Adapter:
    def __init__(self, spring_port, vehicles, deadline_seconds):
        if not math.isfinite(deadline_seconds) or deadline_seconds <= 0:
            raise ValueError("deadline must be finite and positive")
        self.vehicles = {vehicle.id: vehicle for vehicle in vehicles}
        ports = [spring_port] + [port for v in vehicles for port in (v.cda_port, v.ecu_port)]
        if set(self.vehicles) != set(VEHICLES) or len(vehicles) != len(VEHICLES):
            raise ValueError("configure one diagnostic provider for each registered vehicle")
        if len(set(ports)) != len(ports) or any(not 1 <= port <= 65535 for port in ports):
            raise ValueError("Spring and diagnostic ports must be distinct and valid")
        for tokens in ({v.read_token for v in vehicles}, {v.cda_secret for v in vehicles}):
            if "" in tokens or len(tokens) != len(VEHICLES):
                raise ValueError("each vehicle needs its own diagnostic credentials")
        self.locks = {vehicle.id: Lock() for vehicle in vehicles}
        self.spring_port = spring_port
        self.deadline_seconds = deadline_seconds

    def read(self, target, authorization):
        token = (authorization or "").encode("utf-8")
        caller = next((v.id for v in self.vehicles.values()
                       if hmac.compare_digest(token, f"Bearer {v.read_token}".encode())), None)
        if caller is None:
            raise DiagnosticError(401, "authentication-required")
        if target not in self.vehicles:
            raise DiagnosticError(404, "unknown-vehicle")
        if caller != target:
            raise DiagnosticError(403, "vehicle-scope-denied")

        deadline = monotonic() + self.deadline_seconds
        lock = self.locks[target]
        if not lock.acquire(timeout=remaining(deadline)):
            raise DiagnosticError(504, "diagnostic-deadline")
        try:
            return self.read_locked(self.vehicles[target], deadline)
        finally:
            lock.release()

    def read_locked(self, vehicle, deadline):
        state = request_json(self.spring_port, "GET", f"/api/v2/vehicles/{vehicle.id}/state", deadline)
        if not isinstance(state, dict) or state.get("vehicleId") != vehicle.id:
            raise DiagnosticError(502, "spring-vehicle-mismatch")
        if state.get("availability") == "UNAVAILABLE":
            raise DiagnosticError(503, "vehicle-data-unavailable")
        if state.get("availability") not in ("AVAILABLE", "STALE"):
            raise DiagnosticError(502, "invalid-spring-projection")
        codes = state.get("activeFaults")
        health = state.get("healthStatus")
        if (not isinstance(codes, list) or any(not isinstance(c, str) or c not in FAULTS for c in codes)
                or len(set(codes)) != len(codes) or health not in ("HEALTHY", "WARNING", "CRITICAL")
                or bool(codes) != (health != "HEALTHY")
                or any(not isinstance(state.get(key), str) or not state[key]
                       for key in ("sourceTimestamp", "lastEventId", "sessionId"))):
            raise DiagnosticError(502, "invalid-spring-projection")

        auth = request_json(vehicle.cda_port, "POST", CDA_ROOT + "/authorize", deadline,
                            body={"client_id": "sdv-diagnostic-bridge", "client_secret": vehicle.cda_secret})
        if not isinstance(auth, dict) or not isinstance(auth.get("access_token"), str) or not auth["access_token"]:
            raise DiagnosticError(502, "cda-authorization-failed")

        expected = {FAULTS[code][1]: code for code in codes}
        for _, dtc in FAULTS.values():
            if dtc in expected:
                request_json(vehicle.ecu_port, "PUT", MEMORY, deadline, expected=(201,),
                             body={"id": dtc, "status": None, "statusMask": "29", "emissionsRelated": False})
            else:
                request_json(vehicle.ecu_port, "DELETE", f"{MEMORY}/{dtc}", deadline)
        native = request_json(vehicle.cda_port, "GET", NATIVE_FAULTS, deadline, token=auth["access_token"])

        items = native.get("items") if isinstance(native, dict) else None
        if not isinstance(items, list):
            raise DiagnosticError(502, "invalid-native-fault-collection")
        seen = set()
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("code"), str):
                raise DiagnosticError(502, "invalid-native-fault")
            code = item["code"]
            status = item.get("status")
            if (code not in expected or code in seen or item.get("scope") != "FaultMem"
                    or not isinstance(status, dict) or status.get("test_failed") is not True):
                raise DiagnosticError(502, "native-fault-set-mismatch")
            seen.add(code)
        if seen != expected.keys():
            raise DiagnosticError(502, "native-fault-set-mismatch")
        return {
            "vehicleId": vehicle.id,
            **{key: state.get(key) for key in PROJECTION},
            "componentId": "flxc1000",
            "items": [
                {**item, "projectFaultCode": expected[item["code"]],
                 "projectFaultId": FAULTS[expected[item["code"]]][0], "projectSeverity": health}
                for item in items
            ],
        }


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        route = re.fullmatch(r"/api/v2/opensovd/vehicles/([^/]+)/faults", self.path)
        if route is None:
            self.reply(404, {"error": "unknown-route"})
            return
        target = route[1]
        try:
            result = self.server.adapter.read(target, self.headers.get("Authorization"))
        except DiagnosticError as error:
            self.reply(error.status, {"error": error.code})
        else:
            self.reply(200, result)

    def reply(self, status, result):
        data = json.dumps(result, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if status == 401:
            self.send_header("WWW-Authenticate", "Bearer")
        self.end_headers()
        self.wfile.write(data)


def runtime_adapter(runtime, spring_port, deadline):
    routes = json.loads((runtime / "routes.json").read_text())
    vehicles = []
    for target in VEHICLES:
        config = routes[target]
        directory = runtime / target
        read_token = (directory / "read-token").read_text().strip()
        cda_secret = (directory / "cda-secret").read_text().strip()
        if not all(re.fullmatch(r"[0-9a-f]{64}", value) for value in (read_token, cda_secret)):
            raise ValueError("diagnostic credentials must be 32-byte hexadecimal secrets")
        vehicles.append(Vehicle(target, config["cda"], config["ecu"], read_token, cda_secret))
    return Adapter(spring_port, vehicles, deadline)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--spring-port", type=int, required=True)
    parser.add_argument("--port", type=int, default=20001)
    parser.add_argument("--deadline", type=float, default=2.0)
    args = parser.parse_args()
    adapter = runtime_adapter(args.runtime, args.spring_port, args.deadline)
    with (args.runtime / "adapter.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
            server.adapter = adapter
            server.serve_forever()


if __name__ == "__main__":
    main()
