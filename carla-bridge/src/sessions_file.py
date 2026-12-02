"""Authorized per-vehicle sessions in the #73 sessions.json schema.

{"vehicle-001": {"sessionId": "...", "sessionGeneration": 1}, ...}, optionally
wrapped as {"fixtureLabel": ..., "sessions": {...}} like the synthetic fixture.
The rules match integration/v2/prepare.py validate_sessions (all three vehicles,
only those two keys, nonblank unpadded ID, integer generation 1), plus distinct
session IDs: one shared ID would merge the vehicles' identities.
"""

import json

from run_manifest import VEHICLE_IDS

MAX_BYTES = 65536


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def load_sessions(path):
    with open(path, "rb") as handle:
        raw = handle.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("sessions file exceeds the C5 size limit")
    data = json.loads(raw, object_pairs_hook=_unique_object)
    if type(data) is dict and "sessions" in data:
        data = data["sessions"]
    if type(data) is not dict or set(data) != set(VEHICLE_IDS):
        raise ValueError("expected sessions for all three registered vehicle IDs")
    for entry in data.values():
        if type(entry) is not dict or set(entry) != {"sessionId", "sessionGeneration"}:
            raise ValueError("expected only sessionId and sessionGeneration per vehicle")
        session = entry["sessionId"]
        if (type(session) is not str or not session or session.strip() != session
                or any(0xD800 <= ord(c) <= 0xDFFF for c in session)):
            raise ValueError("expected a nonblank, unpadded Unicode session ID")
        if type(entry["sessionGeneration"]) is not int or entry["sessionGeneration"] != 1:
            raise ValueError("initial C5 requires integer generation 1")
    if len({entry["sessionId"] for entry in data.values()}) != len(VEHICLE_IDS):
        raise ValueError("each vehicle needs a distinct session ID")
    return {vid: dict(data[vid]) for vid in VEHICLE_IDS}
