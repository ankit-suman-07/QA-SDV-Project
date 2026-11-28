"""Per-vehicle scenario control (stub)."""
from dataclasses import dataclass


@dataclass
class Change:
    vehicle_id: str
    action: str
    action_id: str
    trace_id: str
    noop: bool


class ScenarioControl:
    def __init__(self, vehicle_id, clock=None):
        self.vehicle_id = vehicle_id

    def handle_post(self, body, timeout=1.5):
        raise NotImplementedError

    def handle_result(self, action_id):
        raise NotImplementedError

    def drain(self):
        raise NotImplementedError

    def complete(self, change, ok, ground_truth):
        raise NotImplementedError

    def stop(self):
        raise NotImplementedError

    @property
    def active(self):
        raise NotImplementedError
