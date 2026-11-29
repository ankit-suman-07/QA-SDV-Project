"""Scenario provider HTTP endpoints, checked with a real server on a free port."""

import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from scenario_provider import serve  # noqa: E402
from scenario_control import ScenarioControl  # noqa: E402


@pytest.fixture
def server():
    control = ScenarioControl("vehicle-002")
    httpd = serve(control, 0)
    stop = threading.Event()

    def apply():
        while not stop.is_set():
            for change in control.drain():
                control.complete(change, True, {})
            time.sleep(0.005)

    threading.Thread(target=apply, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    stop.set()
    httpd.shutdown()
    httpd.server_close()


def call(url, data=None, headers=None):
    request = urllib.request.Request(url, data=data, headers=headers or {},
                                     method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, response.headers.get("Content-Type"), json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, error.headers.get("Content-Type"), json.loads(error.read() or b"{}")


def adapter_accepts(ack, request):
    """Mirror of HttpSimulatorControlAdapter's acknowledgement checks (not imported)."""
    return (isinstance(ack, dict)
            and all(isinstance(ack.get(k), str) and ack[k] == request[k]
                    for k in ("vehicleId", "action", "scenario", "actionId", "traceId"))
            and isinstance(ack.get("active"), bool)
            and ack["active"] == (request["action"] == "INJECT_SCENARIO"))


REQUEST = {"vehicleId": "vehicle-002", "action": "INJECT_SCENARIO", "scenario": "LIDAR_OBSTRUCTION",
           "actionId": "a-1", "traceId": "t-1"}


def test_post_round_trip_satisfies_the_backend_adapter(server):
    status, kind, ack = call(server + "/api/v1/scenarios/actions", json.dumps(REQUEST).encode(),
                             {"Content-Type": "application/json"})
    assert (status, kind, adapter_accepts(ack, REQUEST)) == (200, "application/json", True)


def test_result_is_served_after_apply(server):
    call(server + "/api/v1/scenarios/actions", json.dumps(REQUEST).encode())
    status, _, result = call(server + "/actions/a-1")
    assert (status, result["status"], result["actionId"]) == (200, "SUCCEEDED", "a-1")


def test_unknown_paths_are_404(server):
    assert call(server + "/nope")[0] == 404
    assert call(server + "/nope", b"{}")[0] == 404


def test_oversized_content_length_is_400_without_reading(server):
    status, _, _ = call(server + "/api/v1/scenarios/actions", b"{}",
                        {"Content-Length": "70000"})
    assert status == 400


def test_wrong_vehicle_is_409(server):
    wrong = {**REQUEST, "vehicleId": "vehicle-001"}
    assert call(server + "/api/v1/scenarios/actions", json.dumps(wrong).encode())[0] == 409
