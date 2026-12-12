"""Warm-up before the UTC anchor (live finding, 2026-12-01): autopilot and Traffic
Manager start-up is slow, and scans queued during warm-up must not be read as live
frames after the anchor."""

import os
import queue
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.modules.setdefault("carla", types.ModuleType("carla"))

import fleet_runner  # noqa: E402


class TickingWorld:
    def __init__(self, queues):
        self.ticks, self.queues = 0, queues

    def tick(self):
        self.ticks += 1
        for q in self.queues:
            q.put(("scan", self.ticks))  # every sensor delivers one scan per tick
        return self.ticks


def test_warm_up_ticks_five_seconds_and_drops_the_queued_scans():
    queues = [queue.Queue() for _ in range(3)]
    world = TickingWorld(queues)
    fleet_runner.warm_up(world, queues)
    assert world.ticks == fleet_runner.WARMUP_TICKS == 50     # 5 s at 0.1 s per tick
    assert all(q.empty() for q in queues)                     # no warm-up scan survives
