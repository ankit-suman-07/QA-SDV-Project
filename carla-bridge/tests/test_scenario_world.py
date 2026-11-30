"""ScenarioWorld's apply logic against a fake CARLA world (no simulator)."""

import json
import os
import sys
import types
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

# Another test module may already have installed a bare carla stub; add what this
# module needs to whichever stub is there.
fake_carla = sys.modules.setdefault("carla", types.ModuleType("carla"))
if not hasattr(fake_carla, "Transform"):
    fake_carla.Transform = lambda location, rotation=None: ("T", location)
    fake_carla.Location = lambda x=0.0, y=0.0, z=0.0: (x, y, z)

from fleet_runner import ScenarioWorld  # noqa: E402
from run_manifest import build_manifest  # noqa: E402

MANIFEST = build_manifest(
    session_id="carla-test", generation=1,
    utc_origin=datetime(2026, 11, 27, 12, 0, 0, tzinfo=timezone.utc), simulation_origin=10.0,
    actors=[("vehicle-001", 1, 4), ("vehicle-002", 2, 5), ("vehicle-003", 3, 6)],
    run={"map": "test"}, clock_uncertainty_seconds=0.001)


class Box:
    def __init__(self, x, extent):
        self.location = types.SimpleNamespace(x=x)
        self.extent = types.SimpleNamespace(x=extent)


class Actor:
    def __init__(self, actor_id, box=None, type_id="vehicle"):
        self.id, self.bounding_box, self.type_id = actor_id, box, type_id
        self.destroyed = False

    def destroy(self):
        self.destroyed = True
        return True

    def listen(self, callback):
        pass

    def stop(self):
        pass


class World:
    def __init__(self):
        self.spawned = []

    def spawn_actor(self, blueprint, transform, attach_to=None):
        actor = Actor(100 + len(self.spawned), Box(0.0, 0.61), blueprint.name)
        self.spawned.append((actor, attach_to))
        return actor


class Blueprints:
    def find(self, name):
        return types.SimpleNamespace(name=name, set_attribute=lambda k, v: None)


def scenario_world():
    vehicles = [(f"vehicle-00{n}", Actor(n), Actor(n + 3, type_id="sensor"), None) for n in (1, 2, 3)]
    mounts = {vid: {"x": 2.4} for vid, *_ in vehicles}
    return ScenarioWorld(World(), Blueprints(), MANIFEST, vehicles, mounts)


def test_inject_spawns_prop_on_target_and_records_expected_distance():
    sw = scenario_world()
    ok, raw = sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a-1", "t-1"), 501, 15.0)
    truth = json.loads(raw)
    assert ok and sw.world.spawned[0][1].id == 2
    assert (truth["event"], truth["vehicleId"], truth["propActorId"], truth["actionId"],
            truth["frame"], truth["expected"]) == (
        "INJECTED", "vehicle-002", 101, "a-1", 501,
        {"distanceMeters": 30.0, "sensorAvailable": True, "rung": 0})  # first ladder rung


def test_clear_destroys_only_that_prop_and_second_clear_is_noop():
    sw = scenario_world()
    sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.1)
    sw.apply("vehicle-003", "INJECT_OBSTRUCTION", "TIMELINE", (None, None), 1, 10.1)
    ok, raw = sw.apply("vehicle-002", "CLEAR_SCENARIO", "ACTION", ("b", "t"), 2, 10.2)
    assert ok and json.loads(raw)["event"] == "CLEAR_REQUESTED"
    assert [json.loads(l)["event"] for _, l in sw.advance(3, 15.2)] == ["CLEARED", "RUNG"]
    live = [(a.id, parent.id) for a, parent in sw.world.spawned if not a.destroyed]
    assert len(live) == 1 and live[0][1] == 3 and sw.active("vehicle-003")  # only 003's prop left
    assert json.loads(sw.apply("vehicle-002", "CLEAR_SCENARIO", "ACTION", ("c", "t"), 3, 10.3)[1])["event"] == "NOOP"


def test_clear_obstruction_leaves_dropout_and_degradation_alone():
    sw = scenario_world()
    sw.apply("vehicle-001", "DROPOUT_START", "TIMELINE", (None, None), 1, 10.1)
    sw.apply("vehicle-001", "DEGRADE_START", "TIMELINE", (None, None), 1, 10.1)
    sw.apply("vehicle-001", "CLEAR_SCENARIO", "ACTION", ("a", "t"), 2, 10.2)
    assert "vehicle-001" in sw.dropout and "vehicle-001" in sw.degraded


def test_degrade_records_temporary_sensor_and_end_removes_it():
    sw = scenario_world()
    truth = json.loads(sw.apply("vehicle-001", "DEGRADE_START", "TIMELINE", (None, None), 1, 10.1)[1])
    temporary = sw.world.spawned[0][0]
    assert (truth["sensorId"], truth["expected"]["sensorAvailable"]) == (temporary.id, False)
    sw.apply("vehicle-001", "DEGRADE_END", "TIMELINE", (None, None), 2, 10.2)
    assert temporary.destroyed and "vehicle-001" not in sw.degraded
