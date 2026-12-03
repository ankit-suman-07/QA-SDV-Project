"""Hidden behavioural checks for the V2-07 TDD benchmark (not shown to the agents).

They use only APIs present at the start commit 421606c (ScenarioWorld.apply and
apply_and_tick) and the road-obstruction test fixtures, so any reasonable fix of
Ankit's #81 findings can be checked without depending on new names.
Copy into carla-bridge/tests/test_hidden_checks.py of a finished run and run with
pytest. Named without the test_ prefix here so the repository suite does not collect it.
"""

import json
import types

import pytest

from test_obstruction_road import Traffic, event, sw  # noqa: F401  (fixture; sets sys.path)
import fleet_runner  # noqa: E402

FRAME = 500


class BrokenSpeed(Traffic):
    def set_desired_speed(self, actor, kmh):
        raise RuntimeError("traffic manager rejected the speed")


class FailingTick:
    def tick(self):
        raise RuntimeError("simulator time-out")


def _tick_failing(scenario_world, action):
    step = types.SimpleNamespace(vehicle_id="vehicle-002", action=action, at_seconds=0.0)
    truth = []
    with pytest.raises(RuntimeError):
        fleet_runner.apply_and_tick(FailingTick(), scenario_world, {}, [step],
                                    types.SimpleNamespace(write=truth.append), FRAME, 50.0)
    return truth


def test_h1_a_partial_inject_is_not_reported_as_a_later_no_op(sw):
    working = sw.traffic
    sw.traffic = lambda: BrokenSpeed()
    ok, _ = sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)
    assert not ok
    sw.traffic = working
    ok, raw = sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("b", "t"), 2, 10.1)
    assert ok and event(raw)["event"] == "INJECTED"          # really injected, not NOOP


def test_h2_an_inject_whose_tick_failed_is_not_a_later_no_op(sw):
    truth = _tick_failing(sw, "INJECT_SCENARIO")
    assert truth == []                                         # nothing recorded unverified
    ok, raw = sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("b", "t"), 2, 10.1)
    assert ok and event(raw)["event"] != "NOOP"


def test_h3_a_clear_whose_tick_failed_is_not_a_later_no_op(sw):
    sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)
    if hasattr(sw, "confirm"):                                 # implementations may confirm
        try:
            sw.confirm("vehicle-002", "INJECTED")
        except TypeError:
            sw.confirm("vehicle-002")
    truth = _tick_failing(sw, "CLEAR_SCENARIO")
    assert truth == []
    ok, raw = sw.apply("vehicle-002", "CLEAR_SCENARIO", "ACTION", ("c", "t"), 3, 10.2)
    assert ok and event(raw)["event"] != "NOOP"
