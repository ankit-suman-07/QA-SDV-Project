"""Run bounded OpenSOVD/CDA verification on a dedicated local Docker runtime."""

import argparse
from contextlib import ExitStack
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import subprocess
import tempfile
from threading import Thread
from time import monotonic, sleep

from prepare_runtime import prepare
from service import (CDA_ROOT, NATIVE_FAULTS, VEHICLES, DiagnosticError, Handler,
                     request_json, runtime_adapter)


HERE = Path(__file__).resolve().parent
SOURCE_TIME = "2026-11-30T13:00:00.123Z"


class Spring(BaseHTTPRequestHandler):
    def do_GET(self):
        vehicle = self.path.removeprefix("/api/v2/vehicles/").removesuffix("/state")
        if vehicle not in VEHICLES or self.path != f"/api/v2/vehicles/{vehicle}/state":
            self.send_error(404)
            return
        if self.server.delay:
            sleep(self.server.delay)
        health, availability, faults, recovery = self.server.states[vehicle]
        payload = json.dumps({
            "vehicleId": vehicle, "healthStatus": health, "availability": availability,
            "activeFaults": faults, "recoveryState": recovery,
            "sourceTimestamp": SOURCE_TIME if health else None,
            "sourceSilent": False if health else None,
            "sessionId": "controlled-session" if health else None,
            "sessionGeneration": 1 if health else None,
            "lastEventId": f"{vehicle}-event" if health else None,
        }).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        try:
            self.wfile.write(payload)
        except BrokenPipeError:
            pass

    def log_message(self, *_args):
        pass


def start_http(scope, handler):
    server = scope.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), handler))
    Thread(target=server.serve_forever, daemon=True).start()
    scope.callback(server.shutdown)
    return server


def compose(runtime, target, *args):
    subprocess.run(["docker", "compose", "-f", str(HERE / "compose.yaml"),
                    "--env-file", str(runtime / target / "compose.env"), *args],
                   check=True, timeout=45)


def call(port, method, path, *, token=None, body=None, timeout=3):
    connection = HTTPConnection("127.0.0.1", port, timeout=timeout)
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    try:
        connection.request(method, path, json.dumps(body) if body else None, headers)
        response = connection.getresponse()
        data = response.read()
        return response.status, json.loads(data) if data and response.headers.get_content_type() == "application/json" else None
    finally:
        connection.close()


def wait_native(vehicle):
    expires = monotonic() + 45
    body = {"client_id": "sdv-diagnostic-bridge", "client_secret": vehicle.cda_secret}
    while monotonic() < expires:
        try:
            status, _ = call(vehicle.cda_port, "GET", "/health/ready")
            if status == 204:
                auth = request_json(vehicle.cda_port, "POST", CDA_ROOT + "/authorize",
                                    monotonic() + 3, body=body)
                result = request_json(vehicle.cda_port, "GET", NATIVE_FAULTS,
                                      monotonic() + 3, token=auth["access_token"])
                assert result == {"items": []}, result
                return auth["access_token"]
        except (OSError, ValueError, DiagnosticError):
            sleep(1)
    raise TimeoutError(f"native CDA/DoIP read did not become ready for {vehicle.id}")


