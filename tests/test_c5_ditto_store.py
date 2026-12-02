"""Offline tests against the existing Ditto HTTP resource fake."""

from copy import deepcopy
from hashlib import sha256
import json
from unittest.mock import Mock

import pytest
import requests

from ditto.c5_ditto_store import C5HealthStore
from ditto.c5_fingerprint import fingerprint_envelope, validate_status_reference
from ditto.mqtt_ingress import EventError, WatermarkError, encode_json
from ditto.v1_writer import DittoConfig, DittoError
from test_v2_ditto_writer import DittoHTTP, FEATURE_PATH, PROPERTIES_PATH, TARGET, TOPIC, event_at


def store(http, **overrides):
    options = dict(initial_sessions={v: "session-1" for v in http.twins},
                   max_observations=3, request=http)
    return C5HealthStore(DittoConfig("http://ditto.invalid", "fixture", "fixture"), **(options | overrides))


def send(writer, sequence=0, **changes):
    return writer.persist_health(TOPIC, json.dumps(event_at(sequence, **changes)).encode())


def saved(http, vehicle=TARGET):
    return http.twins[vehicle]["features"]["v2"]["properties"]


def test_conditional_create_and_update_commit_projection_and_metadata_together():
    http = DittoHTTP()
    original = deepcopy(http.twins)
    writer = store(http)
    for sequence in (0, 1):
        event = event_at(sequence)
        raw = json.dumps(event).encode()
        result = writer.persist_health(TOPIC, raw)
        assert result == fingerprint_envelope(TOPIC, raw)
        assert json.loads(raw) == event == result.envelope
        props = saved(http)
        assert props["lastEventId"] == props["_ingress"]["latest"]["eventId"] == event["eventId"]
        assert props["_ingress"]["latest"]["fingerprint"] == result.sha256
        assert props["_ingress"]["observationCount"] == sequence + 1
        assert {k: v for k, v in props.items() if k not in {"_ingress", "lastEventId"}} == {
            k: v for k, v in event.items() if k != "eventId"
        }
    writes = [(path, headers) for method, path, headers in http.calls if method == "PUT"]
    assert [path for path, _ in writes] == [FEATURE_PATH, PROPERTIES_PATH]
    assert writes[0][1]["If-None-Match"] == "*"
    assert writes[1][1]["If-Match"] == '"feature-revision-1"'
    actual = deepcopy(http.twins)
    actual[TARGET]["features"].pop("v2")
    assert actual == original


def test_restart_exact_retry_uses_original_digest_after_status_overlay():
    http = DittoHTTP()
    original = send(store(http), health="CRITICAL", faults=["LIDAR_OBSTRUCTION"],
                    recoveryState="IN_PROGRESS", recoveryStartedAt=event_at(0)["sourceTimestamp"])
    projected = deepcopy(saved(http))
    projected.update(sourceSilent=True, recoveryState="NONE", recoveryStartedAt=None)
    http.store(TARGET, projected)
    restarted = store(http)
    assert restarted.persist_health(TOPIC, json.dumps(original.envelope).encode()) == original
    assert len(http.put_headers()) == 1
    assert saved(http) == projected


@pytest.mark.parametrize("historical", [False, True])
def test_restart_rejects_conflicting_event_id(historical):
    http = DittoHTTP()
    first = send(store(http))
    if historical:
        send(store(http), 1)
    before = deepcopy(saved(http))
    writes = len(http.put_headers())
    with pytest.raises(EventError, match="^EVENT_ID_CONFLICT$"):
        send(store(http), 2, eventId=first.envelope["eventId"])
    assert saved(http) == before and len(http.put_headers()) == writes


def test_412_reloads_and_retries_conditionally():
    http = DittoHTTP()
    send(store(http))
    http.before_put.append(lambda: 412)
    result = send(store(http), 1)
    assert saved(http)["_ingress"]["latest"]["fingerprint"] == result.sha256
    assert len(http.put_headers()) == 3
    assert [method for method, _, _ in http.calls][-6:] == ["GET", "GET", "PUT", "GET", "GET", "PUT"]


@pytest.mark.parametrize("same_content", [True, False])
def test_concurrent_creator_requires_authoritative_reconciliation(same_content):
    http = DittoHTTP()
    competing = store(http)
    changes = {} if same_content else {"simulationSeconds": 51}
    http.before_put.append(lambda: (send(competing, **changes), 412)[1])
    if same_content:
        assert send(store(http)) == fingerprint_envelope(TOPIC, json.dumps(event_at(0)).encode())
    else:
        with pytest.raises(EventError, match="^EVENT_ID_CONFLICT$"):
            send(store(http))
    assert saved(http)["simulationSeconds"] == event_at(0, **changes)["simulationSeconds"]
    assert len(http.put_headers()) == 2


def test_412_exhaustion_never_reports_acceptance():
    http = DittoHTTP()
    http.before_put.extend([lambda: 412] * 2)
    with pytest.raises(DittoError, match="^DITTO_CONCURRENT_UPDATE status=412$"):
        send(store(http))
    assert len(http.put_headers()) == 2
    assert "v2" not in http.twins[TARGET]["features"]


@pytest.mark.parametrize("committed", [False, True])
def test_timeout_requires_durable_confirmation(committed):
    http = DittoHTTP()

    def timeout():
        raise requests.Timeout("simulated timeout")

    if committed:
        http.lose_reply = True
        result = send(store(http))
        assert saved(http)["_ingress"]["latest"]["fingerprint"] == result.sha256
    else:
        http.before_put.append(timeout)
        with pytest.raises(DittoError, match="^C5_WRITE_UNRESOLVED$"):
            send(store(http))
        assert "v2" not in http.twins[TARGET]["features"]
    assert len(http.put_headers()) == 1


def test_capacity_preserves_membership_and_exact_retry():
    http = DittoHTTP()
    writer = store(http, max_observations=1)
    first = send(writer)
    before = deepcopy(saved(http))
    with pytest.raises(WatermarkError, match="^C5_REPLAY_CAPACITY$"):
        send(writer, 1)
    assert send(writer) == first
    assert len(http.put_headers()) == 1 and saved(http) == before


def test_legacy_v2_feature_never_initializes_a_new_ledger():
    http = DittoHTTP()
    http.store(TARGET, {"lastEventId": "legacy"})
    with pytest.raises(DittoError, match="^C5_LEGACY_STATE$"):
        send(store(http))
    assert http.put_headers() == [] and saved(http) == {"lastEventId": "legacy"}


@pytest.mark.parametrize("mutation", [
    lambda p: p["_ingress"].update(version=2),
    lambda p: p["_ingress"]["observationIds"].clear(),
    lambda p: p.update(sequence=9),
])
def test_invalid_persisted_state_fails_closed(mutation):
    http = DittoHTTP()
    send(store(http))
    mutation(saved(http))
    before = deepcopy(saved(http))
    with pytest.raises(WatermarkError, match="^(INVALID_C5_REPLAY_STATE|INVALID_PERSISTED_STATE)$"):
        send(store(http), 1)
    assert saved(http) == before and len(http.put_headers()) == 1


def test_unverified_session_and_successor_are_rejected():
    http = DittoHTTP()
    with pytest.raises(EventError, match="^UNREGISTERED_SESSION$"):
        send(store(http), sessionId="publisher-selected")
    with pytest.raises(EventError, match="^UNREGISTERED_SESSION$"):
        send(store(http), sessionId="session-2", sessionGeneration=2)
    assert http.put_headers() == []


def test_definite_persistence_error_never_reports_acceptance():
    http = DittoHTTP()
    http.before_put.append(lambda: 403)
    with pytest.raises(DittoError, match="^DITTO_AUTH_FAILURE status=403$"):
        send(store(http))
    assert "v2" not in http.twins[TARGET]["features"]


@pytest.mark.parametrize("extra", [0, 1])
def test_complete_metadata_byte_budget_exact_boundary(extra):
    probe = DittoHTTP()
    send(store(probe), eventId="observation-?")
    size = len(encode_json(saved(probe)["_ingress"]))
    http = DittoHTTP()
    writer = store(http, max_metadata_bytes=size - extra)
    before = deepcopy(http.twins)
    if extra:
        with pytest.raises(WatermarkError, match="^C5_REPLAY_CAPACITY$"):
            send(writer, eventId="observation-?")
        assert http.twins == before and http.put_headers() == []
    else:
        first = send(writer, eventId="observation-?")
        assert len(encode_json(saved(http)["_ingress"])) == size
        assert send(writer, eventId="observation-?") == first
        assert len(http.put_headers()) == 1
        assert all(http.twins[v] == before[v] for v in before if v != TARGET)


def test_412_reloads_concurrent_membership_before_checking_metadata_budget():
    probe = DittoHTTP()
    send(store(probe), 1)
    limit = len(encode_json(saved(probe)["_ingress"]))
    http = DittoHTTP()
    competing = store(http)
    http.before_put.append(lambda: (send(competing), 412)[1])
    writer = store(http, max_metadata_bytes=limit)
    with pytest.raises(WatermarkError, match="^C5_REPLAY_CAPACITY$"):
        send(writer, 1)
    assert len(http.put_headers()) == 2  # Failed create and winning create only.
    assert saved(http)["_ingress"]["observationCount"] == 1
    assert send(writer).envelope["eventId"] == event_at(0)["eventId"]
    assert len(http.put_headers()) == 2


def test_properties_precondition_does_not_guard_unrelated_thing_growth():
    http = DittoHTTP()
    send(store(http))
    revision = http.etag(TARGET)
    attributes = http.twins[TARGET]["attributes"]

    def grow_unrelated_attribute():
        attributes["concurrentGrowth"] = "x" * 1024
        assert http.etag(TARGET) == revision

    http.before_put.append(grow_unrelated_attribute)
    send(store(http), 1)
    assert http.put_headers()[-1]["If-Match"] == revision
    assert len(attributes["concurrentGrowth"]) == 1024


