"""Scenario timeline (stub)."""
from dataclasses import dataclass


@dataclass
class Step:
    at_seconds: float
    vehicle_id: str
    action: str


def load_timeline(path):
    raise NotImplementedError


def due(steps, elapsed_seconds):
    raise NotImplementedError
