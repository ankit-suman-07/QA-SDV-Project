"""Preparation of per-vehicle VSS writes from the C2 replay envelope."""

import json
from datetime import timedelta

from ditto.v2_supporting_telemetry import FIELD as SUPPORTING_TELEMETRY, SIGNALS
from scripts.v1_dev.contract import ContractError, decode_event, parse_timestamp, require
from scripts.v2_dev.contract import VEHICLES, speed_kmh, validate

DISTANCE = "Vehicle.Automation.Lidar.Front.NearestObstacleDistance"
SPEED = "Vehicle.Speed"
VALIDITY = "Vehicle.Automation.Lidar.Front.IsHealthy"


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def load_manifest(path):
    """Read a CARLA manifest without silently discarding duplicate fields."""
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)


def _session_pair(record):
    keys = ("sessionId", "sessionGeneration")
    if not any(key in record for key in keys):
        return None
    session_id, generation = (record.get(key) for key in keys)
    require(
        isinstance(session_id, str) and bool(session_id) and session_id == session_id.strip()
        and all(not 0xD800 <= ord(char) <= 0xDFFF for char in session_id)
        and type(generation) is int and generation >= 1,
        "INVALID_MANIFEST", "expected a complete and valid session pair",
    )
    return generation, session_id


def manifest_sessions(manifest):
    """Resolve vehicle sessions from legacy shared or complete per-vehicle manifests."""
    require(isinstance(manifest, dict) and isinstance(manifest.get("vehicles"), list),
            "INVALID_MANIFEST", "expected a list of vehicle rows")
    shared = _session_pair(manifest)
    sessions = {}
    uses_rows = None
    for row in manifest["vehicles"]:
        require(isinstance(row, dict) and row.get("vehicleId") in VEHICLES,
                "INVALID_MANIFEST", "invalid vehicle row")
        vehicle = row["vehicleId"]
        require(vehicle not in sessions, "INVALID_MANIFEST", "duplicate vehicle row")
        pair = _session_pair(row)
        has_pair = pair is not None
        require(uses_rows is None or uses_rows == has_pair,
                "INVALID_MANIFEST", "mixed shared and per-vehicle rows")
        uses_rows = has_pair
        require(pair is not None or shared is not None,
                "INVALID_MANIFEST", "missing vehicle session")
        require(shared is None or pair is None or pair == shared,
                "INVALID_MANIFEST", "vehicle session conflicts with shared session")
        sessions[vehicle] = pair if has_pair else shared
    if shared is None:
        require(len({pair[1] for pair in sessions.values()}) == len(sessions),
                "INVALID_MANIFEST", "per-vehicle session IDs must be distinct")
    return sessions


def prepare_observation(wire, *, vehicle_id, manifest, now, previous=None):
    """Return the original envelope and VSS values, or None for an exact retry.

    The caller supplies a trusted session manifest and the last accepted envelope
    for this vehicle, including across session rollover. This function performs
    no I/O and does not advance the watermark.
    """
    try:
        if isinstance(wire, bytes):
            wire = wire.decode("utf-8")
        event = decode_event(wire)
        # json.loads can produce infinity for overflowing numeric literals.
        json.dumps(event, allow_nan=False)
        validate(event)
    except ContractError:
        raise
    except (ValueError, OverflowError, RecursionError) as error:
        raise ContractError("MALFORMED_JSON", "invalid UTF-8, nesting or numeric value") from error

    require(event["vehicleId"] == vehicle_id, "TARGET_MISMATCH", "configured vehicle")
    sessions = manifest_sessions(manifest)
    require(vehicle_id in sessions,
            "UNKNOWN_VEHICLE", "vehicle absent from trusted manifest")
    session = event["sessionGeneration"], event["sessionId"]
    require(session == sessions[vehicle_id],
            "UNREGISTERED_SESSION", "configured session")
    require("distanceMeters" in event["lidar"], "MISSING_FIELD", "lidar.distanceMeters")

    if "actionId" in event or "traceId" in event:
        for key in ("actionId", "traceId"):
            value = event.get(key)
            require(isinstance(value, str) and bool(value.strip()), "INVALID_TYPE", key)

    source = parse_timestamp(event["sourceTimestamp"])
    try:
        expected_source = parse_timestamp(manifest["utcOrigin"]) + timedelta(
            seconds=event["simulationSeconds"] - manifest["simulationOrigin"]
        )
    except OverflowError as error:
        raise ContractError("CLOCK_MAPPING", "simulation time outside UTC range") from error
    require(source == expected_source, "CLOCK_MAPPING", "source time disagrees with manifest")
    require(source - now <= timedelta(seconds=1), "FUTURE_SOURCE", "source time exceeds tolerance")

    if previous is not None:
        require(previous["vehicleId"] == vehicle_id, "TARGET_MISMATCH", "watermark vehicle")
        if event["eventId"] == previous["eventId"]:
            require(event == previous, "EVENT_ID_CONFLICT", "changed payload")
            return None
        require(source > parse_timestamp(previous["sourceTimestamp"]),
                "OUT_OF_ORDER", "source time must advance")
        if session == (previous["sessionGeneration"], previous["sessionId"]):
            require(all(event[key] > previous[key] for key in ("sequence", "frame")),
                    "OUT_OF_ORDER", "sequence and frame must advance")
        else:
            require(event["sessionGeneration"] > previous["sessionGeneration"],
                    "OUT_OF_ORDER", "session generation must advance")

    lidar = event["lidar"]
    signals = {VALIDITY: lidar["sensorAvailable"]}
    if lidar["sensorAvailable"]:
        distance = lidar["distanceMeters"]
        require(distance <= float.fromhex("0x1.fffffep127"), "INVALID_TYPE", "distance exceeds VSS float")
        signals[DISTANCE] = float(distance)
    if "velocityMetersPerSecond" in event:
        signals[SPEED] = speed_kmh(event["velocityMetersPerSecond"])
    signals.update(supporting_writes(event.get(SUPPORTING_TELEMETRY)))
    return event, signals


def supporting_writes(readings):
    return {SIGNALS[key][0]: reading["value"] for key, reading in (readings or {}).items()
            if key in SIGNALS and reading["value"] is not None}