def test_persist_status_atomically_resets_recovery_for_same_retained_observation():
    http = DittoHTTP()
    writes = []

    def capture(method, url, *, headers, data=None, **kwargs):
        if method == "PUT":
            writes.append(json.loads(data))
        return http(method, url, headers=headers, data=data, **kwargs)

    writer = store(http, request=capture)
    accepted = send(writer, health="CRITICAL", faults=["LIDAR_OBSTRUCTION"],
                    recoveryState="IN_PROGRESS", recoveryStartedAt=event_at(0)["sourceTimestamp"])
    before = deepcopy(saved(http))
    twins_before = deepcopy(http.twins)
    etag = http.etag(TARGET)
    event = accepted.envelope
    assert TARGET == event["vehicleId"] == "vehicle-003"
    assert before["_ingress"]["latest"]["fingerprint"] == accepted.sha256

    status = {
        **{field: event[field] for field in (
            "schemaVersion", "vehicleId", "sessionId", "sessionGeneration", "health", "faults",
        )},
        "statusEventId": "vehicle-003-reset-1",
        "statusRevision": 1,
        "evaluationTimestamp": event_at(1)["sourceTimestamp"],
        "observationRef": {field: event[field] for field in (
            "eventId", "sequence", "frame", "sourceTimestamp",
        )},
        "recoveryState": "NONE",
        "recoveryStartedAt": None,
        "sourceSilent": event["sourceSilent"],
    }
    status_topic = f"sdv/{TARGET}/v2/status"
    raw = encode_json(status)
    status_fingerprint = fingerprint_envelope(status_topic, raw)
    validate_status_reference(status_fingerprint.envelope, {
        **{field: event[field] for field in (
            "vehicleId", "sessionId", "sessionGeneration", "health", "faults",
        )},
        "observationRef": {
            "eventId": before["lastEventId"],
            **{field: before[field] for field in ("sequence", "frame", "sourceTimestamp")},
        },
    }, source_silent=before["sourceSilent"])

    # The private status metadata names are proposed for this store boundary.
    # The contract defines the revision-keyed record and its digest fields.
    expected = deepcopy(before)
    expected.update(recoveryState="NONE", recoveryStartedAt=None)
    expected["_ingress"].update(
        statusHighWatermark=1,
        statusRecords={"1": {
            "idHash": sha256(status["statusEventId"].encode()).hexdigest(),
            "fingerprint": status_fingerprint.sha256,
        }},
    )

    writes.clear()
    http.calls.clear()
    writer.persist_status(status_topic, raw)

    put_calls = [(path, headers) for method, path, headers in http.calls if method == "PUT"]
    (path, headers), = put_calls
    assert path == PROPERTIES_PATH
    assert headers["If-Match"] == etag and "If-None-Match" not in headers
    assert writes == [expected]
    twins_before[TARGET]["features"]["v2"]["properties"] = expected
    assert http.twins == twins_before


def test_status_412_rejects_reset_after_newer_health_observation():
    http = DittoHTTP()
    competing = store(http)
    fault = {"health": "CRITICAL", "faults": ["LIDAR_OBSTRUCTION"],
             "recoveryState": "IN_PROGRESS", "recoveryStartedAt": event_at(0)["sourceTimestamp"]}
    accepted = send(competing, **fault).envelope
    original_etag = http.etag(TARGET)
    status = {
        **{field: accepted[field] for field in (
            "schemaVersion", "vehicleId", "sessionId", "sessionGeneration",
            "health", "faults", "sourceSilent",
        )},
        "statusEventId": "vehicle-003-reset-race",
        "statusRevision": 1,
        "evaluationTimestamp": event_at(1)["sourceTimestamp"],
        "observationRef": {field: accepted[field] for field in (
            "eventId", "sequence", "frame", "sourceTimestamp",
        )},
        "recoveryState": "NONE",
        "recoveryStartedAt": None,
    }
    status_topic = f"sdv/{TARGET}/v2/status"
    raw = encode_json(status)

    status_requests = []
    winner = []

    def accept_newer_observation():
        result = send(competing, 1, **fault)
        winner.append((result, deepcopy(http.twins), http.etag(TARGET)))
        # Let DittoHTTP check the stale If-Match against the new revision.

    def capture(method, url, *, headers, data=None, **kwargs):
        response = http(method, url, headers=headers, data=data, **kwargs)
        status_requests.append((method, url, dict(headers), response.status_code,
                                response.headers.get("ETag")))
        return response

    http.before_put.append(accept_newer_observation)
    with pytest.raises(EventError, match="^REFERENCE_MISMATCH$") as error:
        store(http, request=capture).persist_status(status_topic, raw)
    assert error.value.code == "REFERENCE_MISMATCH"

    (newer, committed_twins, winning_etag), = winner
    assert winning_etag != original_etag
    properties_url = f"http://ditto.invalid{PROPERTIES_PATH}"
    assert [(method, code) for method, _, _, code, _ in status_requests] == [
        ("GET", 200), ("GET", 200), ("PUT", 412), ("GET", 200), ("GET", 200),
    ]
    assert status_requests[1][1] == status_requests[2][1] == status_requests[4][1] == properties_url
    assert status_requests[1][4] == status_requests[2][2]["If-Match"] == original_etag
    assert status_requests[4][4] == winning_etag == http.etag(TARGET)
    assert http.twins == committed_twins

    current = saved(http)
    assert current["vehicleId"] == newer.envelope["vehicleId"] == "vehicle-003"
    assert current["lastEventId"] == newer.envelope["eventId"] != accepted["eventId"]
    assert current["sourceTimestamp"] == newer.envelope["sourceTimestamp"] != accepted["sourceTimestamp"]
    assert all(current[field] == newer.envelope[field] for field in (
        "health", "faults", "lidar", "recoveryState", "recoveryStartedAt", "sourceSilent",
    ))
    ledger = current["_ingress"]
    assert ledger["latest"]["fingerprint"] == newer.sha256
    assert ledger["latest"]["sequence"] == newer.envelope["sequence"] == 1
    assert ledger["latest"]["frame"] == newer.envelope["frame"]
    assert ledger["observationCount"] == 2
    assert ledger["observationIds"] == {
        sha256(event["eventId"].encode()).hexdigest(): True
        for event in (accepted, newer.envelope)
    }
    assert {"statusHighWatermark", "statusRecords"}.isdisjoint(ledger)


def test_restart_reconciles_exact_status_retry_after_newer_health_observation():
    http = DittoHTTP()
    writer = store(http)
    fault = {"health": "CRITICAL", "faults": ["LIDAR_OBSTRUCTION"],
             "recoveryState": "IN_PROGRESS"}
    initial = send(writer, **fault, recoveryStartedAt=event_at(0)["sourceTimestamp"]).envelope
    status = {
        **{field: initial[field] for field in (
            "schemaVersion", "vehicleId", "sessionId", "sessionGeneration", "health", "faults",
        )},
        "statusEventId": "vehicle-003-reset-retry",
        "statusRevision": 1,
        "evaluationTimestamp": event_at(1)["sourceTimestamp"],
        "observationRef": {field: initial[field] for field in (
            "eventId", "sequence", "frame", "sourceTimestamp",
        )},
        "recoveryState": "NONE",
        "recoveryStartedAt": None,
        "sourceSilent": True,
    }
    topic = "sdv/vehicle-003/v2/status"
    raw = encode_json(status)
    fingerprint = fingerprint_envelope(topic, raw)
    assert writer.persist_status(topic, raw) == fingerprint
    overlaid = saved(http)
    assert (overlaid["recoveryState"], overlaid["recoveryStartedAt"], overlaid["sourceSilent"]) == (
        "NONE", None, True,
    )
    assert overlaid["_ingress"]["statusHighWatermark"] == 1
    history = {"1": {"idHash": sha256(status["statusEventId"].encode()).hexdigest(),
                     "fingerprint": fingerprint.sha256}}
    assert overlaid["_ingress"]["statusRecords"] == history

    newer = send(writer, 1, **fault, recoveryStartedAt=event_at(1)["sourceTimestamp"])
    current = saved(http)
    assert {key: value for key, value in current.items() if key != "_ingress"} == {
        **{key: value for key, value in newer.envelope.items() if key != "eventId"},
        "lastEventId": newer.envelope["eventId"],
    }
    assert current["lastEventId"] != initial["eventId"]
    assert current["_ingress"]["latest"]["fingerprint"] == newer.sha256
    assert current["_ingress"]["statusHighWatermark"] == 1
    assert current["_ingress"]["statusRecords"] == history
    before = deepcopy(http.twins)
    etag = http.etag(TARGET)
    http.calls.clear()
    restarted = store(http)

    assert restarted.persist_status(topic, raw) == fingerprint
    # A higher unused revision and separate ID reach reference validation.
    uncommitted = dict(status, statusEventId="vehicle-003-uncommitted", statusRevision=2)
    with pytest.raises(EventError, match="^REFERENCE_MISMATCH$") as error:
        restarted.persist_status(topic, encode_json(uncommitted))
    assert error.value.code == "REFERENCE_MISMATCH"
    assert [(method, path) for method, path, _ in http.calls] == [
        ("GET", PROPERTIES_PATH.rsplit("/features/", 1)[0]),
        ("GET", PROPERTIES_PATH),
    ] * 2
    assert http.etag(TARGET) == etag
    assert http.twins == before


@pytest.mark.parametrize("changes", [
    pytest.param({"statusEventId": "vehicle-003-other-status"}, id="committed-revision"),
    pytest.param({"statusRevision": 2, "sourceSilent": True}, id="committed-event-id"),
])
def test_restart_rejects_durable_status_replay_conflicts(changes):
    http = DittoHTTP()
    writer = store(http)
    accepted = send(writer, health="CRITICAL", faults=["LIDAR_OBSTRUCTION"],
                    recoveryState="IN_PROGRESS",
                    recoveryStartedAt=event_at(0)["sourceTimestamp"])
    event = accepted.envelope
    assert event["vehicleId"] == TARGET == "vehicle-003"
    status = {
        **{field: event[field] for field in (
            "schemaVersion", "vehicleId", "sessionId", "sessionGeneration",
            "health", "faults", "sourceSilent",
        )},
        "statusEventId": "vehicle-003-committed-status",
        "statusRevision": 1,
        "evaluationTimestamp": event_at(1)["sourceTimestamp"],
        "observationRef": {field: event[field] for field in (
            "eventId", "sequence", "frame", "sourceTimestamp",
        )},
        "recoveryState": "NONE",
        "recoveryStartedAt": None,
    }
    topic = f"sdv/{TARGET}/v2/status"
    raw = encode_json(status)
    fingerprint = fingerprint_envelope(topic, raw)
    assert writer.persist_status(topic, raw) == fingerprint
    committed = saved(http)
    assert committed["recoveryState"] == "NONE"
    assert committed["recoveryStartedAt"] is None
    assert committed["sourceSilent"] is False
    assert committed["_ingress"]["latest"]["fingerprint"] == accepted.sha256
    assert committed["_ingress"]["statusHighWatermark"] == 1
    assert committed["_ingress"]["statusRecords"] == {
        "1": {"idHash": sha256(status["statusEventId"].encode()).hexdigest(),
              "fingerprint": fingerprint.sha256},
    }

    conflict_raw = encode_json(dict(status, **changes))
    conflict = fingerprint_envelope(topic, conflict_raw)
    assert conflict.sha256 != fingerprint.sha256
    context = {field: committed[field] for field in (
        "vehicleId", "sessionId", "sessionGeneration", "health", "faults",
    )}
    context["observationRef"] = {
        "eventId": committed["lastEventId"],
        **{field: committed[field] for field in ("sequence", "frame", "sourceTimestamp")},
    }
    validate_status_reference(conflict.envelope, context, source_silent=committed["sourceSilent"])

    twins_before = deepcopy(http.twins)
    etag = http.etag(TARGET)
    http.calls.clear()
    restarted = store(http)
    with pytest.raises(EventError, match="^EVENT_ID_CONFLICT$") as error:
        restarted.persist_status(topic, conflict_raw)
    assert error.value.code == "EVENT_ID_CONFLICT"
    assert http.twins == twins_before and http.etag(TARGET) == etag
    assert http.put_headers() == []

    assert restarted.persist_status(topic, raw) == fingerprint
    assert http.twins == twins_before and http.etag(TARGET) == etag
    assert [(method, path) for method, path, _ in http.calls] == [
        ("GET", PROPERTIES_PATH.rsplit("/features/", 1)[0]),
        ("GET", PROPERTIES_PATH),
    ] * 2


