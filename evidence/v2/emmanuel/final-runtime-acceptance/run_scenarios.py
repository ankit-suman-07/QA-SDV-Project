"""Drive the live CARLA V2 demo through the approved scenarios and record raw evidence.

Demo stack (`scripts/v2-e2e-up.sh` on the demo branch), not the V2 acceptance stack.
Usage: run_scenarios.py RUNTIME_DIR OUT_DIR [TRIALS] [IDLE_SECONDS]

Records, all with observer UTC and monotonic time on the same host:
  capture.jsonl      every health and status message for the three vehicles (Beam capture rows)
  receipts.jsonl     every health persistence receipt (sdv/<v>/v2/health/receipt)
  twin-readback.jsonl  Ditto GET of each twin every 5 s: latency, size, lastEventId
  docker-stats.jsonl   CPU and memory of the demo's containers every 5 s
  actions.jsonl      every command sent, its HTTP result and the matching MQTT transitions
  trials.json        per-scenario trial results
Scenarios: healthy baseline; sensor failure (vehicle-001, provider /api/v1/fault);
source dropout (vehicle-003, provider /api/v1/fault SOURCE_PAUSE); LiDAR obstruction
(vehicle-002, backend V2 action API). The two peers of every target are checked for
isolation during each trial window. After the trials it keeps recording for IDLE_SECONDS
to show how the session degrades as the twins grow.
"""
import base64, json, os, ssl, subprocess, sys, threading, time, urllib.request, uuid
from datetime import datetime, timezone
import paho.mqtt.client as mqtt

RT, OUT = sys.argv[1], sys.argv[2]
N = int(sys.argv[3]) if len(sys.argv) > 3 else 5
IDLE = int(sys.argv[4]) if len(sys.argv) > 4 else 240
VEHICLES = ("vehicle-001", "vehicle-002", "vehicle-003")
os.makedirs(OUT, exist_ok=True)
sec = lambda n: open(os.path.join(RT, "secrets", n)).read().strip()
utc = lambda: datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
T0 = time.monotonic()
lock, stop = threading.Lock(), threading.Event()
health = []  # (mono, payload)
files = {n: open(os.path.join(OUT, n), "a") for n in
         ("capture.jsonl", "receipts.jsonl", "twin-readback.jsonl", "docker-stats.jsonl", "actions.jsonl")}


def write(name, rec):
    with lock:
        files[name].write(json.dumps(rec) + "\n"); files[name].flush()


def on_msg(_c, _u, m):
    mono, at = time.monotonic(), utc()
    p = json.loads(m.payload)
    parts = m.topic.split("/")
    if parts[-1] == "receipt":
        write("receipts.jsonl", {"observedAt": at, "observerElapsedSeconds": mono - T0, "topic": m.topic, "payload": p})
        return
    write("capture.jsonl", {"boundary": parts[-1], "topic": m.topic, "payload": p, "observedAt": at,
                            "observerElapsedSeconds": mono - T0})
    if parts[-1] == "health":
        with lock:
            health.append((mono, p))


client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="final-evidence-" + uuid.uuid4().hex[:8])
client.username_pw_set("c5-ingress", sec("c5-ingress"))
ctx = ssl.create_default_context(cafile=os.path.join(RT, "mqtt", "server.crt")); ctx.check_hostname = False
client.tls_set_context(ctx); client.on_message = on_msg
client.connect("127.0.0.1", 18884)
client.subscribe([(f"sdv/{v}/v2/{t}", 1) for v in VEHICLES for t in ("health", "status", "health/receipt")])
client.loop_start()


def sampler(name, fn, period=5):
    def run():
        while not stop.is_set():
            try:
                fn()
            except Exception as e:  # recorded, never fatal
                write(name, {"observedAt": utc(), "error": repr(e)[:200]})
            stop.wait(period)
    threading.Thread(target=run, daemon=True).start()


DITTO_AUTH = "Basic " + base64.b64encode(f"c5-ditto:{sec('c5-ditto')}".encode()).decode()


def readback():
    for v in VEHICLES:
        req = urllib.request.Request(f"http://127.0.0.1:18084/api/2/things/sdv:{v}/features/v2/properties",
                                     headers={"Authorization": DITTO_AUTH})
        t = time.monotonic()
        with urllib.request.urlopen(req, timeout=10) as r:
            body = r.read()
        doc = json.loads(body)
        write("twin-readback.jsonl", {"observedAt": utc(), "vehicleId": v, "latencyMs": round((time.monotonic() - t) * 1000, 1),
                                      "bytes": len(body), "lastEventId": doc.get("lastEventId"), "health": doc.get("health"),
                                      "sourceTimestamp": doc.get("sourceTimestamp")})


def stats():
    out = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{json .}}"], capture_output=True, text=True, timeout=20).stdout
    for line in out.splitlines():
        s = json.loads(line)
        write("docker-stats.jsonl", {"observedAt": utc(), "name": s["Name"], "cpu": s["CPUPerc"], "mem": s["MemUsage"]})


sampler("twin-readback.jsonl", readback); sampler("docker-stats.jsonl", stats)
TOKEN = sec("actions-token")


def post(url, body, token=None):
    headers = {"Content-Type": "application/json"}
    if token: headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, json.dumps(body).encode(), method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as r: return r.status, r.read().decode()[:300]
    except urllib.error.HTTPError as e: return e.code, e.read().decode()[:300]
    except Exception as e: return None, repr(e)[:200]


