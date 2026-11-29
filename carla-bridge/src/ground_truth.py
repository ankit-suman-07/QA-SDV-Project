"""Independent ground truth for scenario changes.

Written by the fleet runner's main loop for every applied change, never derived
from observations. Expected values come from geometry or the change itself,
not from the LiDAR. sourceTimestamp uses the observations' clock mapping so the
two line up; wallTimestamp is the host clock when the change was applied.
"""

import json
from datetime import timezone

from carla_observation import map_source_utc
from run_manifest import session_of


def expected_distance(sensor_x, prop_x, prop_extent_x):
    """Longitudinal distance from the sensor to the prop's near face, vehicle coordinates."""
    return round(prop_x - prop_extent_x - sensor_x, 3)


def ground_truth_line(*, manifest, vehicle_id, actor_id, sensor_id, prop_actor_id, scenario,
                      event, trigger, action_id, trace_id, frame, simulation_seconds, wall_utc,
                      expected):
    record = {
        "vehicleId": vehicle_id, "actorId": actor_id, "sensorId": sensor_id,
        "propActorId": prop_actor_id, "scenario": scenario, "event": event, "trigger": trigger,
        "actionId": action_id, "traceId": trace_id,
        **dict(zip(("sessionId", "sessionGeneration"), session_of(manifest, vehicle_id))),
        "frame": frame, "simulationSeconds": round(simulation_seconds, 3),
        "sourceTimestamp": map_source_utc(manifest, simulation_seconds),
        "wallTimestamp": wall_utc.astimezone(timezone.utc).isoformat(timespec="microseconds")
        .replace("+00:00", "Z"),
        "expected": expected,
    }
    return json.dumps(record, allow_nan=False, separators=(",", ":")) + "\n"