@pytest.mark.parametrize("committed", [
    pytest.param(True, id="committed-before-timeout"),
    pytest.param(False, id="uncommitted-before-timeout"),
])
def test_status_lost_response_requires_exact_durable_confirmation(committed):
    http = DittoHTTP()
    readbacks = []

    def capture(method, url, *, headers, data=None, **kwargs):
        response = http(method, url, headers=headers, data=data, **kwargs)
        if method == "GET" and url.endswith(PROPERTIES_PATH):
            readbacks.append((json.loads(response.content), response.headers["ETag"]))
        return response

    writer = store(http, request=capture)
    accepted = send(writer, health="CRITICAL", faults=["LIDAR_OBSTRUCTION"],
                    recoveryState="IN_PROGRESS",
                    recoveryStartedAt=event_at(0)["sourceTimestamp"])
    event = accepted.envelope
    status = {
        **{field: event[field] for field in (
            "schemaVersion", "vehicleId", "sessionId", "sessionGeneration", "health", "faults",
        )},
        "statusEventId": "vehicle-003-reset-lost-reply",
        "statusRevision": 1,
        "evaluationTimestamp": event_at(1)["sourceTimestamp"],
        "observationRef": {field: event[field] for field in (
            "eventId", "sequence", "frame", "sourceTimestamp",
        )},
        "recoveryState": "NONE",
        "recoveryStartedAt": None,
        "sourceSilent": True,
    }
    topic = f"sdv/{TARGET}/v2/status"
    raw = encode_json(status)
    fingerprint = fingerprint_envelope(topic, raw)
    twins_before = deepcopy(http.twins)
    prior = twins_before[TARGET]["features"]["v2"]["properties"]
    initial_etag = http.etag(TARGET)
    expected = deepcopy(prior)
    http.calls.clear()
    readbacks.clear()

    if committed:
        # The fake updates properties and revision, then raises Timeout.
        http.lose_reply = True
        assert writer.persist_status(topic, raw) == fingerprint
        expected.update(recoveryState="NONE", recoveryStartedAt=None, sourceSilent=True)
        expected["_ingress"].update(
            statusHighWatermark=1,
            statusRecords={"1": {
                "idHash": sha256(status["statusEventId"].encode()).hexdigest(),
                "fingerprint": fingerprint.sha256,
            }},
        )
        assert http.etag(TARGET) != initial_etag
    else:
        def timeout_before_commit():
            raise requests.Timeout("fixture: status PUT lost before commit")

        http.before_put.append(timeout_before_commit)
        with pytest.raises(DittoError, match="^C5_WRITE_UNRESOLVED$") as error:
            writer.persist_status(topic, raw)
        assert error.value.code == "C5_WRITE_UNRESOLVED"
        assert http.etag(TARGET) == initial_etag
        assert {"statusHighWatermark", "statusRecords"}.isdisjoint(saved(http)["_ingress"])

    thing_path = PROPERTIES_PATH.rsplit("/features/", 1)[0]
    assert [(method, path) for method, path, _ in http.calls] == [
        ("GET", thing_path), ("GET", PROPERTIES_PATH), ("PUT", PROPERTIES_PATH),
        ("GET", thing_path), ("GET", PROPERTIES_PATH),
    ]
    headers, = http.put_headers()
    assert headers["If-Match"] == initial_etag
    assert readbacks == [(prior, initial_etag), (expected, http.etag(TARGET))]
    assert saved(http)["_ingress"]["latest"]["fingerprint"] == accepted.sha256
    twins_before[TARGET]["features"]["v2"]["properties"] = expected
    assert http.twins == twins_before


@pytest.mark.parametrize("changes", [
    pytest.param({"sessionId": "unregistered-session"}, id="unauthorized-session"),
    pytest.param({"sessionGeneration": 2}, id="unauthorized-generation"),
])
def test_status_rejects_unauthorized_active_session_fields(changes):
    http = DittoHTTP()
    writer = store(http)
    accepted = send(writer, health="CRITICAL", faults=["LIDAR_OBSTRUCTION"],
                    recoveryState="IN_PROGRESS",
                    recoveryStartedAt=event_at(0)["sourceTimestamp"])
    event = accepted.envelope
    assert event["vehicleId"] == TARGET == "vehicle-003"
    props = saved(http)
    assert props["_ingress"]["sessionId"] == event["sessionId"] == "session-1"
    assert props["_ingress"]["sessionGeneration"] == event["sessionGeneration"] == 1
    status = {
        **{field: event[field] for field in (
            "schemaVersion", "vehicleId", "sessionId", "sessionGeneration",
            "health", "faults", "sourceSilent",
        )},
        "statusEventId": "vehicle-003-reset-auth",
        "statusRevision": 1,
        "evaluationTimestamp": event_at(1)["sourceTimestamp"],
        "observationRef": {
            "eventId": props["lastEventId"],
            **{field: props[field] for field in ("sequence", "frame", "sourceTimestamp")},
        },
        "recoveryState": "NONE",
        "recoveryStartedAt": None,
    }
    topic = f"sdv/{TARGET}/v2/status"
    rejected_raw = encode_json(dict(status, **changes))
    fingerprint_envelope(topic, rejected_raw)
    before = deepcopy(http.twins)
    etag = http.etag(TARGET)
    http.calls.clear()

    with pytest.raises(EventError, match="^UNREGISTERED_SESSION$") as error:
        writer.persist_status(topic, rejected_raw)
    assert error.value.code == "UNREGISTERED_SESSION"
    assert http.put_headers() == []
    assert all(method == "GET" for method, _, _ in http.calls)
    assert http.twins == before
    assert http.etag(TARGET) == etag

    http.calls.clear()
    raw = encode_json(status)
    fingerprint = fingerprint_envelope(topic, raw)
    assert writer.persist_status(topic, raw) == fingerprint
    assert [(path, headers["If-Match"]) for method, path, headers in http.calls
            if method == "PUT"] == [(PROPERTIES_PATH, etag)]
    expected = before[TARGET]["features"]["v2"]["properties"]
    expected.update(recoveryState="NONE", recoveryStartedAt=None)
    expected["_ingress"].update(
        statusHighWatermark=1,
        statusRecords={"1": {
            "idHash": sha256(status["statusEventId"].encode()).hexdigest(),
            "fingerprint": fingerprint.sha256,
        }},
    )
    assert http.twins == before
    assert http.etag(TARGET) != etag


def test_status_history_rejects_oversized_write_but_allows_exact_retry():
    http = DittoHTTP()
    writer = store(http)
    fault = {"health": "CRITICAL", "faults": ["LIDAR_OBSTRUCTION"],
             "recoveryState": "IN_PROGRESS"}
    initial = send(writer, **fault, recoveryStartedAt=event_at(0)["sourceTimestamp"]).envelope
    status = {
        **{field: initial[field] for field in (
            "schemaVersion", "vehicleId", "sessionId", "sessionGeneration", "health", "faults",
        )},
        "statusEventId": "vehicle-003-committed-reset",
        "statusRevision": 1,
        "evaluationTimestamp": event_at(1)["sourceTimestamp"],
        "observationRef": {field: initial[field] for field in (
            "eventId", "sequence", "frame", "sourceTimestamp",
        )},
        "recoveryState": "NONE",
        "recoveryStartedAt": None,
        "sourceSilent": False,
    }
    topic = f"sdv/{TARGET}/v2/status"
    raw = encode_json(status)
    exact = writer.persist_status(topic, raw)
    newer = send(writer, 1, **fault, recoveryStartedAt=event_at(1)["sourceTimestamp"])
    props = saved(http)
    records = props["_ingress"]["statusRecords"]
    # Seed prior valid records without thousands of HTTP writes. Keep the real
    # first record so the retry control exercises an actually committed status.
    for revision in range(2, 6001):
        records[str(revision)] = {
            "idHash": sha256(f"earlier-status-id-{revision}".encode()).hexdigest(),
            "fingerprint": sha256(f"earlier-status-payload-{revision}".encode()).hexdigest(),
        }
    props["_ingress"]["statusHighWatermark"] = 6000
    assert props["_ingress"]["latest"]["fingerprint"] == newer.sha256

    limit = 1024 * 1024
    thing = http.twins[TARGET]
    thing["attributes"]["fixtureSizePadding"] = ""
    padding = limit - 96 - len(http.response(200, thing).content)
    assert padding > 0
    thing["attributes"]["fixtureSizePadding"] = "x" * padding
    before_bytes = len(http.response(200, thing).content)
    assert before_bytes == limit - 96

    new_status = dict(status, statusEventId="vehicle-003-next-reset",
                      statusRevision=6001, evaluationTimestamp=event_at(2)["sourceTimestamp"],
                      observationRef={field: newer.envelope[field] for field in (
                          "eventId", "sequence", "frame", "sourceTimestamp",
                      )})
    new_raw = encode_json(new_status)
    candidate = fingerprint_envelope(topic, new_raw)
    validate_status_reference(candidate.envelope, {
        **{field: props[field] for field in (
            "vehicleId", "sessionId", "sessionGeneration", "health", "faults",
        )},
        "observationRef": {
            "eventId": props["lastEventId"],
            **{field: props[field] for field in ("sequence", "frame", "sourceTimestamp")},
        },
    }, source_silent=props["sourceSilent"])

    prospective = deepcopy(thing)
    projected = prospective["features"]["v2"]["properties"]
    projected.update(recoveryState="NONE", recoveryStartedAt=None)
    projected["_ingress"]["statusHighWatermark"] = 6001
    projected["_ingress"]["statusRecords"]["6001"] = {
        "idHash": sha256(new_status["statusEventId"].encode()).hexdigest(),
        "fingerprint": candidate.sha256,
    }
    assert len(http.response(200, prospective).content) > limit

    before = deepcopy(http.twins)
    etag = http.etag(TARGET)
    http.calls.clear()
    assert store(http).persist_status(topic, raw) == exact
    assert http.put_headers() == []
    assert http.twins == before and http.etag(TARGET) == etag

    rejection = None
    try:
        store(http).persist_status(topic, new_raw)
    except WatermarkError as error:
        rejection = error
    actual_bytes = len(http.response(200, http.twins[TARGET]).content)
    assert http.put_headers() == [], (
        f"Unexpected PUT: Thing grew from {before_bytes} to {actual_bytes} bytes "
        f"against a {limit}-byte read limit"
    )
    assert rejection is not None and rejection.args == ("C5_REPLAY_CAPACITY",)
    assert http.twins == before and http.etag(TARGET) == etag
    assert store(http).persist_status(topic, raw) == exact
    assert http.put_headers() == []
    assert http.twins == before and http.etag(TARGET) == etag


