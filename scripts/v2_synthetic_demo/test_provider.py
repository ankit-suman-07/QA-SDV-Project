from datetime import datetime, timezone

from scripts.v2_dev.contract import validate
from scripts.v2_synthetic_demo.provider import observation


def test_observations_keep_vehicle_session_clock_and_explicit_provenance():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    session = {"sessionId": "demo-2", "sessionGeneration": 1}
    event = observation("vehicle-002", session, start, 5, 12, 3, "healthy")
    assert validate(event) == event
    assert event["eventId"] == "demo-2:5"
    assert event["sourceTimestamp"] == "2026-01-01T00:00:01.250Z"
    assert event["provenance"] == "SYNTHETIC"
    assert event["lidar"] == {"distanceMeters": 3, "sensorAvailable": True}
    failed = observation("vehicle-002", session, start, 6, 12, 3, "failed")
    assert validate(failed)["lidar"] == {"distanceMeters": None, "sensorAvailable": False}
