"""Check one scenario run's observations against its independent ground truth.

usage: python3 check_scenario_run.py <run-dir>
Prints per vehicle: frames inside each effect window, distance range, deviations
from expected, availability, gaps; and a publisher replay result.
"""
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from scripts.v1_dev.contract import parse_timestamp  # noqa: E402
from scripts.v2_dev.observation_publisher import Publisher  # noqa: E402

TOLERANCE = 0.5
run = Path(sys.argv[1])
manifest = json.loads((run / "manifest.json").read_text())
truth = [json.loads(l) for l in (run / "ground-truth.jsonl").read_text().splitlines()]
obs = {v["vehicleId"]: [json.loads(l) for l in (run / f"{v['vehicleId']}.jsonl").read_text().splitlines()]
       for v in manifest["vehicles"]}

START = {"INJECTED": "CLEARED", "DROPOUT_STARTED": "DROPOUT_ENDED", "DEGRADE_STARTED": "DEGRADE_ENDED"}
windows = []
for i, t in enumerate(truth):
    if t["event"] in START:
        end = next((u for u in truth[i + 1:] if u["vehicleId"] == t["vehicleId"]
                    and u["event"] == START[t["event"]]), None)
        windows.append((t, end["frame"] if end else 10**12))

result = {"windows": [], "unaffected": {}, "publisher": {}}
for t, end in windows:
    rows = [o for o in obs[t["vehicleId"]] if t["frame"] <= o["frame"] < end]
    entry = {"vehicle": t["vehicleId"], "event": t["event"], "frames": [t["frame"], end],
             "observations": len(rows), "expected": t["expected"]}
    if t["event"] == "INJECTED":
        d = [o["lidar"]["distanceMeters"] for o in rows]
        exp = t["expected"]["distanceMeters"]
        entry.update(min=min(d), max=max(d), withinTolerance=sum(abs(x - exp) <= TOLERANCE for x in d))
        after = [o["lidar"]["distanceMeters"] for o in obs[t["vehicleId"]] if end <= o["frame"] < end + 20]
        entry["first20AfterClear"] = [min(after), max(after)] if after else None
    elif t["event"] == "DEGRADE_STARTED":
        entry["unavailable"] = sum(not o["lidar"]["sensorAvailable"] for o in rows)
    elif t["event"] == "DROPOUT_STARTED":
        before = [o for o in obs[t["vehicleId"]] if o["frame"] < t["frame"]]
        afterr = [o for o in obs[t["vehicleId"]] if o["frame"] >= end]
        if before and afterr:
            entry["gapSeconds"] = round((parse_timestamp(afterr[0]["sourceTimestamp"])
                                         - parse_timestamp(before[-1]["sourceTimestamp"])).total_seconds(), 3)
    result["windows"].append(entry)

targets = {t["vehicleId"] for t in truth}
for vid, rows in obs.items():
    if vid in targets:
        continue
    d = [o["lidar"]["distanceMeters"] for o in rows if o["lidar"]["sensorAvailable"]]
    result["unaffected"][vid] = {"observations": len(rows), "unavailable": len(rows) - len(d),
                                 "readingsAtOrBelow5m": sum(x <= 5 for x in d), "minDistance": min(d)}


class Stub:
    def write(self, values, source): pass
    def publish(self, topic, wire): pass


def adapter_view(manifest, vid):
    """The manifest as one vehicle's adapter sees it. A per-vehicle-session manifest
    has no shared top-level session, and the current publisher reads the top level,
    so give it this vehicle's row session (what a per-vehicle adapter copy carries)."""
    row = next(r for r in manifest["vehicles"] if r["vehicleId"] == vid)
    if "sessionId" in manifest or "sessionId" not in row:
        return manifest
    return {**manifest, "sessionId": row["sessionId"], "sessionGeneration": row["sessionGeneration"]}


for vid, rows in obs.items():
    now = [None]
    p = Publisher(sqlite3.connect(":memory:"), vid, adapter_view(manifest, vid), Stub(), Stub(),
                  clock=lambda: now[0],
                  pause=lambda _: None)
    outcomes = []
    for o in rows:
        now[0] = parse_timestamp(o["processingTimestamp"])
        outcomes.append(p.accept(json.dumps(o, separators=(",", ":")) + "\n"))
    result["publisher"][vid] = f"{outcomes.count('published')}/{len(rows)}"
print(json.dumps(result, indent=1))
