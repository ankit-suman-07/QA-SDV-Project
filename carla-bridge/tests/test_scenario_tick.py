"""A scenario action is reported only after its simulation tick (review of #72).

apply_and_tick applies the due changes, ticks the world, and only then completes
the HTTP actions: SUCCEEDED once the tick produced the frame the change was
applied for, FAILED if the tick raised. Fake world, real ScenarioControl.
"""

import json
import os
import sys
import threading
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.modules.setdefault("carla", types.ModuleType("carla"))

from fleet_runner import apply_and_tick  # noqa: E402
from scenario_control import ScenarioControl  # noqa: E402

FRAME = 500


class FakeScenarioWorld:
    def __init__(self):
        self.props = set()

    def advance(self, frame, seconds):
        return []

    def active(self, vid):
        return vid in self.props

    def apply(self, vid, action, trigger, ids, frame, seconds):
        if action == "INJECT_SCENARIO":
            self.props.add(vid)
        return True, json.dumps({"vehicleId": vid, "frame": frame, "action": action})


class TickWorld:
    def __init__(self, control, *, fails=False, frame=FRAME):
        self.control, self.fails, self.frame = control, fails, frame
        self.status_during_tick = None

    def tick(self):
        self.status_during_tick = self.control.handle_result("a-1")[1].get("status")
        if self.fails:
            raise RuntimeError("time-out of 30000ms while waiting for the simulator")
        return self.frame


def post_inject(control):
    reply = {}
    body = json.dumps({"vehicleId": "vehicle-002", "action": "INJECT_SCENARIO",
                       "scenario": "LIDAR_OBSTRUCTION", "actionId": "a-1", "traceId": "t-1"})
    worker = threading.Thread(target=lambda: reply.update(r=control.handle_post(body, timeout=5)))
    worker.start()
    while not control._pending:  # queued, waiting for the runner
        pass
    return worker, reply


def run_tick(world_cls_kwargs):
    control = ScenarioControl("vehicle-002")
    worker, reply = post_inject(control)
    world = TickWorld(control, **world_cls_kwargs)
    truth = []
    types_truth = types.SimpleNamespace(write=truth.append)
    outcome = None
    try:
        outcome = apply_and_tick(world, FakeScenarioWorld(), {"vehicle-002": control}, [],
                                 types_truth, FRAME, 50.0)
    except RuntimeError as error:
        outcome = error
    worker.join(5)
    run_tick.truth = truth
    return control, world, reply["r"], outcome


def test_success_is_reported_only_after_the_tick():
    control, world, (status, body), wanted = run_tick({})
    assert world.status_during_tick == "EXECUTING"  # not SUCCEEDED before the tick
    assert wanted == FRAME
    assert status == 200 and body["active"] is True
    assert control.handle_result("a-1")[1]["status"] == "SUCCEEDED"


def test_tick_failure_reports_the_action_failed_and_reraises():
    control, world, (status, body), outcome = run_tick({"fails": True})
    assert isinstance(outcome, RuntimeError)
    assert status == 500
    assert control.handle_result("a-1")[1]["status"] == "FAILED"


def test_a_tick_that_lands_on_another_frame_is_not_success():
    control, world, (status, body), wanted = run_tick({"frame": FRAME + 1})
    assert status == 500
    assert control.handle_result("a-1")[1]["status"] == "FAILED"


def test_ground_truth_is_recorded_after_a_verified_tick():
    run_tick({})
    assert [json.loads(line)["action"] for line in run_tick.truth] == ["INJECT_SCENARIO"]


def test_failed_tick_records_no_ground_truth():
    run_tick({"fails": True})
    assert run_tick.truth == []


def test_unexpected_frame_records_no_ground_truth():
    run_tick({"frame": FRAME + 1})
    assert run_tick.truth == []


def test_timeline_step_ground_truth_waits_for_the_verified_tick():
    world = TickWorld(ScenarioControl("vehicle-001"), fails=True)
    world.control.handle_result = lambda action_id: (404, {})
    truth = []
    step = types.SimpleNamespace(vehicle_id="vehicle-002", action="INJECT_SCENARIO")
    with pytest.raises(RuntimeError):
        apply_and_tick(world, FakeScenarioWorld(), {}, [step],
                       types.SimpleNamespace(write=truth.append), FRAME, 50.0)
    assert truth == []


class ConfirmingWorld(FakeScenarioWorld):
    def __init__(self):
        super().__init__()
        self.confirmed, self.settled = [], []

    def apply(self, vid, action, trigger, ids, frame, seconds):
        self.props.add(vid)
        return True, json.dumps({"vehicleId": vid, "event": "INJECTED"})

    def confirm(self, vid, event):
        self.confirmed.append((vid, event))

    def settle_reactions(self, verified, discard=frozenset()):
        self.settled.append((verified, set(discard)))


class PlainWorld:
    def __init__(self, frame=FRAME, fails=False):
        self.frame, self.fails = frame, fails

    def tick(self):
        if self.fails:
            raise RuntimeError("simulator time-out")
        return self.frame


@pytest.mark.parametrize("world,written", [(PlainWorld(), True), (PlainWorld(frame=FRAME + 1), False),
                                           (PlainWorld(fails=True), False)])
def test_vehicle_events_and_inject_confirmation_wait_for_the_verified_tick(world, written):
    step = types.SimpleNamespace(vehicle_id="vehicle-002", action="INJECT_SCENARIO")
    scenario_world, truth = ConfirmingWorld(), []
    braking = json.dumps({"vehicleId": "vehicle-001", "event": "BRAKING"})
    try:
        apply_and_tick(world, scenario_world, {}, [step], types.SimpleNamespace(write=truth.append),
                       FRAME, 50.0, vehicle_lines=[braking])
    except RuntimeError:
        pass
    assert (len(truth) == 2) is written and (braking in truth) is written
    assert scenario_world.confirmed == ([("vehicle-002", "INJECTED")] if written else [])
    assert [v for v, _ in scenario_world.settled] == [written]   # kept only after a verified tick



def test_reactions_of_a_vehicle_changed_on_the_same_tick_are_dropped():
    step = types.SimpleNamespace(vehicle_id="vehicle-002", action="CLEAR_SCENARIO")
    scenario_world, truth = ConfirmingWorld(), []
    braking_002 = json.dumps({"vehicleId": "vehicle-002", "event": "BRAKING"})
    braking_001 = json.dumps({"vehicleId": "vehicle-001", "event": "BRAKING"})
    apply_and_tick(PlainWorld(), scenario_world, {}, [step], types.SimpleNamespace(write=truth.append),
                   FRAME, 50.0, vehicle_lines=[braking_002, braking_001])
    assert braking_001 in truth and braking_002 not in truth   # the change overrode that reaction
    assert scenario_world.settled == [(True, {"vehicle-002"})]
