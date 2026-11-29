"""Offline tests against the existing Ditto HTTP resource fake."""

from copy import deepcopy
from hashlib import sha256
import json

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
