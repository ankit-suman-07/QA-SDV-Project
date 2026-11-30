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


def main():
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
            # Ladder: each reading is compared with the rung in place at its frame.
            placed = [(u["frame"], u["expected"]["distanceMeters"]) for u in truth
                      if u["vehicleId"] == t["vehicleId"] and u["event"] in ("INJECTED", "RUNG")
                      and "distanceMeters" in u["expected"]]
            per_rung = {}
            for o in rows:
                exp = max((p for p in placed if p[0] <= o["frame"]), default=(0, None))[1]
                if exp is None:
                    continue
                hit = abs(o["lidar"]["distanceMeters"] - exp) <= TOLERANCE
                stats = per_rung.setdefault(round(exp, 3), [0, 0])
                stats[0] += 1
                stats[1] += hit
            d = [o["lidar"]["distanceMeters"] for o in rows]
            entry.update(min=min(d), max=max(d),
                         withinTolerance=sum(v[1] for v in per_rung.values()),
                         rungs={str(k): {"observations": v[0], "withinTolerance": v[1]}
                                for k, v in per_rung.items()})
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
