"""Fleet runner refuses a CARLA world that another fleet is already using."""

import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.modules.setdefault("carla", types.ModuleType("carla"))

from fleet_runner import existing_fleet_actors  # noqa: E402


def actor(actor_id, type_id, role=None):
    return types.SimpleNamespace(id=actor_id, type_id=type_id,
                                 attributes={"role_name": role} if role else {})


def test_finds_vehicles_with_our_role_names():
    actors = [actor(1, "vehicle.tesla.model3", "vehicle-002"), actor(2, "vehicle.audi.tt", "hero"),
              actor(3, "sensor.lidar.ray_cast"), actor(4, "vehicle.tesla.model3")]
    assert existing_fleet_actors(actors) == [(1, "vehicle-002")]


def test_empty_world_has_none():
    assert existing_fleet_actors([]) == []
