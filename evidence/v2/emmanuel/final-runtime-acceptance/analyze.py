"""Derive metrics and report figures from the run-1 raw files (no Beam; see README).

Usage: analyze.py RUN_DIR FIGURE_DIR
Writes RUN_DIR/metrics.json and, in FIGURE_DIR, SVG and PNG figures. All latencies use
observer time on the same host; source-to-observer latency also uses the source
timestamp that the CARLA runner wrote on the same host clock.
"""
import json, re, statistics, sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

RUN, FIG = Path(sys.argv[1]), Path(sys.argv[2])
FIG.mkdir(parents=True, exist_ok=True)
P = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))
load = lambda n: [json.loads(l) for l in open(RUN / n)]
VEHICLES = ("vehicle-001", "vehicle-002", "vehicle-003")


def stats(values):
    v = sorted(x for x in values if x is not None)
    if not v:
        return {"n": 0}
    return {"n": len(v), "median": round(statistics.median(v), 3), "min": round(v[0], 3), "max": round(v[-1], 3),
            "p95": round(v[min(len(v) - 1, int(0.95 * len(v)))], 3)}


trials = json.load(open(RUN / "trials.json"))
capture = load("capture.jsonl")
health = [r for r in capture if r["boundary"] == "health"]
status = [r for r in capture if r["boundary"] == "status"]
m = {"baseline": trials["baseline"], "scenarios": {}}

for kind in ("SENSOR_FAILURE", "SOURCE_PAUSE", "LIDAR_OBSTRUCTION"):
    rows = [t for t in trials["trials"] if t["scenario"] == kind]
    passed = [t for t in rows if t["status"] == "PASSED"]
    s = {"trials": len(rows), "passed": len(passed), "failed": [
        {"trial": t["trial"], "injectHttp": (t.get("inject") or {}).get("http"),
         "clearHttp": (t.get("clear") or {}).get("http"), "reason": t.get("reason"),
         "injectToCriticalS": t.get("injectToCriticalS"), "clearToHealthyS": t.get("clearToHealthyS")}
        for t in rows if t["status"] != "PASSED"]}
    if kind == "SOURCE_PAUSE":
        silent = []
        for t in passed:
            a, b = P(t["inject"]["sentAt"]), P(t["clear"]["sentAt"])
            first = next((r for r in status if r["payload"].get("vehicleId") == t["vehicleId"]
                          and r["payload"].get("sourceSilent") and a <= P(r["observedAt"]) <= b), None)
            silent.append(first and (P(first["observedAt"]) - a).total_seconds())
            t["targetHealthDuringPause"] = t.get("healthMessagesDuringPause")
        s.update(pauseToStatusSourceSilentS=stats(silent), resumeToFreshHealthS=stats(t["resumeToFreshHealthS"] for t in passed),
                 healthMessagesDuringPause=[t["healthMessagesDuringPause"] for t in passed])
    else:
        s.update(injectToFirstFaultS=stats(t.get("injectToFirstFaultS") for t in passed),
                 injectToCriticalS=stats(t.get("injectToCriticalS") for t in passed),
                 clearToRecoveryInProgressS=stats(t.get("clearToRecoveryInProgressS") for t in passed),
                 clearToHealthyS=stats(t.get("clearToHealthyS") for t in passed))
    target_fault = {"SENSOR_FAILURE": "LIDAR_SENSOR_FAILURE", "LIDAR_OBSTRUCTION": "LIDAR_OBSTRUCTION"}.get(kind)
    s["isolation"] = [{"trial": t["trial"], "peers": t.get("isolation")} for t in rows if t.get("isolation")]
    s["peerCarriedInjectedFault"] = sum(1 for t in rows for p in (t.get("isolation") or {}).values()
                                       if kind == "SENSOR_FAILURE" and target_fault in p["faults"])
    m["scenarios"][kind] = s

# Source -> MQTT observer latency, throughput, duplicates, coverage
lat = defaultdict(list); ids = defaultdict(list)
for r in health:
    p = r["payload"]
    lat[p["vehicleId"]].append((P(r["observedAt"]) - P(p["sourceTimestamp"])).total_seconds() * 1000)
    ids[p["vehicleId"]].append(p["eventId"])
t0, t1 = P(capture[0]["observedAt"]), P(capture[-1]["observedAt"])
window = (t1 - t0).total_seconds()
m["window"] = {"start": capture[0]["observedAt"], "end": capture[-1]["observedAt"], "seconds": round(window, 1)}
m["sourceToObserverMs"] = {v: stats(lat[v]) for v in VEHICLES}
m["healthThroughputPerS"] = {v: round(len(ids[v]) / window, 2) for v in VEHICLES}
m["duplicateHealthDeliveries"] = {v: len(ids[v]) - len(set(ids[v])) for v in VEHICLES}
m["statusMessages"] = dict(Counter(r["payload"].get("vehicleId") for r in status))
m["rowsTotal"] = len(capture)

# Ditto readback: latency, twin size, persistence age (readback time - persisted source time)
rb = [r for r in load("twin-readback.jsonl") if "error" not in r]
m["dittoReadback"] = {v: {"latencyMs": stats(r["latencyMs"] for r in rb if r["vehicleId"] == v),
                          "bytesFirst": next(r["bytes"] for r in rb if r["vehicleId"] == v),
                          "bytesLast": [r["bytes"] for r in rb if r["vehicleId"] == v][-1],
                          "persistedSourceAgeS": stats((P(r["observedAt"]) - P(r["sourceTimestamp"])).total_seconds()
                                                       for r in rb if r["vehicleId"] == v and r.get("sourceTimestamp"))}
                      for v in VEHICLES}
