"""Scenario control: request validation, idempotency, results and the apply queue."""

import json
import os
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from scenario_control import ScenarioControl  # noqa: E402

T0 = datetime(2026, 11, 27, 12, 0, 0, tzinfo=timezone.utc)


def body(action="INJECT_SCENARIO", vehicle="vehicle-002", action_id="a-1", **extra):
    payload = {"vehicleId": vehicle, "action": action, "scenario": "LIDAR_OBSTRUCTION",
               "actionId": action_id, "traceId": "t-1", **extra}
    return json.dumps(payload).encode()


class Applier:
    """Plays the fleet runner's main loop: drain, then complete."""

    def __init__(self, control, ok=True):
        self.control, self.ok, self.applied = control, ok, []
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        while not self._stop.is_set():
            for change in self.control.drain():
                self.applied.append(change)
                self.control.complete(change, self.ok, {"event": "test"})
            time.sleep(0.005)

    def close(self):
        self._stop.set()
        self.thread.join()


@pytest.fixture
def control():
    c = ScenarioControl("vehicle-002", clock=lambda: T0)
    applier = Applier(c)
    yield c, applier
    applier.close()


def test_inject_ack_echoes_identity_and_active_true(control):
    c, _ = control
    assert c.handle_post(body()) == (200, {
        "vehicleId": "vehicle-002", "action": "INJECT_SCENARIO", "scenario": "LIDAR_OBSTRUCTION",
        "actionId": "a-1", "traceId": "t-1", "active": True})
    assert c.active is True


def test_clear_ack_has_active_false(control):
    c, _ = control
    c.handle_post(body())
    status, reply = c.handle_post(body("CLEAR_SCENARIO", action_id="a-2"))
    assert (status, reply["active"], c.active) == (200, False, False)


def test_wrong_vehicle_is_409_without_state_change(control):
    c, applier = control
    status, _ = c.handle_post(body(vehicle="vehicle-001"))
    assert (status, c.active, applier.applied) == (409, False, [])


@pytest.mark.parametrize("payload", [
    {"action": "RESTART_APP"},
    {"scenario": "COOLING_SYSTEM_FAILURE"},
    {"action": "EXPLODE"},
])
def test_restart_app_and_unknown_scenario_are_422(control, payload):
    c, applier = control
    data = json.loads(body())
    data.update(payload)
    status, _ = c.handle_post(json.dumps(data).encode())
    assert (status, applier.applied) == (422, [])


@pytest.mark.parametrize("raw", [
    b"not json",
    b'{"vehicleId":"vehicle-002","vehicleId":"vehicle-002","action":"INJECT_SCENARIO",'
    b'"scenario":"LIDAR_OBSTRUCTION","actionId":"a","traceId":"t"}',
    json.dumps({"vehicleId": "vehicle-002", "action": "INJECT_SCENARIO",
                "scenario": "LIDAR_OBSTRUCTION", "traceId": "t"}).encode(),
    body(action_id="  "),
    body(action_id=" a-1"),
    json.dumps({"vehicleId": "vehicle-002", "action": "INJECT_SCENARIO",
                "scenario": "LIDAR_OBSTRUCTION", "actionId": 7, "traceId": "t"}).encode(),
    b"[]",
    b"x" * 65537,
])
def test_malformed_bodies_are_400(control, raw):
    c, applier = control
    status, _ = c.handle_post(raw)
    assert (status, c.active, applier.applied) == (400, False, [])


def test_same_action_id_same_payload_returns_original_reply_without_second_apply(control):
    c, applier = control
    first = c.handle_post(body())
    assert c.handle_post(body()) == first
    assert len(applier.applied) == 1


def test_same_action_id_different_payload_is_409(control):
    c, _ = control
    c.handle_post(body())
    assert c.handle_post(body("CLEAR_SCENARIO"))[0] == 409


def test_not_applied_within_timeout_is_504():
    c = ScenarioControl("vehicle-002", clock=lambda: T0)
    assert c.handle_post(body(), timeout=0.05)[0] == 504


def test_stop_while_waiting_is_503():
    c = ScenarioControl("vehicle-002", clock=lambda: T0)
    result = {}
    waiter = threading.Thread(target=lambda: result.update(r=c.handle_post(body(), timeout=2.0)))
    waiter.start()
    time.sleep(0.05)
    c.stop()
    waiter.join()
    assert result["r"][0] == 503
    assert c.handle_post(body(action_id="a-9"), timeout=0.05)[0] == 503


