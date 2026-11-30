"""CARLA obstruction follows V1's distance ladder (30 -> 20 -> 8 -> 3 m, 5 s per rung; V1 starts at 35).

Inject places the barrier at the first rung and each advance moves it one rung
closer until it holds at 3 m; clear steps it back out and removes it. Fake world.
"""

import json

import pytest

from test_scenario_world import scenario_world  # noqa: F401  (also installs the carla stub)
from fleet_runner import LADDER_METERS, RUNG_SECONDS


def rungs(lines):
    return [(json.loads(l)["event"], round(json.loads(l)["expected"].get("distanceMeters", -1)))
            for _, l in lines]


def inject(sw, vid="vehicle-002", t=10.0):
    return sw.apply(vid, "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, t)


def test_ladder_matches_v1():
    assert LADDER_METERS == (30.0, 20.0, 8.0, 3.0)  # V1 is 35; 30 is the far rung CARLA detects and RUNG_SECONDS == 5.0


def test_inject_places_the_barrier_at_the_first_rung():
    sw = scenario_world()
    ok, raw = inject(sw)
    truth = json.loads(raw)
    assert ok and truth["event"] == "INJECTED"
    assert truth["expected"]["distanceMeters"] == pytest.approx(30.0, abs=0.01)
    assert sw.active("vehicle-002") and not sw.active("vehicle-001")


def test_barrier_steps_closer_every_rung_then_holds():
    sw = scenario_world()
    inject(sw, t=10.0)
    assert sw.advance(2, 14.9) == []                       # not yet 5 s
    assert rungs(sw.advance(3, 15.0)) == [("RUNG", 20)]
    assert rungs(sw.advance(4, 20.0)) == [("RUNG", 8)]
    assert rungs(sw.advance(5, 25.0)) == [("RUNG", 3)]
    assert sw.advance(6, 30.0) == [] and sw.advance(7, 60.0) == []   # holds at 3 m
    live = [a for a, _ in sw.world.spawned if not a.destroyed]
    assert len(live) == 1                                  # one barrier at a time


def test_clear_steps_back_out_then_removes_the_barrier():
    sw = scenario_world()
    inject(sw, t=10.0)
    for t in (15.0, 20.0, 25.0):
        sw.advance(0, t)                                   # now at 3 m
    ok, raw = sw.apply("vehicle-002", "CLEAR_SCENARIO", "ACTION", ("c", "t"), 9, 30.0)
    assert ok and json.loads(raw)["event"] == "CLEAR_REQUESTED"
    assert not sw.active("vehicle-002")
    out = [rungs(sw.advance(0, t)) for t in (35.0, 40.0, 45.0, 50.0)]
    assert out == [[("RUNG", 8)], [("RUNG", 20)], [("RUNG", 30)], [("CLEARED", -1)]]
    assert all(a.destroyed for a, _ in sw.world.spawned) and sw.owned() == []
    assert sw.advance(0, 99.0) == []


def test_inject_while_clearing_turns_back_without_a_new_barrier():
    sw = scenario_world()
    inject(sw, t=10.0)
    sw.advance(0, 15.0)                                    # 20 m
    sw.apply("vehicle-002", "CLEAR_SCENARIO", "ACTION", ("c", "t"), 0, 16.0)
    ok, raw = inject(sw, t=17.0)
    assert ok and json.loads(raw)["event"] == "INJECTED" and sw.active("vehicle-002")
    assert rungs(sw.advance(0, 22.0)) == [("RUNG", 8)]     # heading in again


def test_repeated_inject_and_clear_without_obstruction_are_noops():
    sw = scenario_world()
    inject(sw)
    assert json.loads(inject(sw)[1])["event"] == "NOOP"
    other = sw.apply("vehicle-001", "CLEAR_SCENARIO", "ACTION", ("x", "t"), 1, 10.0)
    assert json.loads(other[1])["event"] == "NOOP"


def test_ladders_are_independent_per_vehicle():
    sw = scenario_world()
    inject(sw, "vehicle-002", t=10.0)
    inject(sw, "vehicle-003", t=12.0)
    assert [json.loads(l)["vehicleId"] for _, l in sw.advance(0, 15.0)] == ["vehicle-002"]
    assert [json.loads(l)["vehicleId"] for _, l in sw.advance(0, 17.0)] == ["vehicle-003"]


def test_placement_uses_the_spawned_props_real_size():
    sw = scenario_world()                 # fake prop: near face 0.61 m from its origin
    inject(sw)
    sw.advance(0, 15.0)
    assert sw.near_face == pytest.approx(0.61)
    assert [round(json.loads(l)["expected"]["distanceMeters"], 3)
            for _, l in [inject(scenario_world())]] == [30.0]
    first, corrected = sw.world.spawned[0][0], sw.world.spawned[1][0]
    assert first.destroyed and corrected.destroyed  # first measured and replaced; then rung 2
