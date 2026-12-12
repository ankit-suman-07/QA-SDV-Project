"""Recompute the speed figures of the 2026-12-02 parity run from the committed
observations: mean speed (m/s, from velocityMetersPerSecond x/y) over fixed frame
windows, and the first frame at or below 0.1 m/s after each stop command.

    python phase_speeds.py   (run in this directory)
"""

import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
WINDOWS = {  # (first frame, end frame exclusive, label)
    "vehicle-001": [(1100, 1157, "before sensor fault"), (1157, 1277, "whole sensor fault"),
                    (1170, 1277, "sensor fault after the stop"), (1300, 1400, "after recovery")],
    "vehicle-002": [(1150, 1196, "before inject"), (1240, 1497, "stopped at the sign"),
                    (1520, 1600, "after clear")],
    "vehicle-003": [(1300, 1407, "before source pause"), (1467, 1600, "after source pause")],
}
STOP_COMMANDS = {"vehicle-001": 1157, "vehicle-002": 1205}  # DEGRADE_STARTED; TAKEOVER


def speed(observation):
    v = observation.get("velocityMetersPerSecond")
    return math.hypot(v["x"], v["y"]) if v else None


def main():
    result = {}
    for vid, windows in WINDOWS.items():
        rows = [json.loads(line) for line in (HERE / f"{vid}.jsonl").read_text().splitlines()]
        out = []
        for first, end, label in windows:
            speeds = [s for o in rows if first <= o["frame"] < end and (s := speed(o)) is not None]
            out.append({"frames": [first, end], "label": label, "samples": len(speeds),
                        "meanSpeed": round(sum(speeds) / len(speeds), 2) if speeds else None})
        if vid in STOP_COMMANDS:
            stopped = next((o["frame"] for o in rows if o["frame"] >= STOP_COMMANDS[vid]
                            and (s := speed(o)) is not None and s <= 0.1), None)
            out.append({"stopCommandFrame": STOP_COMMANDS[vid], "firstFrameAtOrBelow0.1": stopped})
        result[vid] = out
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