def test_status_history_rejects_indented_thing_overflow_before_put():
    class IndentedDittoHTTP(DittoHTTP):
        @staticmethod
        def response(status, value=None, headers=None):
            response = DittoHTTP.response(status, value, headers)
            response.content = json.dumps(value, indent=2).encode("utf-8")
            return response

    http = IndentedDittoHTTP()
    writer = store(http)
    fault = {"health": "CRITICAL", "faults": ["LIDAR_OBSTRUCTION"],
             "recoveryState": "IN_PROGRESS"}
    accepted = send(writer, **fault, recoveryStartedAt=event_at(0)["sourceTimestamp"]).envelope

    def reference(event):
        return {key: event[key] for key in ("eventId", "sequence", "frame", "sourceTimestamp")}

    topic = f"sdv/{TARGET}/v2/status"
    status = {
        **{key: accepted[key] for key in (
            "schemaVersion", "vehicleId", "sessionId", "sessionGeneration", "health", "faults",
        )},
        "statusEventId": "vehicle-003-indented-reset-1",
        "statusRevision": 1,
        "evaluationTimestamp": event_at(1)["sourceTimestamp"],
        "observationRef": reference(accepted),
        "recoveryState": "NONE",
        "recoveryStartedAt": None,
        "sourceSilent": False,
    }
    exact_raw = encode_json(status)
    exact = writer.persist_status(topic, exact_raw)
    newer = send(writer, 1, **fault, recoveryStartedAt=event_at(1)["sourceTimestamp"])
    candidate = dict(status, statusEventId="vehicle-003-indented-reset-2", statusRevision=2,
                     evaluationTimestamp=event_at(2)["sourceTimestamp"],
                     observationRef=reference(newer.envelope))
    candidate_raw = encode_json(candidate)
    fingerprint = fingerprint_envelope(topic, candidate_raw)
    validate_status_reference(fingerprint.envelope, {
        **{key: newer.envelope[key] for key in (
            "vehicleId", "sessionId", "sessionGeneration", "health", "faults",
        )},
        "observationRef": reference(newer.envelope),
    }, source_silent=saved(http)["sourceSilent"])

    limit = 1024 * 1024
    thing = http.twins[TARGET]
    thing["attributes"]["fixtureSizePadding"] = ""
    proposed = deepcopy(thing)
    props = proposed["features"]["v2"]["properties"]
    props.update(recoveryState="NONE", recoveryStartedAt=None)
    ledger = props["_ingress"]
    ledger["statusHighWatermark"] = 2
    ledger["statusRecords"]["2"] = {
        "idHash": sha256(candidate["statusEventId"].encode()).hexdigest(),
        "fingerprint": fingerprint.sha256,
    }
    padding = limit + 1 - len(http.response(200, proposed).content)
    assert padding > 0
    thing["attributes"]["fixtureSizePadding"] = "x" * padding
    proposed["attributes"]["fixtureSizePadding"] = "x" * padding
    before_bytes = len(http.response(200, thing).content)
    proposed_bytes = len(http.response(200, proposed).content)
    assert before_bytes < limit and proposed_bytes == limit + 1

    before = deepcopy(http.twins)
    etag = http.etag(TARGET)
    http.calls.clear()
    assert store(http).persist_status(topic, exact_raw) == exact
    assert http.put_headers() == []
    assert http.twins == before and http.etag(TARGET) == etag

    rejection = None
    try:
        store(http).persist_status(topic, candidate_raw)
    except WatermarkError as error:
        rejection = error
    after_bytes = len(http.response(200, http.twins[TARGET]).content)
    assert http.put_headers() == [], (
        f"Unexpected PUT: indented Thing grew from {before_bytes} to {after_bytes} bytes "
        f"against a {limit}-byte read limit"
    )
    assert rejection is not None and rejection.args == ("C5_REPLAY_CAPACITY",)
    assert http.twins == before and http.etag(TARGET) == etag
    assert store(http).persist_status(topic, exact_raw) == exact
    assert http.put_headers() == []
    assert http.twins == before and http.etag(TARGET) == etag


def test_claimed_rollover_reconciles_committed_fence_after_lost_response():
    from pathlib import Path
    from unittest.mock import Mock

    class SimulatedProcessExit(BaseException):
        pass

    fixture_path = Path(__file__).parent / "fixtures/v2/rollover/authorization.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    sessions = fixture["journal"]["sessions"]
    # Adapt the fixture to DittoHTTP's empty target feature and its own session.
    decision = dict(fixture["authorization"], vehicleId=TARGET, predecessor=sessions[TARGET])
    successor = decision["successor"]
    request_id = decision["requestId"]
    authorization_id = decision["authorizationId"]
    initial_sessions = {vehicle: session["sessionId"] for vehicle, session in sessions.items()}

    http = DittoHTTP()
    writer = store(http, initial_sessions=initial_sessions)
    event = event_at(0, sessionId=sessions[TARGET]["sessionId"])
    health_wire = encode_json(event)
    accepted = writer.persist_health(TOPIC, health_wire)
    status = {
        **{key: event[key] for key in ("schemaVersion", "vehicleId", "sessionId", "sessionGeneration",
                                       "health", "faults")},
        "statusEventId": "predecessor-reset",
        "statusRevision": 1,
        "evaluationTimestamp": event["sourceTimestamp"],
        "observationRef": {key: event[key] for key in ("eventId", "sequence", "frame", "sourceTimestamp")},
        "recoveryState": "NONE",
        "recoveryStartedAt": None,
        "sourceSilent": True,
    }
    writer.persist_status(f"sdv/{TARGET}/v2/status", encode_json(status))
    before = deepcopy(http.twins)
    properties = deepcopy(saved(http))
    etag = http.etag(TARGET)
    puts_before = len(http.put_headers())
    assert properties["_ingress"]["statusHighWatermark"] == 1

    readbacks = []
    backend_state = "AUTHORIZED"

    def get(vehicle, request):
        assert (vehicle, request) == (TARGET, request_id)
        return deepcopy(dict(decision, state=backend_state))

    def claim(vehicle, request, authorization):
        nonlocal backend_state
        assert (vehicle, request, authorization) == (TARGET, request_id, authorization_id)
        backend_state = "CLAIMED"
        return get(vehicle, request)

    def confirm(vehicle, request, authorization, activated_successor):
        nonlocal backend_state
        assert (vehicle, request, authorization, activated_successor) == (
            TARGET, request_id, authorization_id, successor,
        )
        assert backend_state == "CLAIMED"
        assert readbacks, "confirmation preceded authoritative Ditto readback"
        fence = readbacks[-1]["_ingress"]
        assert fence["transitionId"] == authorization_id
        assert fence["pendingSuccessor"] is True
        assert {key: fence[key] for key in successor} == successor
        backend_state = "ACTIVATED"
        return get(vehicle, request)

    backend = Mock(**{"get.side_effect": get, "claim.side_effect": claim,
                      "confirm.side_effect": confirm})

    def lose_fence_response(method, url, **kwargs):
        if method != "PUT":
            return http(method, url, **kwargs)
        assert backend_state == "CLAIMED"
        assert url.endswith(PROPERTIES_PATH)
        assert kwargs["headers"]["If-Match"] == etag
        http.lose_reply = True
        try:
            http(method, url, **kwargs)
        except requests.Timeout as error:
            # Model process exit before it can reconcile the lost response.
            raise SimulatedProcessExit from error
        finally:
            http.lose_reply = False
        pytest.fail("expected the conditional PUT to commit and lose its response")

    writer = store(http, initial_sessions=initial_sessions, request=lose_fence_response)
    with pytest.raises(SimulatedProcessExit):
        writer.apply_rollover(TARGET, request_id, authorization=backend)
    assert backend_state == "CLAIMED"
    backend.confirm.assert_not_called()
    assert len(http.put_headers()) == puts_before + 1
    assert http.etag(TARGET) != etag

    def read_after_restart(method, url, **kwargs):
        response = http(method, url, **kwargs)
        if method == "GET" and url.endswith(PROPERTIES_PATH) and response.status_code == 200:
            readbacks.append(json.loads(response.content))
        return response

    restarted = store(http, initial_sessions=initial_sessions, request=read_after_restart)
    restarted.apply_rollover(TARGET, request_id, authorization=backend)
    backend.confirm.assert_called_once_with(TARGET, request_id, authorization_id, successor)
    assert backend_state == "ACTIVATED"

    after = saved(http)
    fence = after["_ingress"]
    assert {key: value for key, value in after.items() if key != "_ingress"} == {
        key: value for key, value in properties.items() if key != "_ingress"
    }
    assert fence["vehicleId"] == TARGET
    assert {key: fence[key] for key in successor} == successor
    assert fence["transitionId"] == authorization_id and fence["pendingSuccessor"] is True
    assert fence["latest"] == properties["_ingress"]["latest"]
    assert fence["latest"]["fingerprint"] == accepted.sha256
    assert (fence["observationCount"], fence["observationIds"]) == (0, {})
    assert fence.get("statusHighWatermark", 0) == 0 and fence.get("statusRecords", {}) == {}
    for vehicle, twin in before.items():
        if vehicle != TARGET:
            assert http.twins[vehicle] == twin

    with pytest.raises(EventError, match="^OUT_OF_ORDER$"):
        restarted.persist_health(TOPIC, health_wire)
    assert saved(http) == readbacks[-1]
    assert len(http.put_headers()) == puts_before + 1