def test_result_lifecycle():
    c = ScenarioControl("vehicle-002", clock=lambda: T0)
    assert c.handle_result("a-1")[0] == 404
    threading.Thread(target=lambda: c.handle_post(body(), timeout=2.0), daemon=True).start()
    deadline = time.monotonic() + 1
    changes = []
    while not changes and time.monotonic() < deadline:
        changes = c.drain()
    assert c.handle_result("a-1") == (200, {
        "vehicleId": "vehicle-002", "actionId": "a-1", "traceId": "t-1",
        "status": "EXECUTING", "executionStartedAt": "2026-11-27T12:00:00.000000Z"})
    c.complete(changes[0], True, {})
    assert c.handle_result("a-1")[1]["status"] == "SUCCEEDED"


def test_failed_apply_reports_failed_and_keeps_state():
    c = ScenarioControl("vehicle-002", clock=lambda: T0)
    applier = Applier(c, ok=False)
    try:
        c.handle_post(body())
        assert (c.handle_result("a-1")[1]["status"], c.active) == ("FAILED", False)
    finally:
        applier.close()


def test_inject_twice_second_is_noop_change(control):
    c, applier = control
    c.handle_post(body())
    status, reply = c.handle_post(body(action_id="a-2"))
    assert (status, reply["active"]) == (200, True)
    assert [change.noop for change in applier.applied] == [False, True]


def test_concurrent_posts_for_two_controls_apply_once_each():
    controls = [ScenarioControl(v, clock=lambda: T0) for v in ("vehicle-001", "vehicle-002")]
    appliers = [Applier(c) for c in controls]
    results = {}
    threads = [threading.Thread(target=lambda c=c: results.update(
        {c.vehicle_id: c.handle_post(body(vehicle=c.vehicle_id, action_id=c.vehicle_id))}))
        for c in controls]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    for a in appliers:
        a.close()
    assert {v: r[0] for v, r in results.items()} == {"vehicle-001": 200, "vehicle-002": 200}
    assert [[ch.vehicle_id for ch in a.applied] for a in appliers] == [["vehicle-001"], ["vehicle-002"]]


def test_reply_active_reports_the_world_state_given_by_the_runner():
    """A timeline may change the world between HTTP calls; the reply follows the world."""
    c = ScenarioControl("vehicle-002", clock=lambda: T0)
    stop = threading.Event()

    def apply_world_without_obstruction():
        while not stop.is_set():
            for change in c.drain():
                c.complete(change, True, {}, world_active=False)
            time.sleep(0.005)

    worker = threading.Thread(target=apply_world_without_obstruction, daemon=True)
    worker.start()
    try:
        status, reply = c.handle_post(body())
    finally:
        stop.set()
        worker.join()
    assert (status, reply["active"], c.active) == (200, False, False)


def test_drain_hands_over_one_change_per_tick_so_reversals_get_their_own_frame():
    c = ScenarioControl("vehicle-002", clock=lambda: T0)
    replies = []
    for action, action_id in (("INJECT_SCENARIO", "i"), ("CLEAR_SCENARIO", "c")):
        threading.Thread(target=lambda a=action, i=action_id: replies.append(
            c.handle_post(body(a, action_id=i), timeout=2.0)), daemon=True).start()
    deadline = time.monotonic() + 1
    while len(c._pending) < 2 and time.monotonic() < deadline:
        time.sleep(0.005)
    first = c.drain()
    assert [ch.action for ch in first] == ["INJECT_SCENARIO"]
    c.complete(first[0], True, {}, world_active=True)
    second = c.drain()
    assert [ch.action for ch in second] == ["CLEAR_SCENARIO"]
    c.complete(second[0], True, {}, world_active=False)
    assert c.drain() == []


def test_view_request_is_taken_once_and_changes_nothing_else():
    control = ScenarioControl("vehicle-002", clock=lambda: T0)
    assert control.take_view() is False
    control.request_view()
    assert control.take_view() is True
    assert control.take_view() is False
    assert control.active is False
    assert control.drain() == []


def test_demo_faults_are_queued_in_order_and_taken_once():
    control = ScenarioControl("vehicle-002", clock=lambda: T0)
    control.request_fault("SENSOR_FAILURE", "INJECT")
    control.request_fault("SOURCE_PAUSE", "CLEAR")
    assert control.take_faults() == ["DEGRADE_START", "DROPOUT_END"]
    assert control.take_faults() == []
    assert control.drain() == [] and control.active is False


@pytest.mark.parametrize("fault,action", [("LIDAR_OBSTRUCTION", "INJECT"), ("SENSOR_FAILURE", "START"),
                                          (None, "INJECT"), ("SOURCE_PAUSE", 1)])
def test_unknown_demo_faults_are_refused(fault, action):
    control = ScenarioControl("vehicle-002", clock=lambda: T0)
    with pytest.raises(ValueError):
        control.request_fault(fault, action)
    assert control.take_faults() == []
