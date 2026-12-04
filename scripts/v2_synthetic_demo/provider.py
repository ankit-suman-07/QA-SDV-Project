"""Generate independent synthetic inputs, then use the standard V2 adapter."""

import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import signal
import sqlite3
import time

from scripts.v1_dev.contract import iso, parse_timestamp
from scripts.v2_dev.observation_publisher import Kuksa, Mqtt, Publisher


PERIOD = 0.25


def observation(vehicle, session, origin, frame, speed, distance, mode):
    elapsed = frame * PERIOD
    source = iso(origin + timedelta(seconds=elapsed))
    valid = mode == "healthy"
    return {
        "schemaVersion": "2.0.0", "vehicleId": vehicle, **session,
        "eventId": f"{session['sessionId']}:{frame}", "sequence": frame,
        "frame": frame, "simulationSeconds": elapsed, "sourceTimestamp": source,
        "processingTimestamp": source, "provenance": "SYNTHETIC",
        "velocityMetersPerSecond": {"x": speed, "y": 0, "z": 0},
        "lidar": {"distanceMeters": distance if valid else None, "sensorAvailable": valid},
    }


def now():
    return datetime.now(timezone.utc)


def main():
    from kuksa_client.grpc import VSSClient
    import paho.mqtt.client as mqtt
    from scenario_control import ScenarioControl
    from scenario_provider import serve

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    parser.add_argument("vehicle")
    args = parser.parse_args()
    runtime, vehicle = args.runtime, args.vehicle
    config = json.loads((runtime / "config.json").read_text())
    manifest = json.loads((runtime / "manifest.json").read_text())
    entry = next(row for row in manifest["vehicles"] if row["vehicleId"] == vehicle)
    session = {key: entry[key] for key in ("sessionId", "sessionGeneration")}
    profile = config["vehicles"][vehicle]
    origin = parse_timestamp(manifest["utcOrigin"])
    user = f"adapter-{vehicle}"

    def client():
        connection = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"synthetic-{vehicle}",
                                 protocol=mqtt.MQTTv5)
        connection.tls_set(str(runtime / "mqtt/server.crt"))
        connection.username_pw_set(user, (runtime / "secrets" / user).read_text().strip())
        return connection

    def stop(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    control = ScenarioControl(vehicle)
    kuksa = Kuksa(VSSClient(entry["broker"], entry["brokerPort"], ensure_startup_connection=False))
    companion = Mqtt(client, "127.0.0.1", config["mqttPort"])
    server = serve(control, profile["scenarioPort"], host="127.0.0.1")
    mode_file = runtime / f"{vehicle}.mode"
    try:
        with closing(sqlite3.connect(runtime / f"{vehicle}.source.sqlite")) as db, (
            runtime / f"{vehicle}.ground-truth.jsonl"
        ).open("a", buffering=1) as truth:
            publisher = Publisher(db, vehicle, manifest, kuksa, companion, clock=now)
            publisher.resume()
            frame = -1
            while True:
                next_frame = int((now() - origin).total_seconds() / PERIOD)
                if next_frame <= frame:
                    time.sleep(0.025)
                    continue
                frame = next_frame
                mode = mode_file.read_text().strip() if mode_file.exists() else "healthy"
                if mode == "dropout":
                    continue
                changes = control.drain()
                active = control.active
                if changes:
                    active = changes[0].action == "INJECT_SCENARIO"
                event = observation(vehicle, session, origin, frame, profile["speedMps"],
                                    3 if active else profile["distanceMeters"], mode)
                if changes:
                    change = changes[0]
                    event.update(actionId=change.action_id, traceId=change.trace_id)
                publisher.accept(json.dumps(event))
                if changes:
                    record = {"vehicleId": vehicle, "eventId": event["eventId"],
                              "actionId": change.action_id, "traceId": change.trace_id,
                              "sourceTimestamp": event["sourceTimestamp"], "active": active}
                    truth.write(json.dumps(record) + "\n")
                    control.complete(change, True, record, world_active=active)
    except KeyboardInterrupt:
        pass
    finally:
        control.stop()
        server.shutdown()
        server.server_close()
        companion.close()
        kuksa.close()


if __name__ == "__main__":
    main()