def test_claimed_rollover_reconciles_412_after_concurrent_predecessor_write():
    from pathlib import Path
    from unittest.mock import Mock

    fixture_path = Path(__file__).parent / "fixtures/v2/rollover/authorization.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    sessions = fixture["journal"]["sessions"]
    predecessor = sessions[TARGET]
    decision = dict(fixture["authorization"], vehicleId=TARGET, predecessor=predecessor)
    successor = decision["successor"]
    request_id, authorization_id = decision["requestId"], decision["authorizationId"]
    initial_sessions = {vehicle: session["sessionId"] for vehicle, session in sessions.items()}
    http = DittoHTTP()
    concurrent = store(http, initial_sessions=initial_sessions)
    concurrent.persist_health(TOPIC, encode_json(event_at(0, **predecessor)))
    initial_etag = http.etag(TARGET)
    newer = event_at(1, **predecessor)
    newer_wire = encode_json(newer)
    original_twins = deepcopy(http.twins)
    timeline = []
    attempts = []
    readbacks = []
    backend = Mock()
    backend.get.return_value = dict(decision, state="AUTHORIZED")

    def claim(vehicle, request, authorization):
        assert (vehicle, request, authorization) == (TARGET, request_id, authorization_id)
        timeline.append("claim")
        backend.get.return_value = dict(decision, state="CLAIMED")
        return backend.get.return_value

    def confirm(vehicle, request, authorization, confirmed_successor):
        assert (vehicle, request, authorization, confirmed_successor) == (
            TARGET, request_id, authorization_id, successor,
        )
        assert [(etag, status) for etag, status in attempts] == [
            (initial_etag, 412), (newer_etag, 204),
        ]
        assert readbacks[-1] == saved(http)
        fence = readbacks[-1]["_ingress"]
        assert fence["transitionId"] == authorization_id and fence["pendingSuccessor"] is True
        assert {key: fence[key] for key in successor} == successor
        timeline.append("confirm")
        backend.get.return_value = dict(decision, state="ACTIVATED")
        return backend.get.return_value

    backend.claim.side_effect = claim
    backend.confirm.side_effect = confirm
    newer_etag = None
    newer_accepted = None
    newer_properties = None

    def race(method, url, **kwargs):
        nonlocal newer_etag, newer_accepted, newer_properties
        if method == "PUT":
            assert url.endswith(PROPERTIES_PATH)
            backend.claim.assert_called_once_with(TARGET, request_id, authorization_id)
            backend.confirm.assert_not_called()
            if not attempts:
                assert kwargs["headers"]["If-Match"] == initial_etag
                newer_accepted = concurrent.persist_health(TOPIC, newer_wire)
                newer_etag = http.etag(TARGET)
                newer_properties = deepcopy(saved(http))
                assert newer_etag != initial_etag
                assert newer_properties["_ingress"]["transitionId"] is None
                timeline.append("predecessor committed")
            else:
                assert attempts == [(initial_etag, 412)]
                assert readbacks[-1] == newer_properties
                assert kwargs["headers"]["If-Match"] == newer_etag
            response = http(method, url, **kwargs)
            attempts.append((kwargs["headers"]["If-Match"], response.status_code))
            timeline.append(response.status_code)
            if response.status_code == 412:
                assert saved(http) == newer_properties
            return response
        response = http(method, url, **kwargs)
        if method == "GET" and url.endswith(PROPERTIES_PATH) and response.status_code == 200:
            readbacks.append(json.loads(response.content))
            if attempts:
                timeline.append("fence readback" if readbacks[-1]["_ingress"]["pendingSuccessor"]
                                else "predecessor readback")
        return response

    writer = store(http, initial_sessions=initial_sessions, request=race)
    writer.apply_rollover(TARGET, request_id, authorization=backend)
    assert timeline == [
        "claim", "predecessor committed", 412, "predecessor readback", 204,
        "fence readback", "confirm", "fence readback",
    ]
    backend.confirm.assert_called_once_with(TARGET, request_id, authorization_id, successor)
    assert len(http.put_headers()) == 4  # Initial health, racing health, stale PUT, fence PUT.

    fenced = deepcopy(saved(http))
    ledger = fenced["_ingress"]
    assert {key: value for key, value in fenced.items() if key != "_ingress"} == {
        key: value for key, value in newer_properties.items() if key != "_ingress"
    }
    assert fenced["lastEventId"] == newer["eventId"]
    assert fenced["sourceTimestamp"] == newer["sourceTimestamp"]
    assert ledger["latest"] == newer_properties["_ingress"]["latest"]
    assert ledger["latest"]["fingerprint"] == newer_accepted.sha256
    assert (ledger["observationCount"], ledger["observationIds"]) == (0, {})
    assert ledger.get("statusHighWatermark", 0) == 0 and ledger.get("statusRecords", {}) == {}

    with pytest.raises(EventError, match="^OUT_OF_ORDER$"):
        writer.persist_health(TOPIC, newer_wire)
    with pytest.raises(EventError, match="^OUT_OF_ORDER$"):
        writer.persist_health(TOPIC, encode_json(dict(event_at(1, **successor), sequence=0)))
    assert saved(http) == fenced
    assert len(http.put_headers()) == 4

    fresh = dict(event_at(2, **successor), sequence=0)
    # Use ordinary transport after verifying both rejected attempts made no writes.
    resumed = store(http, initial_sessions=initial_sessions)
    resumed.apply_rollover(TARGET, request_id, authorization=backend)
    resumed.persist_health(TOPIC, encode_json(fresh))
    assert saved(http)["lastEventId"] == fresh["eventId"]
    assert saved(http)["_ingress"]["pendingSuccessor"] is False
    assert len(http.put_headers()) == 5
    backend.confirm.assert_called_once()
    assert all(http.twins[vehicle] == twin for vehicle, twin in original_twins.items() if vehicle != TARGET)


def test_claimed_rollover_reconciles_lost_response_before_fence_commit():
    from pathlib import Path
    from unittest.mock import Mock

    fixture_path = Path(__file__).parent / "fixtures/v2/rollover/authorization.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    sessions = fixture["journal"]["sessions"]
    predecessor = sessions[TARGET]
    decision = dict(fixture["authorization"], vehicleId=TARGET,
                    predecessor=predecessor, state="CLAIMED")
    successor = decision["successor"]
    request_id = decision["requestId"]
    transition_id = decision["authorizationId"]
    initial_sessions = {vehicle: session["sessionId"] for vehicle, session in sessions.items()}

    http = DittoHTTP()
    observer = store(http, initial_sessions=initial_sessions)
    old_wire = encode_json(event_at(0, **predecessor))
    new_wire = encode_json(event_at(1, **successor))
    accepted = observer.persist_health(TOPIC, old_wire)
    before = deepcopy(http.twins)
    properties = deepcopy(saved(http))
    etag = http.etag(TARGET)
    revision = http.revisions[TARGET]
    puts_before = len(http.put_headers())
    timeline, candidates, readbacks = [], [], []
    backend = Mock()
    backend.get.return_value = deepcopy(decision)

    def timeout_before_commit():
        assert http.twins == before and http.etag(TARGET) == etag
        assert http.revisions[TARGET] == revision
        timeline.append("timeout before commit")
        raise requests.Timeout("fixture: fence request lost before mutation")

    http.before_put.append(timeout_before_commit)

    def request(method, url, **kwargs):
        if method == "PUT":
            assert url.endswith(PROPERTIES_PATH)
            assert kwargs["headers"]["If-Match"] == etag
            backend.confirm.assert_not_called()
            candidate = json.loads(kwargs["data"])
            candidates.append(candidate)
            fence = candidate["_ingress"]
            assert fence["transitionId"] == transition_id
            assert fence["rollover"]["requestId"] == request_id
            assert {key: fence[key] for key in successor} == successor
            if len(candidates) == 2:
                assert timeline == ["timeout before commit", "predecessor readback"]
                assert readbacks[-1] == properties
                assert http.twins == before and http.revisions[TARGET] == revision
                assert observer.persist_health(TOPIC, old_wire) == accepted
                with pytest.raises(EventError, match="^UNREGISTERED_SESSION$"):
                    observer.persist_health(TOPIC, new_wire)
                assert len(http.put_headers()) == puts_before + 1
            response = http(method, url, **kwargs)
            timeline.append(response.status_code)
            return response
        response = http(method, url, **kwargs)
        if method == "GET" and url.endswith(PROPERTIES_PATH) and response.status_code == 200:
            readbacks.append(json.loads(response.content))
            if candidates:
                timeline.append("fence readback" if readbacks[-1]["_ingress"]["pendingSuccessor"]
                                else "predecessor readback")
        return response

    def confirm(vehicle, request_id_arg, authorization_id_arg, activated_successor):
        assert (vehicle, request_id_arg, authorization_id_arg, activated_successor) == (
            TARGET, request_id, transition_id, successor,
        )
        assert timeline == ["timeout before commit", "predecessor readback", 204, "fence readback"]
        assert readbacks[-1] == saved(http) == candidates[-1]
        assert http.revisions[TARGET] == revision + 1
        with pytest.raises(DittoError, match="^C5_ROLLOVER_ACTIVATION_PENDING$"):
            writer.persist_health(TOPIC, new_wire)
        timeline.append("confirm")
        return dict(decision, state="ACTIVATED")

    backend.confirm.side_effect = confirm
    writer = store(http, initial_sessions=initial_sessions, request=request)
    assert writer.apply_rollover(TARGET, request_id, authorization=backend)["state"] == "ACTIVATED"
    backend.get.assert_called_once_with(TARGET, request_id)
    backend.claim.assert_not_called()  # The reservation was already durable.
    backend.confirm.assert_called_once_with(TARGET, request_id, transition_id, successor)
    assert len(candidates) == 2 and candidates[0] == candidates[1]

    final = saved(http)
    fence = final["_ingress"]
    assert {key: value for key, value in final.items() if key != "_ingress"} == {
        key: value for key, value in properties.items() if key != "_ingress"
    }
    assert (final["lastEventId"], final["sourceTimestamp"]) == (
        accepted.envelope["eventId"], accepted.envelope["sourceTimestamp"],
    )
    assert fence["latest"]["fingerprint"] == accepted.sha256
    assert (fence["observationCount"], fence["observationIds"]) == (0, {})
    assert fence.get("statusHighWatermark", 0) == 0 and fence.get("statusRecords", {}) == {}
    with pytest.raises(EventError, match="^OUT_OF_ORDER$"):
        writer.persist_health(TOPIC, old_wire)
    assert len(http.put_headers()) == puts_before + 2
    assert http.revisions[TARGET] == revision + 1
    assert all(http.twins[vehicle] == twin for vehicle, twin in before.items() if vehicle != TARGET)


