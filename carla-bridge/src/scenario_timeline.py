"""Scripted scenario timelines for dropout, degradation and recorded obstruction runs.

A timeline is a JSON list of {"atSeconds", "vehicleId", "action"}, where
atSeconds is simulation seconds since the run's origin. It is validated fully
when loaded, before CARLA is touched.
"""

import json
import math
from dataclasses import dataclass

from run_manifest import VEHICLE_IDS

ACTIONS = ("INJECT_OBSTRUCTION", "CLEAR_OBSTRUCTION", "DROPOUT_START", "DROPOUT_END",
           "DEGRADE_START", "DEGRADE_END")


def _no_duplicates(pairs):
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ValueError(f"duplicate key in timeline step: {keys}")
    return dict(pairs)


@dataclass
class Step:
    at_seconds: float
    vehicle_id: str
    action: str
    trigger: str = "TIMELINE"  # "DASHBOARD" for demo faults requested over HTTP


def load_timeline(path):
    with open(path) as handle:
        raw = json.load(handle, object_pairs_hook=_no_duplicates)
    if not isinstance(raw, list):
        raise ValueError("timeline must be a JSON list")
    steps = []
    for item in raw:
        if not isinstance(item, dict) or set(item) != {"atSeconds", "vehicleId", "action"}:
            raise ValueError(f"invalid timeline step {item!r}")
        at = item["atSeconds"]
        if type(at) not in (int, float) or not math.isfinite(at) or at < 0:
            raise ValueError(f"invalid atSeconds {at!r}")
        if item["vehicleId"] not in VEHICLE_IDS or item["action"] not in ACTIONS:
            raise ValueError(f"unknown vehicle or action in {item!r}")
        steps.append(Step(float(at), item["vehicleId"], item["action"]))
    return sorted(steps, key=lambda step: step.at_seconds)


def due(steps, elapsed_seconds):
    """Remove and return the steps whose time has come."""
    ready = [step for step in steps if step.at_seconds <= elapsed_seconds]
    del steps[:len(ready)]
    return ready


def queue_due(steps, new, elapsed_seconds):
    """Queue `new` (already due) after every step that is due by now, oldest first.

    Keeps the timeline sorted and keeps a step deferred last tick ahead of a newer
    request for the same vehicle (first in, first out).
    """
    index = sum(1 for step in steps if step.at_seconds <= elapsed_seconds)
    steps[index:index] = new


def one_per_vehicle(steps):
    """Split due steps into (apply now, defer): at most one change per vehicle per tick.

    A reversal (inject then clear) for the same vehicle therefore lands on a later
    frame instead of both claiming the same frame with no visible effect.
    """
    now, later, seen = [], [], set()
    for step in steps:
        (later if step.vehicle_id in seen else now).append(step)
        seen.add(step.vehicle_id)
    return now, later