m["dittoReadbackErrors"] = sum(1 for r in load("twin-readback.jsonl") if "error" in r)

# Docker CPU / memory
unit = {"B": 1 / 2 ** 20, "KiB": 1 / 1024, "MiB": 1, "GiB": 1024}
def mib(s):
    n, u = re.match(r"([\d.]+)\s*([A-Za-z]+)", s.split("/")[0].strip()).groups()
    return float(n) * unit[u]
ds = load("docker-stats.jsonl")
by = defaultdict(lambda: {"cpu": [], "mem": []})
for r in ds:
    if "error" in r: continue
    by[r["name"]]["cpu"].append(float(r["cpu"].rstrip("%"))); by[r["name"]]["mem"].append(mib(r["mem"]))
m["concurrentNonDemoContainers"] = sorted(k for k in by if not (k.startswith("qa-sdv-v2-e2e-") or k.startswith("qa-sdv-carla-runner")))
m["dockerStats"] = {k: {"cpuPercent": stats(v["cpu"]), "memMiB": stats(v["mem"])} for k, v in sorted(by.items())}
json.dump(m, open(RUN / "metrics.json", "w"), indent=2)


def save(fig, name):
    fig.tight_layout(); fig.savefig(FIG / f"{name}.svg"); fig.savefig(FIG / f"{name}.png", dpi=160); plt.close(fig)


# Fig: detection and recovery per scenario (median with min-max)
fig, ax = plt.subplots(figsize=(7.5, 3.6))
items = [("Sensor failure\ninject→CRITICAL", m["scenarios"]["SENSOR_FAILURE"]["injectToCriticalS"]),
         ("Sensor failure\nclear→HEALTHY", m["scenarios"]["SENSOR_FAILURE"]["clearToHealthyS"]),
         ("Obstruction\ninject→CRITICAL", m["scenarios"]["LIDAR_OBSTRUCTION"]["injectToCriticalS"]),
         ("Obstruction\nclear→HEALTHY", m["scenarios"]["LIDAR_OBSTRUCTION"]["clearToHealthyS"]),
         ("Dropout\npause→status silent", m["scenarios"]["SOURCE_PAUSE"]["pauseToStatusSourceSilentS"]),
         ("Dropout\nresume→fresh health", m["scenarios"]["SOURCE_PAUSE"]["resumeToFreshHealthS"])]
for i, (label, s) in enumerate(items):
    if s["n"]:
        ax.bar(i, s["median"], color="#2f6f5e" if "clear" in label or "resume" in label else "#c8743a")
        ax.vlines(i, s["min"], s["max"], color="black", lw=1)
        ax.text(i, s["max"] + 0.08, f"{s['median']:.2f} s\nn={s['n']}", ha="center", fontsize=7)
ax.set_ylim(0, max(s["max"] for _, s in items if s["n"]) * 1.25)
ax.set_xticks(range(len(items)), [l for l, _ in items], fontsize=7)
ax.set_ylabel("seconds (median, min–max)"); ax.set_title("Live CARLA command → MQTT health, run 1 (passed trials)", fontsize=9)
save(fig, "v2-carla-scenario-timing")

# Fig: source -> observer latency per vehicle
fig, ax = plt.subplots(figsize=(6, 3.2))
ax.boxplot([lat[v] for v in VEHICLES], showfliers=False)
ax.set_xticks([1, 2, 3], VEHICLES)
ax.set_ylabel("ms"); ax.set_title("CARLA source timestamp → MQTT observer, health messages", fontsize=9)
save(fig, "v2-carla-source-to-mqtt")

# Fig: Ditto readback latency and twin size over time (session degradation)
fig, (a1, a2) = plt.subplots(2, 1, figsize=(7, 4.6), sharex=True)
for v in VEHICLES:
    rs = [r for r in rb if r["vehicleId"] == v]
    x = [(P(r["observedAt"]) - t0).total_seconds() / 60 for r in rs]
    a1.plot(x, [r["latencyMs"] for r in rs], label=v, lw=1)
    a2.plot(x, [r["bytes"] / 1024 for r in rs], label=v, lw=1)
a1.set_ylabel("GET latency (ms)"); a2.set_ylabel("v2 properties (KiB)"); a2.set_xlabel("minutes since capture start")
a1.legend(fontsize=7); a1.set_title("Ditto twin readback during the CARLA session", fontsize=9)
save(fig, "v2-carla-ditto-readback")

# Fig: CPU per container (median and max)
demo = [k for k in by if k.startswith("qa-sdv-v2-e2e-") or k.startswith("qa-sdv-carla-runner")]
names = sorted(demo, key=lambda k: -statistics.median(by[k]["cpu"]))[:8]
fig, ax = plt.subplots(figsize=(7.5, 3.4))
ax.barh(range(len(names)), [statistics.median(by[n]["cpu"]) for n in names], color="#4a6fa5")
ax.scatter([max(by[n]["cpu"]) for n in names], range(len(names)), color="black", s=10, label="max")
ax.set_yticks(range(len(names)), [n.replace("qa-sdv-v2-e2e-", "").replace("qa-sdv-carla-runner-host.docker.internal-2000", "carla-runner") for n in names], fontsize=7)
ax.invert_yaxis(); ax.set_xlabel("CPU % (Docker, median; dot = max)"); ax.legend(fontsize=7)
ax.set_title("V2 demo container CPU during the CARLA session (5 s samples)", fontsize=9)
save(fig, "v2-carla-container-cpu")
print(json.dumps({k: m[k] for k in ("window", "sourceToObserverMs", "healthThroughputPerS", "duplicateHealthDeliveries")}, indent=1))
for k, s in m["scenarios"].items():
    print(k, {x: y for x, y in s.items() if x not in ("isolation",)})
