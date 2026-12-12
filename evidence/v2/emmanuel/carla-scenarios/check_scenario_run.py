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



class Stub:
    def write(self, values, source): pass
    def publish(self, topic, wire): pass


def replay(manifest, obs, publisher=Publisher):
    """Publisher replay per vehicle with the original manifest, unmodified, so each
    vehicle's own session identity is what the consumer checks."""
    counts = {}
    for vid, rows in obs.items():
        now = [None]
        p = publisher(sqlite3.connect(":memory:"), vid, manifest, Stub(), Stub(),
                      clock=lambda: now[0], pause=lambda _: None)
        outcomes = []
        for o in rows:
            now[0] = parse_timestamp(o["processingTimestamp"])
            outcomes.append(p.accept(json.dumps(o, separators=(",", ":")) + "\n"))
        counts[vid] = f"{outcomes.count('published')}/{len(rows)}"
    return counts


START = {"INJECTED": "CLEARED", "DROPOUT_STARTED": "DROPOUT_ENDED", "DEGRADE_STARTED": "DEGRADE_ENDED"}


def windows_of(truth):
    """(start line, end frame) per scenario change. A start recorded again inside its
    own open window (a retry after an unverified tick) is the same change."""
    windows = []
    for i, t in enumerate(truth):
        if t["event"] not in START:
            continue
        if any(w["vehicleId"] == t["vehicleId"] and w["event"] == t["event"]
               and w["frame"] <= t["frame"] < end for w, end in windows):
            continue
        end = next((u for u in truth[i + 1:] if u["vehicleId"] == t["vehicleId"]
                    and u["event"] == START[t["event"]]), None)
        windows.append((t, end["frame"] if end else 10**12))
    return windows


def main():
    run = Path(sys.argv[1])
    manifest = json.loads((run / "manifest.json").read_text())
    truth = [json.loads(l) for l in (run / "ground-truth.jsonl").read_text().splitlines()]
    obs = {v["vehicleId"]: [json.loads(l) for l in (run / f"{v['vehicleId']}.jsonl").read_text().splitlines()]
           for v in manifest["vehicles"]}

    windows = windows_of(truth)

    result = {"windows": [], "unaffected": {}, "publisher": {}}
    for t, end in windows:
        rows = [o for o in obs[t["vehicleId"]] if t["frame"] <= o["frame"] < end]
        entry = {"vehicle": t["vehicleId"], "event": t["event"], "frames": [t["frame"], end],
                 "observations": len(rows), "expected": t["expected"]}
        if t["event"] == "INJECTED":
            # Road obstruction: the car approaches a fixed obstacle, slows and stops.
            d = [o["lidar"]["distanceMeters"] for o in rows if o["lidar"]["sensorAvailable"]]
            stop = next((u for u in truth if u["vehicleId"] == t["vehicleId"]
                         and u["event"] == "STOPPED" and t["frame"] <= u["frame"] < end), None)
            entry.update(min=min(d) if d else None, max=max(d) if d else None,
                         warningBand=sum(5 < x <= 10 for x in d),
                         criticalBand=sum(x <= 5 for x in d),
                         stoppedAt=stop and {"frame": stop["frame"],
                                             "geometricMeters": stop["expected"]["distanceMeters"],
                                             "measuredMeters": stop["expected"]["measuredMeters"]})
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


    result["publisher"] = replay(manifest, obs)
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
