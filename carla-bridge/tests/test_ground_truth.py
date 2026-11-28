"""Independent ground-truth records for scenario changes."""

import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from carla_observation import build_observation  # noqa: E402
from front_lidar import FrontReading  # noqa: E402
from ground_truth import expected_distance, ground_truth_line  # noqa: E402
from run_manifest import build_manifest  # noqa: E402

MANIFEST = build_manifest(
    session_id="carla-test", generation=3,
    utc_origin=datetime(2026, 11, 27, 12, 0, 0, 123456, tzinfo=timezone.utc), simulation_origin=10.0,
    actors=[("vehicle-001", 1, 4), ("vehicle-002", 2, 5), ("vehicle-003", 3, 6)],
    run={"map": "test"}, clock_uncertainty_seconds=0.001)
WALL = datetime(2026, 11, 27, 12, 0, 5, 7, tzinfo=timezone.utc)


def line(**overrides):
    arguments = dict(manifest=MANIFEST, vehicle_id="vehicle-002", actor_id=2, sensor_id=5,
                     prop_actor_id=99, scenario="LIDAR_OBSTRUCTION", event="INJECTED",
                     trigger="ACTION", action_id="a-1", trace_id="t-1", frame=1234,
                     simulation_seconds=15.3, wall_utc=WALL,
                     expected={"distanceMeters": 2.39, "sensorAvailable": True})
    arguments.update(overrides)
    return json.loads(ground_truth_line(**arguments))


def test_expected_distance_is_prop_near_face_minus_sensor_x():
    assert expected_distance(2.4, 5.6, 0.2) == 3.0


def test_line_carries_identity_trigger_timing_and_expectation():
    assert line() == {
        "vehicleId": "vehicle-002", "actorId": 2, "sensorId": 5, "propActorId": 99,
        "scenario": "LIDAR_OBSTRUCTION", "event": "INJECTED", "trigger": "ACTION",
        "actionId": "a-1", "traceId": "t-1", "sessionId": "carla-test", "sessionGeneration": 3,
        "frame": 1234, "simulationSeconds": 15.3,
        "sourceTimestamp": "2026-11-27T12:00:05.423456Z",
        "wallTimestamp": "2026-11-27T12:00:05.000007Z",
        "expected": {"distanceMeters": 2.39, "sensorAvailable": True},
    }


def test_source_timestamp_matches_the_observation_mapping():
    observation = build_observation(manifest=MANIFEST, vehicle_id="vehicle-002", sequence=0, frame=1234,
                                    simulation_seconds=15.3, reading=FrontReading(2.39, True, None),
                                    processed_at=WALL)
    assert line()["sourceTimestamp"] == observation["sourceTimestamp"]


def test_timeline_trigger_has_no_action_ids():
    record = line(trigger="TIMELINE", action_id=None, trace_id=None, prop_actor_id=None,
                  event="DROPOUT_STARTED", scenario="DROPOUT", expected={"observations": "none"})
    assert (record["actionId"], record["traceId"], record["propActorId"]) == (None, None, None)


def test_line_is_one_compact_json_line():
    raw = ground_truth_line(manifest=MANIFEST, vehicle_id="vehicle-002", actor_id=2, sensor_id=5,
                            prop_actor_id=None, scenario="DROPOUT", event="DROPOUT_STARTED",
                            trigger="TIMELINE", action_id=None, trace_id=None, frame=1,
                            simulation_seconds=10.0, wall_utc=WALL, expected={})
    assert raw.endswith("\n") and raw.count("\n") == 1 and ": " not in raw
