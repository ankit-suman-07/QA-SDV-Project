# Measurement only (out of repo): times C5 ingress saves when DEMO_PROFILE_OUT is set.
import os
if os.environ.get("DEMO_PROFILE_OUT"):
    import sys, time, json, threading
    sys.path.insert(0, os.getcwd())
    import ditto.v1_writer as w
    import ditto.c5_ditto_store as s
    sys.path.pop(0)
    out = open(os.environ["DEMO_PROFILE_OUT"], "a", buffering=1)
    lock = threading.Lock()
    tl = threading.local()

    def log(rec):
        with lock:
            out.write(json.dumps(rec) + "\n")

    orig_http = w.DittoWriter._http
    def _http(self, method, path, **kw):
        t = time.perf_counter(); r = None
        try:
            r = orig_http(self, method, path, **kw)
            return r
        finally:
            d = time.perf_counter() - t
            calls = getattr(tl, "calls", None)
            if calls is not None:
                size = len(r.content) if (r is not None and method == "GET") else None
                calls.append((method, "props" if path.endswith("/properties") else "thing", round(d * 1000, 1), size))
    w.DittoWriter._http = _http

    orig_rec = s.record_observation
    def record_observation(ledger, candidate, **kw):
        t = time.perf_counter()
        try:
            return orig_rec(ledger, candidate, **kw)
        finally:
            tl.ids = len(ledger.get("observationIds") or ())
            tl.rec_ms = round((time.perf_counter() - t) * 1000, 1)
    s.record_observation = record_observation

    orig_persist = s.C5HealthStore.persist_health
    def persist_health(self, topic, raw):
        tl.calls = []; tl.ids = None; tl.rec_ms = None
        t = time.perf_counter()
        try:
            return orig_persist(self, topic, raw)
        finally:
            total = round((time.perf_counter() - t) * 1000, 1)
            calls = tl.calls; tl.calls = None
            http = round(sum(c[2] for c in calls), 1)
            log({"t": time.time(), "topic": topic.split("/")[1], "ids": tl.ids, "total_ms": total,
                 "http_ms": http, "python_ms": round(total - http, 1), "record_ms": tl.rec_ms,
                 "calls": calls})
    s.C5HealthStore.persist_health = persist_health
