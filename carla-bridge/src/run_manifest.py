"""V2-C1/C2 run manifest: one CARLA session's identity mapping and clock origins.

Same vehicle rows as tests/fixtures/v2/observations/session-manifest.json, so
consumers (scripts.v2_dev.observation_mapping) read it unchanged. Actor and
sensor IDs are runtime values recorded for evidence; they are never identities.
Origins are rounded to milliseconds so the observation clock mapping is exact.
"""

import math
from datetime import timedelta, timezone

VEHICLE_IDS = ("vehicle-001", "vehicle-002", "vehicle-003")
BROKER_PORT = 55555


def _iso_ms(moment):
    moment = moment.astimezone(timezone.utc)
    moment -= timedelta(microseconds=moment.microsecond % 1000)
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_broker_endpoints(text):
    """'host:port,host:port,host:port' for vehicle-001..003 -> [(host, port), ...]."""
    endpoints = []
    for item in text.split(","):
        host, separator, port = item.strip().rpartition(":")
        if not separator or not host or not port.isdigit() or not 1 <= int(port) <= 65535:
            raise ValueError(f"invalid broker endpoint {item.strip()!r}; expected host:port")
        endpoints.append((host, int(port)))
    if len(endpoints) != len(VEHICLE_IDS) or len(set(endpoints)) != len(endpoints):
        raise ValueError("expected three distinct broker endpoints, one per vehicle")
    return endpoints


def session_of(manifest, vehicle_id):
    """(sessionId, sessionGeneration) for one vehicle: its row, else the shared session."""
    for row in manifest["vehicles"]:
        if row["vehicleId"] == vehicle_id:
            if "sessionId" in row:
                return row["sessionId"], row["sessionGeneration"]
            return manifest["sessionId"], manifest["sessionGeneration"]
    raise ValueError(f"{vehicle_id} is not in the session manifest")


def build_manifest(*, utc_origin, simulation_origin, actors, run, clock_uncertainty_seconds,
                   session_id=None, generation=None, sessions=None, brokers=None):
    """One session shared by all vehicles (session_id + generation), or per-vehicle
    `sessions` {vehicleId: {"sessionId", "sessionGeneration"}}. Every vehicle row
    carries its session; the top-level session is written only when it is shared."""
    if (sessions is None) == (session_id is None and generation is None):
        raise ValueError("give either session_id and generation, or per-vehicle sessions")
    if sessions is None:
        if type(generation) is not int or generation < 1 or not session_id:
            raise ValueError("session generation must be an integer >= 1")
        sessions = {vid: {"sessionId": session_id, "sessionGeneration": generation}
                    for vid in VEHICLE_IDS}
        shared = {"sessionId": session_id, "sessionGeneration": generation}
    else:
        if set(sessions) != set(VEHICLE_IDS):
            raise ValueError("per-vehicle sessions must cover vehicle-001..003")
        shared = {}
    if (type(clock_uncertainty_seconds) not in (int, float)
            or not math.isfinite(clock_uncertainty_seconds) or clock_uncertainty_seconds < 0):
        raise ValueError("clock uncertainty must be a finite number of seconds >= 0")
    if brokers is None:
        brokers = [(f"kuksa-{v.rsplit('-', 1)[1]}", BROKER_PORT) for v in VEHICLE_IDS]
    if len(brokers) != len(VEHICLE_IDS) or len(set(brokers)) != len(brokers):
        raise ValueError("expected three distinct broker endpoints, one per vehicle")
    rows = sorted(actors)
    if tuple(vehicle for vehicle, _, _ in rows) != VEHICLE_IDS:
        raise ValueError("actors must map vehicle-001, vehicle-002 and vehicle-003 exactly once")
    runtime_ids = [actor for _, actor, _ in rows] + [sensor for _, _, sensor in rows]
    if len(set(runtime_ids)) != len(runtime_ids):
        raise ValueError("each actor and sensor ID must be distinct")

    vehicles = []
    for (vehicle_id, actor_id, sensor_id), (broker, broker_port) in zip(rows, brokers):
        number = vehicle_id.rsplit("-", 1)[1]
        vehicles.append({
            "vehicleId": vehicle_id,
            "actorId": actor_id,
            "sensorId": sensor_id,
            "provider": f"provider-{number}",
            "broker": broker,
            "brokerPort": broker_port,
            "app": f"app-{number}",
            "twinId": f"sdv:{vehicle_id}",
            "sessionId": sessions[vehicle_id]["sessionId"],
            "sessionGeneration": sessions[vehicle_id]["sessionGeneration"],
        })

    return {
        "provenance": "CARLA",
        **shared,
        "utcOrigin": _iso_ms(utc_origin),
        "simulationOrigin": round(simulation_origin, 3),
        "clock": {"utcAnchor": "host system clock via container",
                  "uncertaintySeconds": clock_uncertainty_seconds},
        "vehicles": vehicles,
        "run": run,
    }