def test_claimed_rollover_rejects_conflicting_successor_after_committed_fence():
    from pathlib import Path
    from unittest.mock import Mock

    fixture_path = Path(__file__).parent / "fixtures/v2/rollover/authorization.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    sessions = fixture["journal"]["sessions"]
    predecessor = sessions[TARGET]
    claimed = dict(fixture["authorization"], vehicleId=TARGET, predecessor=predecessor, state="CLAIMED")
    successor = claimed["successor"]
    request_id, authorization_id = claimed["requestId"], claimed["authorizationId"]
    initial_sessions = {vehicle: session["sessionId"] for vehicle, session in sessions.items()}
    http = DittoHTTP()
    unrelated = {vehicle: deepcopy(twin) for vehicle, twin in http.twins.items() if vehicle != TARGET}
    writer = store(http, initial_sessions=initial_sessions)
    predecessor_wire = encode_json(event_at(0, **predecessor))
    accepted = writer.persist_health(TOPIC, predecessor_wire)
    predecessor_properties = deepcopy(saved(http))
    legitimate = Mock()
    legitimate.get.return_value = claimed
    activated = dict(claimed, state="ACTIVATED")
    legitimate.confirm.return_value = activated

    assert writer.apply_rollover(TARGET, request_id, authorization=legitimate) == activated
    legitimate.confirm.assert_called_once_with(TARGET, request_id, authorization_id, successor)
    legitimate.get.return_value = activated
    assert len(http.put_headers()) == 2
    fenced = deepcopy(saved(http))
    ledger = fenced["_ingress"]
    assert ledger["transitionId"] == authorization_id
    assert ledger["rollover"] == {"requestId": request_id, "predecessor": predecessor}
    assert {key: ledger[key] for key in successor} == successor
    assert ledger["pendingSuccessor"] is True
    assert {key: value for key, value in fenced.items() if key != "_ingress"} == {
        key: value for key, value in predecessor_properties.items() if key != "_ingress"
    }
    assert ledger["latest"] == predecessor_properties["_ingress"]["latest"]
    assert ledger["latest"]["fingerprint"] == accepted.sha256

    # Inject an inconsistent GET reply for the same reservation. The real
    # backend is not expected to issue a second claim for this predecessor.
    conflicting = Mock()
    conflicting.get.return_value = dict(
        claimed, successor=dict(successor, sessionId="30000000-0000-4000-8000-000000000002"),
    )

    def assert_conflict_preserves_state():
        twins = deepcopy(http.twins)
        revisions = http.revisions.copy()
        puts = len(http.put_headers())
        calls_before = len(http.calls)
        restarted = store(http, initial_sessions=initial_sessions)
        with pytest.raises(DittoError, match="^C5_ROLLOVER_UNVERIFIED$"):
            restarted.apply_rollover(TARGET, request_id, authorization=conflicting)
        assert any(method == "GET" and path == PROPERTIES_PATH
                   for method, path, _ in http.calls[calls_before:])
        conflicting.get.assert_called_with(TARGET, request_id)
        conflicting.claim.assert_not_called()
        conflicting.confirm.assert_not_called()
        with pytest.raises(EventError, match="^OUT_OF_ORDER$"):
            restarted.persist_health(TOPIC, predecessor_wire)
        assert restarted.apply_rollover(TARGET, request_id, authorization=legitimate) == activated
        legitimate.confirm.assert_called_once()
        assert len(http.put_headers()) == puts
        assert http.twins == twins
        assert http.revisions == revisions

    assert_conflict_preserves_state()

    # Repeat after the successor has populated both ledgers, so resetting
    # the existing replay history or watermark would be observable.
    event = dict(event_at(1, **successor), sequence=0)
    writer.persist_health(TOPIC, encode_json(event))
    status = {
        **{key: event[key] for key in ("schemaVersion", "vehicleId", "sessionId", "sessionGeneration",
                                       "health", "faults")},
        "statusEventId": "successor-reset",
        "statusRevision": 1,
        "evaluationTimestamp": event["sourceTimestamp"],
        "observationRef": {key: event[key] for key in ("eventId", "sequence", "frame", "sourceTimestamp")},
        "recoveryState": "NONE",
        "recoveryStartedAt": None,
        "sourceSilent": True,
    }
    writer.persist_status(f"sdv/{TARGET}/v2/status", encode_json(status))
    active = saved(http)["_ingress"]
    assert active["transitionId"] == authorization_id
    assert active["pendingSuccessor"] is False
    assert active["observationCount"] == 1 and active["observationIds"]
    assert active["statusHighWatermark"] == 1 and set(active["statusRecords"]) == {"1"}
    assert_conflict_preserves_state()
    assert all(http.twins[vehicle] == twin for vehicle, twin in unrelated.items())


def test_claimed_rollover_preserves_fence_when_backend_confirmation_times_out():
    from pathlib import Path
    from unittest.mock import Mock, call

    fixture_path = Path(__file__).parent / "fixtures/v2/rollover/authorization.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    sessions = fixture["journal"]["sessions"]
    predecessor = sessions[TARGET]
    claimed = dict(fixture["authorization"], vehicleId=TARGET, predecessor=predecessor, state="CLAIMED")
    activated = dict(claimed, state="ACTIVATED")
    successor = claimed["successor"]
    request_id, authorization_id = claimed["requestId"], claimed["authorizationId"]
    initial_sessions = {vehicle: session["sessionId"] for vehicle, session in sessions.items()}
    http = DittoHTTP()
    before = deepcopy(http.twins)
    old_wire = encode_json(event_at(0, **predecessor))
    next_wire = encode_json(dict(event_at(1, **successor), sequence=0))
    readbacks = []

    def request(method, url, **kwargs):
        response = http(method, url, **kwargs)
        if method == "GET" and url.endswith(PROPERTIES_PATH) and response.status_code == 200:
            readbacks.append((response.headers["ETag"], json.loads(response.content)))
        return response

    writer = store(http, initial_sessions=initial_sessions, request=request)
    accepted = writer.persist_health(TOPIC, old_wire)
    properties = deepcopy(saved(http))
    initial_etag = http.etag(TARGET)
    backend = Mock()
    decision = claimed
    backend_reads = []

    def get(vehicle, request):
        assert (vehicle, request) == (TARGET, request_id)
        backend_reads.append(decision["state"])
        return deepcopy(decision)

    def confirm(vehicle, request, authorization, confirmed_successor):
        nonlocal decision
        assert (vehicle, request, authorization, confirmed_successor) == (
            TARGET, request_id, authorization_id, successor,
        )
        assert len(readbacks) > readbacks_before_attempt
        etag, persisted = readbacks[-1]
        assert etag == http.etag(TARGET) != initial_etag
        assert persisted == saved(http)
        fence = persisted["_ingress"]
        assert fence["transitionId"] == authorization_id
        assert fence["rollover"] == {"requestId": request_id, "predecessor": predecessor}
        assert {key: fence[key] for key in successor} == successor
        assert fence["pendingSuccessor"] is True
        assert decision == claimed
        # The first confirmation never commits. The identical retry commits,
        # but its response is lost too. Only GET disambiguates the outcomes.
        if backend.confirm.call_count == 2:
            decision = activated
        raise requests.Timeout("backend confirmation response unavailable")

    backend.get.side_effect = get
    backend.confirm.side_effect = confirm

    def assert_traffic_blocked(adapter):
        with pytest.raises(EventError, match="^OUT_OF_ORDER$"):
            adapter.persist_health(TOPIC, old_wire)
        with pytest.raises(DittoError, match="^C5_ROLLOVER_ACTIVATION_PENDING$"):
            adapter.persist_health(TOPIC, next_wire)

    readbacks_before_attempt = len(readbacks)
    with pytest.raises(requests.Timeout, match="backend confirmation response unavailable"):
        writer.apply_rollover(TARGET, request_id, authorization=backend)
    assert decision == claimed
    fenced = deepcopy(saved(http))
    etag = http.etag(TARGET)
    fence = fenced["_ingress"]
    assert {key: value for key, value in fenced.items() if key != "_ingress"} == {
        key: value for key, value in properties.items() if key != "_ingress"
    }
    assert fence["latest"] == properties["_ingress"]["latest"]
    assert fence["latest"]["fingerprint"] == accepted.sha256
    assert (fence["observationCount"], fence["observationIds"]) == (0, {})
    assert (fence.get("statusHighWatermark", 0), fence.get("statusRecords", {})) == (0, {})
    assert_traffic_blocked(writer)

    restarted = store(http, initial_sessions=initial_sessions, request=request)
    assert_traffic_blocked(restarted)
    readbacks_before_attempt = len(readbacks)
    with pytest.raises(requests.Timeout, match="backend confirmation response unavailable"):
        restarted.apply_rollover(TARGET, request_id, authorization=backend)
    assert decision == activated
    assert_traffic_blocked(restarted)

    resumed = store(http, initial_sessions=initial_sessions, request=request)
    assert_traffic_blocked(resumed)
    readbacks_before_attempt = len(readbacks)
    assert resumed.apply_rollover(TARGET, request_id, authorization=backend) == activated
    assert backend_reads == ["CLAIMED", "CLAIMED", "ACTIVATED"]
    assert readbacks[readbacks_before_attempt:] == [(etag, fenced)]
    assert backend.confirm.call_args_list == [call(TARGET, request_id, authorization_id, successor)] * 2
    backend.claim.assert_not_called()
    assert len(http.put_headers()) == 2  # Initial health and one fence.
    assert saved(http) == fenced and http.etag(TARGET) == etag
    with pytest.raises(EventError, match="^OUT_OF_ORDER$"):
        resumed.persist_health(TOPIC, old_wire)
    assert resumed.persist_health(TOPIC, next_wire) == fingerprint_envelope(TOPIC, next_wire)
    assert len(http.put_headers()) == 3  # Only successor health adds a PUT.
    assert all(http.twins[vehicle] == twin for vehicle, twin in before.items() if vehicle != TARGET)


def test_claimed_rollover_rejects_backend_activated_without_matching_ditto_fence():
    from pathlib import Path
    from unittest.mock import Mock

    fixture_path = Path(__file__).parent / "fixtures/v2/rollover/authorization.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    sessions = fixture["journal"]["sessions"]
    claimed = dict(fixture["authorization"], vehicleId=TARGET, predecessor=sessions[TARGET], state="CLAIMED")
    activated = dict(claimed, state="ACTIVATED")
    successor = claimed["successor"]
    request_id, authorization_id = claimed["requestId"], claimed["authorizationId"]
    initial_sessions = {vehicle: session["sessionId"] for vehicle, session in sessions.items()}
    http = DittoHTTP()
    writer = store(http, initial_sessions=initial_sessions)
    writer.persist_health(TOPIC, encode_json(event_at(0, **claimed["predecessor"])))
    original_backend = Mock()
    original_backend.get.return_value = claimed
    original_backend.confirm.return_value = activated
    assert writer.apply_rollover(TARGET, request_id, authorization=original_backend) == activated

    # Populate the successor ledger so both traffic paths could succeed if
    # the restarted adapter wrongly trusted ACTIVATED without the exact fence.
    event = dict(event_at(1, **successor), sequence=0)
    wire = encode_json(event)
    accepted = writer.persist_health(TOPIC, wire)
    status = {
        **{key: event[key] for key in ("schemaVersion", "vehicleId", "sessionId", "sessionGeneration",
                                       "health", "faults")},
        "statusEventId": "successor-silence",
        "statusRevision": 1,
        "evaluationTimestamp": event["sourceTimestamp"],
        "observationRef": {key: event[key] for key in ("eventId", "sequence", "frame", "sourceTimestamp")},
        "recoveryState": "NONE",
        "recoveryStartedAt": None,
        "sourceSilent": True,
    }
    status_topic = f"sdv/{TARGET}/v2/status"
    status_wire = encode_json(status)
    writer.persist_status(status_topic, status_wire)

    twins = deepcopy(http.twins)
    revisions = http.revisions.copy()
    etag = http.etag(TARGET)
    puts = len(http.put_headers())
    properties = saved(http)
    ledger = properties["_ingress"]
    assert ledger["transitionId"] == authorization_id
    assert {key: ledger[key] for key in successor} == successor
    assert ledger["pendingSuccessor"] is False
    assert ledger["observationCount"] == 1 and ledger["observationIds"]
    assert ledger["statusHighWatermark"] == 1 and set(ledger["statusRecords"]) == {"1"}
    assert ledger["latest"]["fingerprint"] == accepted.sha256
    assert (properties["lastEventId"], properties["sourceTimestamp"]) == (
        event["eventId"], event["sourceTimestamp"],
    )

    # Model disagreement between independently persisted systems. Only the
    # authorization UUID differs; the request and both session tuples match.
    backend = Mock()
    backend.get.return_value = dict(
        activated, authorizationId="20000000-0000-4000-8000-000000000002",
    )
    restarted = store(http, initial_sessions=initial_sessions)
    calls_before = len(http.calls)
    with pytest.raises(DittoError, match="^C5_ROLLOVER_PREDECESSOR_MISMATCH$"):
        restarted.apply_rollover(TARGET, request_id, authorization=backend)
    assert any(method == "GET" and path == PROPERTIES_PATH
               for method, path, _ in http.calls[calls_before:])
    backend.get.assert_called_once_with(TARGET, request_id)
    backend.claim.assert_not_called()
    backend.confirm.assert_not_called()

    # A persistence exception provides no successful result for an ingress
    # receipt or acceptance ACK, even for an otherwise exact durable retry.
    with pytest.raises(DittoError, match="^C5_ROLLOVER_ACTIVATION_PENDING$"):
        restarted.persist_health(TOPIC, wire)
    with pytest.raises(DittoError, match="^C5_ROLLOVER_ACTIVATION_PENDING$"):
        restarted.persist_status(status_topic, status_wire)
    assert len(http.put_headers()) == puts
    assert http.etag(TARGET) == etag
    assert http.revisions == revisions
    assert http.twins == twins


