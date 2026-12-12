"""Collecting each vehicle's LiDAR scan for one tick (Ankit's review of #91).

1. A scan from a later frame is not this tick's reading: only the exact frame counts,
   and the later scan is kept for its own tick.
2. One missing scan must not delay the other vehicles: all vehicles share one
   collection deadline per tick.
"""

import os
import queue
import sys
import time
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.modules.setdefault("carla", types.ModuleType("carla"))

import fleet_runner  # noqa: E402


class Scan:
    def __init__(self, frame):
        self.frame = frame


def queued(*frames):
    q = queue.Queue()
    for frame in frames:
        q.put(Scan(frame))
    return q


def test_a_later_frame_is_not_accepted_for_the_current_tick():
    q = queued(11)
    got = fleet_runner.collect_frames({"vehicle-001": [q]}, wanted=10, timeout=0.05)
    assert got["vehicle-001"] is None


def test_a_later_frame_is_kept_for_its_own_tick():
    q = queued(11)
    fleet_runner.collect_frames({"vehicle-001": [q]}, wanted=10, timeout=0.05)
    got = fleet_runner.collect_frames({"vehicle-001": [q]}, wanted=11, timeout=0.05)
    assert got["vehicle-001"].frame == 11


def test_older_frames_are_discarded_and_the_exact_frame_is_returned():
    q = queued(8, 9, 10, 11)
    got = fleet_runner.collect_frames({"vehicle-001": [q]}, wanted=10, timeout=0.05)
    assert got["vehicle-001"].frame == 10
    assert q.get_nowait().frame == 11  # the next tick's scan is still queued


def test_one_missing_scan_does_not_delay_the_other_vehicles():
    sources = {"vehicle-001": [queue.Queue()],     # its scan never arrives
               "vehicle-002": [queued(10)],
               "vehicle-003": [queued(10)]}
    start = time.monotonic()
    got = fleet_runner.collect_frames(sources, wanted=10, timeout=0.3)
    elapsed = time.monotonic() - start
    assert got["vehicle-001"] is None
    assert got["vehicle-002"].frame == 10 and got["vehicle-003"].frame == 10
    assert elapsed < 2 * 0.3  # one shared deadline, not one per vehicle (old: 2 s each)


def test_two_missing_scans_still_cost_one_deadline():
    sources = {"vehicle-001": [queue.Queue()], "vehicle-002": [queue.Queue()],
               "vehicle-003": [queued(10)]}
    start = time.monotonic()
    got = fleet_runner.collect_frames(sources, wanted=10, timeout=0.2)
    assert time.monotonic() - start < 2 * 0.2
    assert got["vehicle-003"].frame == 10


def test_a_degraded_vehicle_reads_its_last_source():
    """A degraded vehicle drains its original sensor and reads the replacement."""
    original, replacement = queued(10), queue.Queue()
    degraded_scan = Scan(10)
    replacement.put(degraded_scan)
    got = fleet_runner.collect_frames({"vehicle-002": [original, replacement]},
                                      wanted=10, timeout=0.05)
    assert got["vehicle-002"] is degraded_scan
    assert original.empty()