def verify(handoff, first_port):
    with ExitStack() as scope:
        scratch = Path(scope.enter_context(tempfile.TemporaryDirectory(prefix="sdv-sovd-verify-")))
        runtime = scratch / "runtime"
        with ExitStack() as ports:
            for port in range(first_port, first_port + 6):
                listener = ports.enter_context(socket.socket())
                listener.bind(("127.0.0.1", port))
        prepare(handoff, runtime, first_port)
        spring = start_http(scope, Spring)
        spring.delay = 0
        spring.states = {
            VEHICLES[0]: ("HEALTHY", "AVAILABLE", [], "NONE"),
            VEHICLES[1]: ("WARNING", "AVAILABLE", ["LIDAR_OBSTRUCTION"], "NONE"),
            VEHICLES[2]: ("CRITICAL", "STALE", ["LIDAR_SENSOR_FAILURE"], "RECOVERING"),
        }
        gateway = start_http(scope, Handler)
        adapter = runtime_adapter(runtime, spring.server_port, 2)
        gateway.adapter = adapter
        cda_tokens = {}
        for target in VEHICLES:
            scope.callback(compose, runtime, target, "down", "--timeout", "5")
            compose(runtime, target, "up", "-d", "--pull", "never")
            cda_tokens[target] = wait_native(adapter.vehicles[target])

        def gateway_read(target, token):
            return call(gateway.server_port, "GET", f"/api/v2/opensovd/vehicles/{target}/faults", token=token)

        expected_codes = ([], ["F1D001"], ["F1D002"])
        for target, codes in zip(VEHICLES, expected_codes, strict=True):
            vehicle = adapter.vehicles[target]
            record = "/flxc1000/record"
            status, _ = call(vehicle.ecu_port, "POST", record)
            assert status == 204, status
            status, projection = gateway_read(target, vehicle.read_token)
            assert status == 200, (status, projection)
            recorded_status, frames = call(vehicle.ecu_port, "DELETE", record)
            assert recorded_status == 200 and "190201" in frames, frames
            assert projection["vehicleId"] == target and projection["sourceTimestamp"] == SOURCE_TIME
            assert projection["lastEventId"] == f"{target}-event"
            assert [item["code"] for item in projection["items"]] == codes, projection
            assert (projection["healthStatus"], projection["availability"],
                    [item["projectFaultCode"] for item in projection["items"]],
                    projection["recoveryState"]) == spring.states[target], projection
            assert all(item["projectSeverity"] == projection["healthStatus"]
                       for item in projection["items"])
            print(json.dumps({"status": status, "udsRequests": frames, "response": projection}), flush=True)

        first, second, third = (adapter.vehicles[v] for v in VEHICLES)
        assert gateway_read(second.id, first.read_token)[0] == 403
        assert gateway_read(first.id, None)[0] == 401
        assert gateway_read(first.id, "invalid")[0] == 401
        assert gateway_read("vehicle-004", first.read_token)[0] == 404
        assert call(gateway.server_port, "DELETE",
                    f"/api/v2/opensovd/vehicles/{first.id}/faults", token=first.read_token)[0] == 501
        assert call(first.cda_port, "POST", CDA_ROOT + "/authorize",
                    body={"client_id": "sdv-diagnostic-bridge", "client_secret": "invalid"})[0] == 403
        assert call(first.cda_port, "GET", NATIVE_FAULTS, token=cda_tokens[second.id])[0] in (401, 403)
        print("Caller scope, unknown target, read-only boundary and distinct native JWT signing checked", flush=True)

        spring.states[third.id] = (None, "UNAVAILABLE", None, None)
        assert gateway_read(third.id, third.read_token) == (503, {"error": "vehicle-data-unavailable"})
        print("Unavailable Spring snapshot produced HTTP 503", flush=True)

        spring.states[second.id] = ("HEALTHY", "AVAILABLE", [], "NONE")
        status, cleared = gateway_read(second.id, second.read_token)
        assert status == 200 and cleared["items"] == [], cleared
        print("Next authoritative healthy read removed the previously active simulated DTC", flush=True)

        spring.delay = 3
        started = monotonic()
        status, error = gateway_read(first.id, first.read_token)
        elapsed = monotonic() - started
        assert status == 504 and 1.7 <= elapsed <= 2.5, (status, error, elapsed)
        print(f"Delayed Spring read produced HTTP 504 after {elapsed:.3f} s", flush=True)
        spring.delay = 0

        compose(runtime, first.id, "stop", "--timeout", "5", "ecu")
        status, error = call(first.cda_port, "GET", NATIVE_FAULTS, token=cda_tokens[first.id], timeout=20)
        assert status in (502, 503, 504) and error.get("items") is None, (status, error)
        print(json.dumps({"stoppedEcuNativeStatus": status, "nativeError": error}), flush=True)
        assert gateway_read(first.id, first.read_token) == (502, {"error": "provider-unavailable"})
        assert gateway_read(second.id, second.read_token)[0] == 200
        print("Stopped simulator produced HTTP 502 at the adapter and another vehicle remained available", flush=True)


if __name__ == "__main__":
    import os

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--handoff", type=Path, required=True)
    parser.add_argument("--first-port", type=int, default=21240)
    args = parser.parse_args()
    os.umask(0o077)
    verify(args.handoff.resolve(), args.first_port)
