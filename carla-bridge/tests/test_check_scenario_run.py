"""The scenario replay checker gives the consumer the original manifest."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "check_scenario_run", ROOT / "evidence/v2/emmanuel/carla-scenarios/check_scenario_run.py")
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


def test_replay_passes_the_original_per_vehicle_manifest():
    manifest = {"vehicles": [{"vehicleId": v, "sessionId": f"s-{v}", "sessionGeneration": 1}
                             for v in ("vehicle-001", "vehicle-002")]}
    seen = []

    class Recorder:
        def __init__(self, db, vid, m, *args, **kwargs):
            seen.append((vid, m))

        def accept(self, line):
            return "published"

    checker.replay(manifest, {"vehicle-001": [], "vehicle-002": []}, publisher=Recorder)
    assert [m is manifest for _, m in seen] == [True, True]
    assert all("sessionId" not in m for _, m in seen)  # no shared session injected


def test_a_change_recorded_again_after_an_unverified_tick_is_one_window():
    truth = [{"vehicleId": "vehicle-002", "event": "INJECTED", "frame": 10},
             {"vehicleId": "vehicle-002", "event": "INJECTED", "frame": 12},   # retry, re-recorded
             {"vehicleId": "vehicle-001", "event": "INJECTED", "frame": 13},
             {"vehicleId": "vehicle-002", "event": "CLEARED", "frame": 20}]
    windows = checker.windows_of(truth)
    assert [(w["vehicleId"], w["frame"], end) for w, end in windows] == [
        ("vehicle-002", 10, 20), ("vehicle-001", 13, 10**12)]
