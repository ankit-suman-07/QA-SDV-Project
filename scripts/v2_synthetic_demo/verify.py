"""Exercise the running demo, capture MQTT observations, and publish a Beam summary."""

import argparse
import base64
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import threading
import time
from urllib.request import Request, urlopen

import paho.mqtt.client as mqtt

from scripts.v1_dev.contract import iso
from scripts.v2_dev.contract import VEHICLES


def now():
    return iso(datetime.now(timezone.utc))


def read(url, payload=None, headers=None):
    body = None if payload is None else json.dumps(payload).encode()
    headers = {**(headers or {}), "Content-Type": "application/json"}
    with urlopen(Request(url, data=body, headers=headers), timeout=5) as response:
        return json.load(response)


def eventually(label, predicate, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(.25)
    raise RuntimeError(f"Timed out waiting for {label}")


def exercise(runtime, output):
    gateway = "http://127.0.0.1:3000/api/v2"
    diagnostics = gateway + "/diagnostics"
    target, peers = "vehicle-002", ("vehicle-001", "vehicle-003")
    start_time, elapsed_origin = now(), time.monotonic()
    rows = []
    lock = threading.Lock()
    subscribed = threading.Event()
    principal = "c5-ingress"
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv5)
    client.tls_set(str(runtime / "mqtt/server.crt"))
    client.username_pw_set(principal, (runtime / "secrets" / principal).read_text().strip())

    def received(_client, _user, message):
        boundary = message.topic.rsplit("/", 1)[-1]
        with lock:
            rows.append(dict(boundary=boundary, topic=message.topic, payload=json.loads(message.payload),
                             observedAt=now(), observerElapsedSeconds=time.monotonic() - elapsed_origin))

    client.on_message = received
    client.on_subscribe = lambda _c, _u, _i, reasons, _p: (
        subscribed.set() if all(not code.is_failure for code in reasons) else None
    )
    client.connect("127.0.0.1", 18886)
    client.subscribe([(f"sdv/{v}/v2/{topic}", 1) for v in sorted(VEHICLES)
                      for topic in ("health", "status")])
    client.loop_start()

    def state(v):
        return read(f"{gateway}/vehicles/{v}/state")

    def healthy(value):
        return value["healthStatus"] == "HEALTHY" and value["availability"] == "AVAILABLE"

    def target_when(label, predicate):
        def check():
            current = state(target)
            assert all(healthy(state(peer)) for peer in peers), f"peer affected during {label}"
            return current if predicate(current) else None
        return eventually(label, check)

    def set_mode(mode):
        path = runtime / f"{target}.mode"
        temporary = path.with_suffix(".verify")
        temporary.write_text(mode)
        temporary.replace(path)

    def action(command):
        identifier = f"demo-{command.lower()}-{time.time_ns()}"
        request = dict(vehicleId=target, actionId=identifier, traceId=f"trace-{identifier}",
                       action=command, scenario="LIDAR_OBSTRUCTION")
        accepted = read(diagnostics + "/actions", request)
        assert accepted["status"] == "ACCEPTED", accepted
        return identifier

    def outcome(identifier):
        def check():
            value = read(diagnostics + f"/actions/{identifier}")
            assert value["status"] not in ("FAILED", "TIMED_OUT"), value
            return value if value["status"] == "SUCCEEDED" else None
        return eventually(identifier, check)

    def native(kind):
        channels = []
        if (runtime / "rpc-2.cid").exists():
            channels.append("health")
        if (runtime / "opensovd/routes.json").exists():
            channels.append("faults")
        for channel in channels:
            projection = read(f"{diagnostics}/vehicles/{target}/{channel}")
            assert projection["vehicleId"] == target, projection
            if channel == "faults":
                assert bool(projection["items"]) == (kind == "obstructed"), projection
            result[f"{kind}-{channel}-native"] = projection

    result = {}
    try:
        assert subscribed.wait(5), "MQTT subscriptions were not acknowledged"
        result["initial"] = {v: state(v) for v in sorted(VEHICLES)}
        for sample in result["initial"].values():
            assert healthy(sample)
            assert sample["lidar"]["distanceMeters"] is not None
            telemetry = sample["telemetry"]
            assert all(value is not None for key, value in telemetry.items() if key != "provenance")
            assert set(telemetry["provenance"].values()) == {"SYNTHETIC"}
        native("healthy")
        inject = action("INJECT_SCENARIO")
        result["obstructed"] = target_when("obstruction", lambda s: "LIDAR_OBSTRUCTION" in s["activeFaults"])
        result["inject"] = outcome(inject)
        native("obstructed")
        clear = action("CLEAR_SCENARIO")
        result["recovered"] = target_when("clear and recovery", healthy)
        result["clear"] = outcome(clear)
        result["history"] = read(f"{diagnostics}/vehicles/{target}/actions")
        set_mode("failed")
        result["sensorFailed"] = target_when("sensor failure", lambda s: "LIDAR_SENSOR_FAILURE" in s["activeFaults"])
        set_mode("healthy")
        result["sensorRecovered"] = target_when("sensor recovery", healthy)
        set_mode("dropout")
        result["silent"] = target_when("status silence", lambda s: s["sourceSilent"] is True)
        result["stale"] = target_when("staleness", lambda s: s["availability"] == "STALE")
        assert result["stale"]["lastEventId"] == result["silent"]["lastEventId"]
        set_mode("healthy")
        result["resumed"] = target_when("resumed source", lambda s: healthy(s) and s["sourceSilent"] is False)
        assert result["resumed"]["lastEventId"] != result["stale"]["lastEventId"]
        password = (runtime / "secrets/c5-backend").read_text().strip()
        basic = base64.b64encode(f"c5-backend:{password}".encode()).decode()
        twins = {v: read(f"http://127.0.0.1:18086/api/2/things/sdv:{v}",
                         headers={"Authorization": f"Basic {basic}"}) for v in sorted(VEHICLES)}
        result["twins"] = twins
        result["fleet"] = read(gateway + "/fleet")
        with lock:
            captured = {row["payload"].get("eventId") for row in rows}
        with lock:
            peer_health = [r["payload"] for r in rows if r["boundary"] == "health"
                           and r["payload"]["vehicleId"] in peers]
        assert {r["vehicleId"] for r in peer_health} == set(peers)
        assert all(r["health"] == "HEALTHY" and not r["sourceSilent"] for r in peer_health)
        for key in ("obstructed", "sensorFailed", "resumed"):
            assert result[key]["lastEventId"] in captured, key
        for vehicle, twin in twins.items():
            persisted = twin["features"]["v2"]["properties"]["lastEventId"]
            assert persisted in captured, vehicle
        return result
    finally:
        set_mode("healthy")
        client.disconnect()
        client.loop_stop()
        capture = output / "capture.jsonl"
        capture.write_text("".join(json.dumps(row) + "\n" for row in rows))
        sessions = json.loads((runtime / "sessions.json").read_text())
        manifest = dict(schemaVersion="1.0.0", runId=runtime.name, scope="RECORDED_MQTT",
                        implementationSha=(runtime / "revision").read_text().strip(),
                        windowStart=start_time, windowEnd=now(),
                        captureSha256=hashlib.sha256(capture.read_bytes()).hexdigest(),
                        evidence=dict(health="CAPTURED", status="CAPTURED", healthReceipts="NOT_CAPTURED",
                                      statusReadback="NOT_CAPTURED", ingressDispositions="NOT_CAPTURED"),
                        authorizedSessions={v: [s] for v, s in sessions.items()})
        (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        timings = {v: [] for v in sessions}
        for row in rows:
            if row["boundary"] == "health":
                event = row["payload"]
                from_source = datetime.fromisoformat(row["observedAt"]) - datetime.fromisoformat(event["sourceTimestamp"])
                timings[event["vehicleId"]].append(from_source.total_seconds() * 1000)
        result["mqttSourceToObserverMs"] = {
            v: {"count": len(values), "median": sorted(values)[len(values)//2], "max": max(values)}
            for v, values in timings.items() if values
        }
        (output / "results.json").write_text(json.dumps(result, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    exercise(args.runtime, args.output)
    beam = args.output / "beam"
    subprocess.run([sys.executable, "-B", "-m", "analytics.beam.pipeline",
                    "--manifest", str(args.output / "manifest.json"),
                    "--capture", str(args.output / "capture.jsonl"), "--output-dir", str(beam)], check=True)
    destination = args.runtime / "frontend/beam-summary.json"
    temporary = destination.with_suffix(".tmp")
    temporary.write_bytes((beam / "summary.json").read_bytes())
    temporary.replace(destination)
    print(f"Verified three-vehicle telemetry, actions, isolation, recovery and Beam. Evidence: {args.output}")


if __name__ == "__main__":
    main()
