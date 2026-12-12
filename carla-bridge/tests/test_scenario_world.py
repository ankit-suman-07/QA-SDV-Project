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
if not hasattr(fake_carla, "VehicleControl"):
    fake_carla.VehicleControl = lambda throttle=0.0, brake=0.0, steer=0.0: types.SimpleNamespace(
        throttle=throttle, brake=brake, steer=steer)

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

    def set_autopilot(self, on, port=None):
        self.autopilot = on

    def apply_control(self, control):
        self.control = control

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
    return ScenarioWorld(World(), Blueprints(), MANIFEST, vehicles, mounts, driving=False)


# Obstruction inject/clear: see test_obstruction_road.py.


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


def test_a_degrade_that_fails_after_spawning_removes_its_sensor():
    sw = scenario_world()
    real_spawn = sw.world.spawn_actor

    def spawn_then_listen_fails(*args, **kwargs):
        actor = real_spawn(*args, **kwargs)
        def listen(callback):
            raise RuntimeError("listen failed")
        actor.listen = listen
        return actor
    sw.world.spawn_actor = spawn_then_listen_fails
    ok, raw = sw.apply("vehicle-001", "DEGRADE_START", "TIMELINE", (None, None), 1, 10.1)
    assert not ok and json.loads(raw)["event"] == "FAILED"
    assert "vehicle-001" not in sw.degraded and sw.world.spawned[0][0].destroyed


def test_a_degrade_end_that_fails_keeps_the_sensor_for_a_retry():
    sw = scenario_world()
    sw.apply("vehicle-001", "DEGRADE_START", "TIMELINE", (None, None), 1, 10.1)
    temporary = sw.world.spawned[0][0]
    real_destroy = temporary.destroy

    def fail():
        raise RuntimeError("destroy failed")
    temporary.destroy = fail
    ok, raw = sw.apply("vehicle-001", "DEGRADE_END", "TIMELINE", (None, None), 2, 10.2)
    assert not ok and "vehicle-001" in sw.degraded            # kept, so a retry can finish
    temporary.destroy = real_destroy
    ok, raw = sw.apply("vehicle-001", "DEGRADE_END", "TIMELINE", (None, None), 3, 10.3)
    assert ok and json.loads(raw)["event"] == "DEGRADE_ENDED" and "vehicle-001" not in sw.degraded
    assert temporary.destroyed



def test_a_degrade_end_whose_destroy_returns_false_keeps_the_sensor():
    sw = scenario_world()
    sw.apply("vehicle-001", "DEGRADE_START", "TIMELINE", (None, None), 1, 10.1)
    sw.world.spawned[0][0].destroy = lambda: False
    ok, _ = sw.apply("vehicle-001", "DEGRADE_END", "TIMELINE", (None, None), 2, 10.2)
    assert not ok and "vehicle-001" in sw.degraded


def _event(result):
    return json.loads(result[1])["event"]


def test_an_unconfirmed_degrade_or_dropout_is_recorded_again_instead_of_a_noop():
    sw = scenario_world()
    for start, end, started, ended in (("DEGRADE_START", "DEGRADE_END", "DEGRADE_STARTED", "DEGRADE_ENDED"),
                                       ("DROPOUT_START", "DROPOUT_END", "DROPOUT_STARTED", "DROPOUT_ENDED")):
        sw.apply("vehicle-002", start, "DASHBOARD", (None, None), 1, 10.1)        # tick not verified
        assert _event(sw.apply("vehicle-002", start, "DASHBOARD", (None, None), 2, 10.2)) == started
        sw.confirm("vehicle-002", started)
        assert _event(sw.apply("vehicle-002", start, "DASHBOARD", (None, None), 3, 10.3)) == "NOOP"
        sw.apply("vehicle-002", end, "DASHBOARD", (None, None), 4, 10.4)          # tick not verified
        assert _event(sw.apply("vehicle-002", end, "DASHBOARD", (None, None), 5, 10.5)) == ended
        sw.confirm("vehicle-002", ended)
        assert _event(sw.apply("vehicle-002", end, "DASHBOARD", (None, None), 6, 10.6)) == "NOOP"
