"""SPECTATOR: the runner's own client moves CARLA's window camera to follow a vehicle."""

import math
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.modules.setdefault("carla", types.ModuleType("carla"))

from spectator import chase_pose, parse_spectator  # noqa: E402


def test_chase_pose_sits_behind_and_above_facing_the_same_way():
    x, y, z, pitch, yaw = chase_pose(100.0, 50.0, 0.5, 90.0)  # car facing +y
    assert math.isclose(x, 100.0, abs_tol=1e-9) and math.isclose(y, 42.0)
    assert math.isclose(z, 4.5) and pitch == -20.0 and yaw == 90.0


def test_chase_pose_follows_heading():
    x, y, _, _, yaw = chase_pose(0.0, 0.0, 0.0, 0.0)  # facing +x
    assert (round(x, 6), round(y, 6), yaw) == (-8.0, 0.0, 0.0)


@pytest.mark.parametrize("value, expected", [("", None), ("vehicle-002", "vehicle-002")])
def test_parse_spectator_accepts_unset_or_a_fleet_vehicle(value, expected):
    assert parse_spectator(value) == expected


@pytest.mark.parametrize("value", ["vehicle-004", "VEHICLE-002", " vehicle-001"])
def test_parse_spectator_rejects_other_names(value):
    with pytest.raises(ValueError):
        parse_spectator(value)


def test_auto_follows_whichever_vehicle_was_last_targeted():
    from spectator import AUTO, camera_target
    assert parse_spectator("auto") == AUTO
    assert camera_target(AUTO, None) == "vehicle-001"           # before any action
    assert camera_target(AUTO, "vehicle-003") == "vehicle-003"
    assert camera_target("vehicle-002", "vehicle-003") == "vehicle-002"  # fixed stays fixed
    assert camera_target(None, "vehicle-003") is None            # no spectator requested
