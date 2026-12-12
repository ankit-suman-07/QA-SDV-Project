"""Road obstruction: a fixed obstacle in the target car's lane, approached and stopped for.

The car's speed is driven by its own measured front-LiDAR distance, following V1's
vehicle-simulator rule (braking at 5 m or less), with a progressive slow-down before
that so the car stops short of the obstacle. Health is never decided here; Velocitas
classifies the published distance (C4).
"""

import math

APPROACH_METERS = 30.0   # obstacle placed this far ahead along the lane (within LiDAR range)
CRUISE_KMH = 30.0        # Town10 urban speed while far from the obstacle
SLOW_FROM_METERS = 20.0  # below this measured distance the runner drives the car itself
STOP_AT_METERS = 4.0     # target stop point (inside V1's <= 5 m braking band)
DECELERATION = 3.0       # m/s^2, comfortable braking used for the stopping curve
MIN_APPROACH_METERS = 12.0  # shortest usable straight run: still crosses WARNING (> 5, <= 10)
STRAIGHT_DEGREES = 5.0      # lane counts as straight while its heading stays this close


def straight_ahead(headings, step=1.0, limit=APPROACH_METERS):
    """Distance (m) the lane stays straight, from lane headings sampled every `step` metres.

    headings[0] is the heading at the car; returns min(limit, last straight sample)."""
    reach = 0.0
    for i, heading in enumerate(headings[1:], start=1):
        if abs((heading - headings[0] + 180.0) % 360.0 - 180.0) > STRAIGHT_DEGREES:
            break
        reach = i * step
        if reach >= limit:
            return limit
    return reach


def allowed_speed(distance):
    """Highest speed (m/s) from which the car can still stop at STOP_AT_METERS."""
    return round(max(0.0, 2 * DECELERATION * (distance - STOP_AT_METERS)) ** 0.5, 3)


def speed_command(distance, speed):
    """What to do for a measured distance (m) at the current speed (m/s).

    ("cruise", None, None): leave the autopilot driving; ("drive", throttle, brake):
    the runner controls the car; None: distance unknown, keep the previous command.
    """
    if distance is None:
        return None
    if distance > SLOW_FROM_METERS:
        return ("cruise", None, None)
    if distance <= STOP_AT_METERS:
        return ("drive", 0.0, 1.0)
    target = allowed_speed(distance)
    if speed > target:
        return ("drive", 0.0, round(min(1.0, 0.3 + (speed - target) / 3.0), 2))
    return ("drive", round(min(0.4, 0.15 + (target - speed) / 10.0), 2), 0.0)


def gap_to_face(sensor_xy, yaw_degrees, obstacle_xy, half_depth):
    """Distance along the heading from the sensor to the obstacle's near face (metres)."""
    heading = math.radians(yaw_degrees)
    dx, dy = obstacle_xy[0] - sensor_xy[0], obstacle_xy[1] - sensor_xy[1]
    return round(dx * math.cos(heading) + dy * math.sin(heading) - half_depth, 3)