def test_claimed_rollover_invalidates_cached_activation_after_conflicting_backend_readback():
    from pathlib import Path
    from unittest.mock import Mock

    fixture_path = Path(__file__).parent / "fixtures/v2/rollover/authorization.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    sessions = fixture["journal"]["sessions"]
    other = "vehicle-001"
    http = DittoHTTP()
    http.twins[other]["features"].pop("v2")
    writer = store(http, initial_sessions={vehicle: session["sessionId"]
                                          for vehicle, session in sessions.items()})
    backend = Mock()
    active = {}
    predecessors = {}
    successors = {}

    for vehicle in (other, TARGET):
        topic = f"sdv/{vehicle}/v2/health"
        claimed = dict(fixture["authorization"], vehicleId=vehicle,
                       predecessor=sessions[vehicle], state="CLAIMED")
        if vehicle == TARGET:
            claimed["successor"] = dict(claimed["successor"],
                                        sessionId="30000000-0000-4000-8000-000000000003")
        active[vehicle] = dict(claimed, state="ACTIVATED")
        request_id = claimed["requestId"]
        predecessors[vehicle] = encode_json(event_at(0, vehicleId=vehicle, **sessions[vehicle]))
        writer.persist_health(topic, predecessors[vehicle])
        backend.get.return_value = claimed
        backend.confirm.return_value = active[vehicle]
        assert writer.apply_rollover(vehicle, request_id, authorization=backend) == active[vehicle]
        event = dict(event_at(1, vehicleId=vehicle, **claimed["successor"]), sequence=0)
        successors[vehicle] = (event, writer.persist_health(topic, encode_json(event)))
    event, accepted = successors[TARGET]
    wire = encode_json(event)
    status_topic = f"sdv/{TARGET}/v2/status"
    status_wire = encode_json({
        **{key: event[key] for key in ("schemaVersion", "vehicleId", "sessionId", "sessionGeneration",
                                       "health", "faults")},
        "statusEventId": "successor-silence",
        "statusRevision": 1,
        "evaluationTimestamp": event["sourceTimestamp"],
        "observationRef": {key: event[key] for key in ("eventId", "sequence", "frame", "sourceTimestamp")},
        "recoveryState": "NONE",
        "recoveryStartedAt": None,
        "sourceSilent": True,
    })
    accepted_status = writer.persist_status(status_topic, status_wire)
    twins, revisions = deepcopy(http.twins), http.revisions.copy()
    puts = len(http.put_headers())
    backend.reset_mock()
    backend.get.return_value = dict(active[TARGET],
                                    authorizationId="20000000-0000-4000-8000-000000000002")

    with pytest.raises(DittoError, match="^C5_ROLLOVER_PREDECESSOR_MISMATCH$"):
        writer.apply_rollover(TARGET, request_id, authorization=backend)
    backend.get.assert_called_once_with(TARGET, request_id)
    backend.claim.assert_not_called()
    backend.confirm.assert_not_called()
    with pytest.raises(DittoError, match="^C5_ROLLOVER_ACTIVATION_PENDING$"):
        writer.persist_health(TOPIC, wire)
    with pytest.raises(DittoError, match="^C5_ROLLOVER_ACTIVATION_PENDING$"):
        writer.persist_status(status_topic, status_wire)
    with pytest.raises(EventError, match="^OUT_OF_ORDER$"):
        writer.persist_health(TOPIC, predecessors[TARGET])
    other_event, other_accepted = successors[other]
    assert writer.persist_health(f"sdv/{other}/v2/health", encode_json(other_event)) == other_accepted
    assert http.twins == twins and http.revisions == revisions
    assert len(http.put_headers()) == puts

    backend.get.return_value = active[TARGET]
    assert writer.apply_rollover(TARGET, request_id, authorization=backend) == active[TARGET]
    assert writer.persist_health(TOPIC, wire) == accepted
    assert writer.persist_status(status_topic, status_wire) == accepted_status
    backend.confirm.assert_not_called()
    assert len(http.put_headers()) == puts
    assert http.twins == twins and http.revisions == revisions



def test_historical_rollover_retry_preserves_newer_cached_activation():
    from pathlib import Path
    from unittest.mock import Mock

    fixture_path = Path(__file__).parent / "fixtures/v2/rollover/authorization.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    sessions = fixture["journal"]["sessions"]
    first = dict(fixture["authorization"], vehicleId=TARGET, predecessor=sessions[TARGET])
    second = dict(
        first, predecessor=first["successor"],
        requestId="10000000-0000-4000-8000-000000000002",
        authorizationId="20000000-0000-4000-8000-000000000002",
        successor={"sessionId": "30000000-0000-4000-8000-000000000002", "sessionGeneration": 3},
    )
    http = DittoHTTP()
    writer = store(http, initial_sessions={vehicle: session["sessionId"]
                                          for vehicle, session in sessions.items()})
    backend = Mock()
    writer.persist_health(TOPIC, encode_json(event_at(0, **sessions[TARGET])))
    for index, decision in enumerate((first, second), start=1):
        backend.get.return_value = decision
        backend.claim.return_value = dict(decision, state="CLAIMED")
        backend.confirm.return_value = dict(decision, state="ACTIVATED")
        assert writer.apply_rollover(TARGET, decision["requestId"], authorization=backend) == (
            backend.confirm.return_value
        )
        wire = encode_json(event_at(index, **decision["successor"]))
        writer.persist_health(TOPIC, wire)
        if index == 1:
            retired_wire = wire

    properties = deepcopy(saved(http))
    fence = properties["_ingress"]
    successor = second["successor"]
    assert {key: fence[key] for key in successor} == successor
    assert fence["transitionId"] == second["authorizationId"]
    assert fence["rollover"] == {"requestId": second["requestId"], "predecessor": first["successor"]}
    assert fence["pendingSuccessor"] is False
    etag, puts = http.etag(TARGET), len(http.put_headers())

    backend.reset_mock()
    backend.get.return_value = dict(first, state="ACTIVATED")
    with pytest.raises(DittoError, match="^C5_ROLLOVER_PREDECESSOR_MISMATCH$"):
        writer.apply_rollover(TARGET, first["requestId"], authorization=backend)
    backend.get.assert_called_once_with(TARGET, first["requestId"])
    backend.claim.assert_not_called()
    backend.confirm.assert_not_called()
    assert saved(http) == properties
    assert http.etag(TARGET) == etag and len(http.put_headers()) == puts
    with pytest.raises(EventError, match="^OUT_OF_ORDER$"):
        writer.persist_health(TOPIC, retired_wire)
    assert len(http.put_headers()) == puts

    event = event_at(3, **successor)
    wire = encode_json(event)
    accepted = writer.persist_health(TOPIC, wire)
    persisted = saved(http)
    ledger = persisted["_ingress"]
    assert accepted.envelope == event
    assert persisted["lastEventId"] == event["eventId"]
    assert persisted["sourceTimestamp"] == event["sourceTimestamp"]
    assert ledger["latest"]["fingerprint"] == accepted.sha256
    assert ledger["observationCount"] == fence["observationCount"] + 1
    assert ledger["transitionId"] == fence["transitionId"] and ledger["rollover"] == fence["rollover"]
    assert len(http.put_headers()) == puts + 1
    assert writer.persist_health(TOPIC, wire) == accepted
    assert len(http.put_headers()) == puts + 1


def test_delayed_older_confirmation_cannot_replace_newer_activation():
    from pathlib import Path
    from unittest.mock import Mock, call

    fixture_path = Path(__file__).parent / "fixtures/v2/rollover/authorization.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    sessions = fixture["journal"]["sessions"]
    other = fixture["authorization"]["vehicleId"]
    other_decision = fixture["authorization"]
    first = dict(
        other_decision, vehicleId=TARGET, predecessor=sessions[TARGET],
        successor={"sessionId": "30000000-0000-4000-8000-000000000003", "sessionGeneration": 2},
    )
    second = dict(
        first, predecessor=first["successor"],
        requestId="10000000-0000-4000-8000-000000000002",
        authorizationId="20000000-0000-4000-8000-000000000002",
        successor={"sessionId": "30000000-0000-4000-8000-000000000002", "sessionGeneration": 3},
    )
    decisions = {(d["vehicleId"], d["requestId"]): d for d in (other_decision, first, second)}
    registered = deepcopy(sessions)
    http = DittoHTTP()
    http.twins[other]["features"].pop("v2")
    writer = store(http, initial_sessions={vehicle: session["sessionId"]
                                          for vehicle, session in sessions.items()})
    backend = Mock()
    backend.get.side_effect = lambda vehicle, request: decisions[vehicle, request].copy()

    def claim(vehicle, request, authorization_id):
        decision = decisions[vehicle, request]
        assert decision["state"] == "AUTHORIZED" and decision["authorizationId"] == authorization_id
        assert registered[vehicle] == decision["predecessor"]
        decision["state"] = "CLAIMED"
        return decision.copy()

    def apply(decision):
        return writer.apply_rollover(decision["vehicleId"], decision["requestId"], authorization=backend)

    retired_wire = encode_json(event_at(1, **first["successor"]))
    generation_three_wire = encode_json(event_at(2, **second["successor"]))
    durable_before_release = {}

    def confirm(vehicle, request, authorization_id, successor):
        decision = decisions[vehicle, request]
        assert decision["state"] == "CLAIMED" and decision["authorizationId"] == authorization_id
        assert successor == decision["successor"]
        fence = http.twins[vehicle]["features"]["v2"]["properties"]["_ingress"]
        assert fence["transitionId"] == authorization_id
        assert {key: fence[key] for key in successor} == successor
        registered[vehicle] = successor.copy()
        decision["state"] = "ACTIVATED"
        reply = decision.copy()
        if decision is first:
            # The old response is in flight. A separate call can now observe
            # durable activation and accept generation 2's first observation.
            assert apply(first) == reply
            writer.persist_health(TOPIC, retired_wire)
            assert apply(second) == second
            writer.persist_health(TOPIC, generation_three_wire)
            current = deepcopy(saved(http))
            assert current["_ingress"]["sessionGeneration"] == 3
            assert current["_ingress"]["transitionId"] == second["authorizationId"]
            durable_before_release.update(properties=current, etag=http.etag(TARGET),
                                          puts=len(http.put_headers()))
        return reply

    backend.claim.side_effect = claim
    backend.confirm.side_effect = confirm
    other_topic = f"sdv/{other}/v2/health"
    writer.persist_health(other_topic, encode_json(event_at(0, vehicleId=other, **sessions[other])))
    assert apply(other_decision)["state"] == "ACTIVATED"
    other_wire = encode_json(event_at(1, vehicleId=other, **other_decision["successor"]))
    other_result = writer.persist_health(other_topic, other_wire)
    other_twin = deepcopy(http.twins[other])
    writer.persist_health(TOPIC, encode_json(event_at(0, **sessions[TARGET])))

    try:
        assert apply(first) == first
    except DittoError as error:
        assert error.code == "C5_ROLLOVER_PREDECESSOR_MISMATCH"
    assert saved(http) == durable_before_release["properties"]
    assert http.etag(TARGET) == durable_before_release["etag"]
    puts = durable_before_release["puts"]
    assert len(http.put_headers()) == puts
    assert backend.claim.call_args_list == [
        call(d["vehicleId"], d["requestId"], d["authorizationId"]) for d in (other_decision, first, second)
    ]
    assert backend.confirm.call_args_list == [
        call(d["vehicleId"], d["requestId"], d["authorizationId"], d["successor"])
        for d in (other_decision, first, second)
    ]
    with pytest.raises(EventError, match="^OUT_OF_ORDER$"):
        writer.persist_health(TOPIC, retired_wire)
    assert writer.persist_health(other_topic, other_wire) == other_result
    assert http.twins[other] == other_twin
    assert len(http.put_headers()) == puts

    event = event_at(3, **second["successor"])
    wire = encode_json(event)
    accepted = writer.persist_health(TOPIC, wire)
    persisted = saved(http)
    assert accepted.envelope == event and persisted["lastEventId"] == event["eventId"]
    assert persisted["_ingress"]["latest"]["fingerprint"] == accepted.sha256
    assert persisted["_ingress"]["transitionId"] == second["authorizationId"]
    assert len(http.put_headers()) == puts + 1
    assert writer.persist_health(TOPIC, wire) == accepted
    assert len(http.put_headers()) == puts + 1


