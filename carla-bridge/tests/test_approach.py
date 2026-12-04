"""Road obstruction: the targeted car approaches a fixed obstacle, slows and stops.

speed_command turns the car's own measured LiDAR distance into a speed command
(V1's rule: braking at 5 m or less; here the car also slows as it closes in so it
stops before the obstacle). gap_to_face is the geometric ground truth.
"""

import math
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from approach import (APPROACH_METERS, CRUISE_KMH, SLOW_FROM_METERS, STOP_AT_METERS,  # noqa: E402
                      MIN_APPROACH_METERS, allowed_speed, gap_to_face, speed_command,
                      straight_ahead)


def test_constants_follow_v1_and_the_scenario_requirement():
    assert APPROACH_METERS == 30.0 and CRUISE_KMH == 30.0
    assert STOP_AT_METERS <= 5.0 < SLOW_FROM_METERS  # stops in V1's braking band


def test_far_away_the_autopilot_keeps_cruising():
    assert speed_command(SLOW_FROM_METERS + 0.1, 8.0) == ("cruise", None, None)


def test_too_fast_for_the_remaining_distance_brakes():
    kind, throttle, brake = speed_command(10.0, 8.0)  # allowed ~4.2 m/s at 6 m to go
    assert kind == "drive" and throttle == 0.0 and brake > 0


def test_slow_enough_creeps_forward():
    kind, throttle, brake = speed_command(12.0, 1.0)
    assert kind == "drive" and throttle > 0 and brake == 0.0


@pytest.mark.parametrize("distance", [STOP_AT_METERS, 3.0, 0.5])
def test_full_brake_at_the_stop_distance(distance):
    assert speed_command(distance, 2.0) == ("drive", 0.0, 1.0)


def test_unknown_distance_keeps_the_previous_command():
    assert speed_command(None, 5.0) is None


def test_allowed_speed_shrinks_to_zero_at_the_stop_point():
    speeds = [allowed_speed(d) for d in (20.0, 12.0, 8.0, 5.0, STOP_AT_METERS)]
    assert speeds == sorted(speeds, reverse=True) and speeds[-1] == 0.0


def test_gap_is_measured_along_the_heading_to_the_near_face():
    # sensor at origin facing +x (yaw 0); obstacle centre 30 m ahead, half-depth 1.19 m
    assert gap_to_face((0.0, 0.0), 0.0, (30.0, 0.5), 1.19) == pytest.approx(28.81)
    # facing +y (yaw 90): same geometry rotated
    assert gap_to_face((10.0, 10.0), 90.0, (10.4, 40.0), 1.19) == pytest.approx(28.81)
    assert math.isclose(gap_to_face((0, 0), 180.0, (-20.0, 0.0), 1.0), 19.0)


def test_straight_run_stops_where_the_lane_bends():
    headings = [0.0] * 18 + [20.0] * 20          # bends after 17 m
    assert straight_ahead(headings) == 17.0


def test_straight_run_is_capped_at_the_approach_distance():
    assert straight_ahead([90.0] * 60) == APPROACH_METERS


def test_heading_wraparound_counts_as_straight():
    assert straight_ahead([179.0] + [-179.0] * 40) == APPROACH_METERS
    assert MIN_APPROACH_METERS > 10.0                 # still crosses the WARNING band
