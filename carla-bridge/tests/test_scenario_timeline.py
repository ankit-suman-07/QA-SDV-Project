"""Scripted scenario timelines: loading, validation and due steps."""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from scenario_timeline import Step, due, load_timeline  # noqa: E402


def write(tmp_path, steps):
    path = tmp_path / "t.json"
    path.write_text(json.dumps(steps))
    return path


def test_steps_are_sorted_by_time_and_stable(tmp_path):
    path = write(tmp_path, [
        {"atSeconds": 15, "vehicleId": "vehicle-003", "action": "DROPOUT_END"},
        {"atSeconds": 5, "vehicleId": "vehicle-003", "action": "DROPOUT_START"},
        {"atSeconds": 15, "vehicleId": "vehicle-001", "action": "DEGRADE_START"},
    ])
    assert load_timeline(path) == [
        Step(5.0, "vehicle-003", "DROPOUT_START"),
        Step(15.0, "vehicle-003", "DROPOUT_END"),
        Step(15.0, "vehicle-001", "DEGRADE_START"),
    ]


@pytest.mark.parametrize("steps", [
    [{"atSeconds": 1, "vehicleId": "vehicle-004", "action": "DROPOUT_START"}],
    [{"atSeconds": 1, "vehicleId": "vehicle-001", "action": "RESTART_APP"}],
    [{"atSeconds": -1, "vehicleId": "vehicle-001", "action": "DROPOUT_START"}],
    [{"atSeconds": True, "vehicleId": "vehicle-001", "action": "DROPOUT_START"}],
    [{"atSeconds": 1, "vehicleId": "vehicle-001"}],
    {"atSeconds": 1},
])
def test_invalid_timelines_are_rejected_on_load(tmp_path, steps):
    with pytest.raises(ValueError):
        load_timeline(write(tmp_path, steps))


def test_every_action_is_accepted(tmp_path):
    actions = ["INJECT_OBSTRUCTION", "CLEAR_OBSTRUCTION", "DROPOUT_START", "DROPOUT_END",
               "DEGRADE_START", "DEGRADE_END"]
    steps = [{"atSeconds": i, "vehicleId": "vehicle-002", "action": a} for i, a in enumerate(actions)]
    assert [s.action for s in load_timeline(write(tmp_path, steps))] == actions


def test_due_returns_each_step_exactly_once():
    steps = [Step(1.0, "vehicle-001", "DROPOUT_START"), Step(2.0, "vehicle-001", "DROPOUT_END")]
    assert due(steps, 0.5) == []
    assert due(steps, 1.0) == [Step(1.0, "vehicle-001", "DROPOUT_START")]
    assert due(steps, 5.0) == [Step(2.0, "vehicle-001", "DROPOUT_END")]
    assert due(steps, 9.0) == []


from scenario_timeline import one_per_vehicle  # noqa: E402


@pytest.mark.parametrize("raw", [
    '[{"atSeconds": NaN, "vehicleId": "vehicle-001", "action": "DROPOUT_START"}]',
    '[{"atSeconds": Infinity, "vehicleId": "vehicle-001", "action": "DROPOUT_START"}]',
    '[{"atSeconds": -Infinity, "vehicleId": "vehicle-001", "action": "DROPOUT_START"}]',
    '[{"atSeconds": 1e400, "vehicleId": "vehicle-001", "action": "DROPOUT_START"}]',
    '[{"atSeconds": 1, "atSeconds": 2, "vehicleId": "vehicle-001", "action": "DROPOUT_START"}]',
])
def test_nonfinite_times_and_duplicate_keys_are_rejected_on_load(tmp_path, raw):
    path = tmp_path / "t.json"
    path.write_text(raw)
    with pytest.raises(ValueError):
        load_timeline(path)


def test_one_change_per_vehicle_per_tick_defers_the_rest_in_order():
    steps = [Step(5.0, "vehicle-002", "INJECT_OBSTRUCTION"), Step(5.0, "vehicle-001", "DROPOUT_START"),
             Step(5.05, "vehicle-002", "CLEAR_OBSTRUCTION")]
    now, later = one_per_vehicle(steps)
    assert now == steps[:2] and later == [steps[2]]


def test_dashboard_steps_queue_after_steps_that_are_already_due():
    from scenario_timeline import queue_due

    held = Step(0.0, "vehicle-003", "DROPOUT_END", "DASHBOARD")      # deferred last tick
    future = Step(20.0, "vehicle-001", "DEGRADE_START")
    timeline = [held, future]
    queue_due(timeline, [Step(0.0, "vehicle-003", "DROPOUT_START", "DASHBOARD")], 10.0)
    assert [(s.action, s.at_seconds) for s in timeline] == [
        ("DROPOUT_END", 0.0), ("DROPOUT_START", 0.0), ("DEGRADE_START", 20.0)]
    now, later = one_per_vehicle(due(timeline, 10.0))
    assert [s.action for s in now] == ["DROPOUT_END"] and [s.action for s in later] == ["DROPOUT_START"]