def test_cross_instance_confirmation_cannot_publish_stale_activation():
    from pathlib import Path
    from unittest.mock import Mock, call

    fixture_path = Path(__file__).parent / "fixtures/v2/rollover/authorization.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    sessions = fixture["journal"]["sessions"]
    first = dict(fixture["authorization"], vehicleId=TARGET, predecessor=sessions[TARGET])
    second = dict(
        first, predecessor=first["successor"],
        requestId="10000000-0000-4000-8000-000000000002",
        authorizationId="20000000-0000-4000-8000-000000000002",
        successor={"sessionId": "30000000-0000-4000-8000-000000000002", "sessionGeneration": 3},
    )
    decisions = {decision["requestId"]: decision for decision in (first, second)}
    registered = sessions[TARGET]
    initial_sessions = {vehicle: session["sessionId"] for vehicle, session in sessions.items()}
    http = DittoHTTP()
    store_a = store(http, initial_sessions=initial_sessions)
    store_b = store(http, initial_sessions=initial_sessions)
    assert store_a._activated is not store_b._activated
    assert store_a._activation_lock is not store_b._activation_lock
    backend = Mock()
    backend.get.side_effect = lambda vehicle, request: decisions[request].copy()

    def claim(vehicle, request, authorization_id):
        decision = decisions[request]
        assert vehicle == TARGET and authorization_id == decision["authorizationId"]
        assert decision["state"] == "AUTHORIZED" and registered == decision["predecessor"]
        decision["state"] = "CLAIMED"
        return decision.copy()

    def apply(writer, decision):
        return writer.apply_rollover(TARGET, decision["requestId"], authorization=backend)

    retired_wire = encode_json(event_at(1, **first["successor"]))
    durable_before_release = {}

    def confirm(vehicle, request, authorization_id, successor):
        nonlocal registered
        decision = decisions[request]
        assert vehicle == TARGET and authorization_id == decision["authorizationId"]
        assert decision["state"] == "CLAIMED" and registered == decision["predecessor"]
        assert successor == decision["successor"]
        assert http.calls[-1][:2] == ("GET", PROPERTIES_PATH)
        fence = saved(http)["_ingress"]
        assert fence["transitionId"] == authorization_id and fence["pendingSuccessor"] is True
        assert {key: fence[key] for key in successor} == successor
        assert fence["rollover"] == {"requestId": request, "predecessor": registered}
        registered = successor.copy()
        decision["state"] = "ACTIVATED"
        reply = decision.copy()
        if decision is first:
            # The decision is durable and visible to B while A still awaits its reply.
            assert TARGET not in store_a._activated
            assert apply(store_b, first) == reply
            store_b.persist_health(TOPIC, retired_wire)
            assert apply(store_b, second) == second
            current = deepcopy(saved(http))
            fence = current["_ingress"]
            assert {key: fence[key] for key in registered} == second["successor"]
            assert fence["transitionId"] == second["authorizationId"]
            assert fence["rollover"] == {"requestId": second["requestId"], "predecessor": successor}
            assert store_b._activated[TARGET] == (3, (
                second["authorizationId"], second["successor"], fence["rollover"],
            ))
            assert TARGET not in store_a._activated
            durable_before_release.update(properties=current, etag=http.etag(TARGET),
                                          puts=len(http.put_headers()))
        return reply

    backend.claim.side_effect = claim
    backend.confirm.side_effect = confirm
    unrelated = {vehicle: deepcopy(twin) for vehicle, twin in http.twins.items() if vehicle != TARGET}
    store_a.persist_health(TOPIC, encode_json(event_at(0, **registered)))
    try:
        response = apply(store_a, first)
    except DittoError as error:
        confirmation_result = error.code
    else:
        confirmation_result = (response["state"], response["successor"]["sessionGeneration"])
    cached_a = store_a._activated.get(TARGET, (0, None))[1]

    assert saved(http) == durable_before_release["properties"]
    assert http.etag(TARGET) == durable_before_release["etag"]
    puts = durable_before_release["puts"]
    assert len(http.put_headers()) == puts
    assert backend.claim.call_args_list == [
        call(TARGET, d["requestId"], d["authorizationId"]) for d in (first, second)
    ]
    assert backend.confirm.call_args_list == [
        call(TARGET, d["requestId"], d["authorizationId"], d["successor"]) for d in (first, second)
    ]
    for writer in (store_a, store_b):
        with pytest.raises(EventError, match="^OUT_OF_ORDER$"):
            writer.persist_health(TOPIC, retired_wire)
    event = event_at(2, **second["successor"])
    wire = encode_json(event)
    with pytest.raises(DittoError, match="^C5_ROLLOVER_ACTIVATION_PENDING$"):
        store_a.persist_health(TOPIC, wire)
    assert len(http.put_headers()) == puts
    accepted = store_b.persist_health(TOPIC, wire)
    persisted = saved(http)
    assert accepted.envelope == event and persisted["lastEventId"] == event["eventId"]
    assert persisted["_ingress"]["latest"]["fingerprint"] == accepted.sha256
    assert persisted["_ingress"]["transitionId"] == second["authorizationId"]
    assert len(http.put_headers()) == puts + 1
    assert store_b.persist_health(TOPIC, wire) == accepted
    assert len(http.put_headers()) == puts + 1
    assert all(http.twins[vehicle] == twin for vehicle, twin in unrelated.items())
    assert (confirmation_result, cached_a) == ("C5_ROLLOVER_PREDECESSOR_MISMATCH", None)


@pytest.fixture
def rollover_backend():
    from pathlib import Path

    fixture = json.loads((Path(__file__).parent / "fixtures/v2/rollover/authorization.json").read_bytes())
    decision = dict(fixture["authorization"], vehicleId=TARGET,
                    predecessor={"sessionId": "session-1", "sessionGeneration": 1},
                    state="AUTHORIZED")
    backend = Mock()
    backend.get.return_value = decision
    backend.claim.return_value = dict(decision, state="CLAIMED")
    backend.confirm.return_value = dict(decision, state="ACTIVATED")
    return decision, backend


@pytest.mark.parametrize("matching_fence", [True, False])
def test_claim_activated_reply_reconciles_authoritative_fence(rollover_backend, matching_fence):
    decision, backend = rollover_backend
    http = DittoHTTP()
    writer, competitor = store(http), store(http)
    first = send(writer)
    request_id = decision["requestId"]

    def activate_elsewhere(*args):
        if matching_fence:
            result = competitor.apply_rollover(TARGET, request_id, authorization=backend)
            assert result["state"] == "ACTIVATED"
        return dict(decision, state="ACTIVATED")


    racing_backend = Mock(get=backend.get, claim=Mock(side_effect=activate_elsewhere))
    if matching_fence:
        assert writer.apply_rollover(TARGET, request_id, authorization=racing_backend)["state"] == "ACTIVATED"
        successor = decision["successor"]
        assert send(writer, 1, **successor).envelope["sessionId"] == successor["sessionId"]
        assert len(http.put_headers()) == 3  # predecessor, competing fence, successor
    else:
        with pytest.raises(DittoError, match="^C5_ROLLOVER_PREDECESSOR_MISMATCH$"):
            writer.apply_rollover(TARGET, request_id, authorization=racing_backend)
        assert len(http.put_headers()) == 1
        assert saved(http)["lastEventId"] == first.envelope["eventId"]
    racing_backend.confirm.assert_not_called()


@pytest.mark.parametrize("limit", ["metadata", "readback"])
def test_rollover_capacity_rejection_does_not_claim(rollover_backend, monkeypatch, limit):
    decision, backend = rollover_backend
    http = DittoHTTP()
    send(store(http))
    before = deepcopy(http.twins)
    if limit == "readback":
        from ditto import c5_ditto_store

        monkeypatch.setattr(c5_ditto_store, "_MAX_READ_BYTES",
                            len(http.response(200, http.twins[TARGET]).content))
    writer = store(http, max_metadata_bytes=1 if limit == "metadata" else None)
    with pytest.raises(WatermarkError, match="^C5_REPLAY_CAPACITY$"):
        writer.apply_rollover(TARGET, decision["requestId"], authorization=backend)
    backend.claim.assert_not_called()
    backend.confirm.assert_not_called()
    assert len(http.put_headers()) == 1 and http.twins == before


def test_rollover_rechecks_capacity_after_predecessor_changes(rollover_backend):
    decision, backend = rollover_backend
    http = DittoHTTP()
    send(store(http))
    predecessor_id = "long-event-" + "x" * 1200

    def advance_predecessor():
        send(store(http), 1, eventId=predecessor_id)
        return 412

    http.before_put.append(advance_predecessor)
    writer = store(http, max_metadata_bytes=1024)
    with pytest.raises(WatermarkError, match="^C5_REPLAY_CAPACITY$"):
        writer.apply_rollover(TARGET, decision["requestId"], authorization=backend)
    backend.claim.assert_called_once()
    backend.confirm.assert_not_called()
    assert len(http.put_headers()) == 3
    assert saved(http)["lastEventId"] == predecessor_id
    assert saved(http)["_ingress"]["sessionGeneration"] == 1
