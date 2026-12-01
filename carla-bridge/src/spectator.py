"""Chase camera for watching a run in CARLA's own window.

SPECTATOR=vehicle-00N makes the runner move CARLA's spectator (the window's
camera) behind and above that vehicle every tick. It uses the runner's own
client: a second client connecting to CARLA under Wine has hung the server.
"""

import math

from run_manifest import VEHICLE_IDS

BEHIND_METERS = 8.0
ABOVE_METERS = 4.0
PITCH_DEGREES = -20.0
AUTO = "auto"  # follow whichever vehicle last received an inject or clear


def parse_spectator(value):
    if not value:
        return None
    if value == AUTO:
        return AUTO
    if value not in VEHICLE_IDS:
        raise ValueError(f"SPECTATOR must be one of {', '.join(VEHICLE_IDS)}, not {value!r}")
    return value


def camera_target(spectator, last_target):
    """Vehicle the window camera should follow this tick (None: leave the camera)."""
    if spectator == AUTO:
        return last_target or VEHICLE_IDS[0]
    return spectator


def chase_pose(x, y, z, yaw):
    """(x, y, z, pitch, yaw) of a camera behind and above a vehicle at (x, y, z, yaw)."""
    heading = math.radians(yaw)
    return (x - BEHIND_METERS * math.cos(heading), y - BEHIND_METERS * math.sin(heading),
            z + ABOVE_METERS, PITCH_DEGREES, yaw)
