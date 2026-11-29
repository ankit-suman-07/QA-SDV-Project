"""Scripted scenario timelines for dropout, degradation and recorded obstruction runs.

A timeline is a JSON list of {"atSeconds", "vehicleId", "action"}, where
atSeconds is simulation seconds since the run's origin. It is validated fully
when loaded, before CARLA is touched.
"""

import json
from dataclasses import dataclass

from run_manifest import VEHICLE_IDS

ACTIONS = ("INJECT_OBSTRUCTION", "CLEAR_OBSTRUCTION", "DROPOUT_START", "DROPOUT_END",
           "DEGRADE_START", "DEGRADE_END")


@dataclass
class Step:
    at_seconds: float
    vehicle_id: str
    action: str


def load_timeline(path):
    with open(path) as handle:
        raw = json.load(handle)
    if not isinstance(raw, list):
        raise ValueError("timeline must be a JSON list")
    steps = []
    for item in raw:
        if not isinstance(item, dict) or set(item) != {"atSeconds", "vehicleId", "action"}:
            raise ValueError(f"invalid timeline step {item!r}")
        at = item["atSeconds"]
        if type(at) not in (int, float) or at < 0:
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


def one_per_vehicle(steps):
    raise NotImplementedError