def command(kind, vehicle, verb):
    """Send one command; return (monotonic send time, record)."""
    t, at = time.monotonic(), utc()
    if kind == "LIDAR_OBSTRUCTION":
        aid = f"final-{verb.lower()}-{uuid.uuid4().hex[:8]}"
        code, resp = post("http://127.0.0.1:8082/api/v2/diagnostics/actions",
                          {"vehicleId": vehicle, "actionId": aid, "traceId": "trace-" + aid,
                           "action": f"{verb}_SCENARIO", "scenario": kind}, TOKEN)
    else:
        aid = None
        port = 8190 + int(vehicle[-1])
        code, resp = post(f"http://127.0.0.1:{port}/api/v1/fault", {"fault": kind, "action": verb})
    rec = {"sentAt": at, "kind": kind, "vehicleId": vehicle, "verb": verb, "actionId": aid, "http": code, "response": resp}
    write("actions.jsonl", rec)
    return t, rec


def wait_for(vehicle, pred, since, timeout):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        with lock:
            for mono, p in health:
                if mono >= since and p.get("vehicleId") == vehicle and pred(p):
                    return mono, p
        time.sleep(0.02)
    return None, None


def healthy(p):
    return p.get("health") == "HEALTHY" and not p.get("faults") and p.get("recoveryState") == "NONE" and not p.get("sourceSilent")


def peers_window(target, start, end):
    """Isolation: every peer health message in the window, and whether all stayed fault-free of the target fault."""
    out = {}
    with lock:
        for v in VEHICLES:
            if v == target: continue
            rows = [p for m, p in health if start <= m <= end and p.get("vehicleId") == v]
            out[v] = {"messages": len(rows), "states": sorted({p.get("health") for p in rows}),
                      "faults": sorted({f for p in rows for f in (p.get("faults") or [])})}
    return out


def ms(a, b): return a and round(a - b, 3)


SCENARIOS = {
    "SENSOR_FAILURE": ("vehicle-001", "LIDAR_SENSOR_FAILURE", 5),
    "SOURCE_PAUSE": ("vehicle-003", None, 8),
    "LIDAR_OBSTRUCTION": ("vehicle-002", "LIDAR_OBSTRUCTION", 5),
}
trials = {"baseline": None, "trials": []}
print("baseline 30 s", flush=True)
b0 = time.monotonic(); time.sleep(30)
with lock:
    trials["baseline"] = {v: {"messages": sum(1 for m, p in health if m >= b0 and p.get("vehicleId") == v),
                              "healthy": sum(1 for m, p in health if m >= b0 and p.get("vehicleId") == v and healthy(p))}
                          for v in VEHICLES}
print(trials["baseline"], flush=True)

for kind, (vehicle, fault, hold) in SCENARIOS.items():
    for i in range(1, N + 1):
        r = {"scenario": kind, "trial": i, "vehicleId": vehicle}
        ready, _ = wait_for(vehicle, healthy, time.monotonic(), 45)
        if not ready:
            r.update(status="FAILED", reason="target not HEALTHY within 45 s before inject")
            trials["trials"].append(r); print(r, flush=True); continue
        t0, inj = command(kind, vehicle, "INJECT"); r["inject"] = inj
        if kind == "SOURCE_PAUSE":
            last_before, _ = None, None
            time.sleep(hold)
            with lock:
                during = [(m, p) for m, p in health if t0 + 1.0 <= m <= time.monotonic() and p.get("vehicleId") == vehicle]
            silent, sp = wait_for(vehicle, lambda p: p.get("sourceSilent") is True, t0, 0.1)
            r.update(healthMessagesDuringPause=len(during), sourceSilentSeen=bool(silent),
                     pauseToSourceSilentS=ms(silent, t0))
        else:
            first, fp = wait_for(vehicle, lambda p: fault in (p.get("faults") or []), t0, 60)
            crit, _ = wait_for(vehicle, lambda p: p.get("health") == "CRITICAL" and fault in (p.get("faults") or []), t0, 60)
            r.update(injectToFirstFaultS=ms(first, t0), firstFaultHealth=fp and fp.get("health"),
                     injectToCriticalS=ms(crit, t0), criticalEventId=None)
            if crit:
                with lock:
                    r["criticalEventId"] = next(p["eventId"] for m, p in health if m == crit)
                time.sleep(hold)
        t1, clr = command(kind, vehicle, "CLEAR"); r["clear"] = clr
        if kind == "SOURCE_PAUSE":
            resumed, rp = wait_for(vehicle, lambda p: not p.get("sourceSilent"), t1, 30)
            r.update(resumeToFreshHealthS=ms(resumed, t1), resumedEventId=rp and rp.get("eventId"))
        else:
            inprog, _ = wait_for(vehicle, lambda p: p.get("recoveryState") == "IN_PROGRESS", t1, 30)
            done, dp = wait_for(vehicle, healthy, t1, 60)
            r.update(clearToRecoveryInProgressS=ms(inprog, t1), clearToHealthyS=ms(done, t1),
                     healthyEventId=dp and dp.get("eventId"))
        end = time.monotonic()
        r["isolation"] = peers_window(vehicle, t0, end)
        ok = inj["http"] in (200, 201, 202) and clr["http"] in (200, 201, 202) and (
            r.get("resumeToFreshHealthS") is not None if kind == "SOURCE_PAUSE" else r.get("clearToHealthyS") is not None)
        r["status"] = "PASSED" if ok else "FAILED"
        trials["trials"].append(r); print(json.dumps(r)[:400], flush=True)
        time.sleep(5)

print(f"idle recording {IDLE} s for session degradation", flush=True)
time.sleep(IDLE)
stop.set(); time.sleep(1); client.loop_stop(); client.disconnect()
trials["finishedAt"] = utc()
json.dump(trials, open(os.path.join(OUT, "trials.json"), "w"), indent=2)
print("done", flush=True)
