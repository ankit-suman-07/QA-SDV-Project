"""Offline restart and receipt handoff through the real C5 store."""

import json
import sqlite3
from pathlib import Path
from unittest.mock import Mock

import pytest

from ditto.c5_ditto_store import C5HealthStore
from ditto.v1_writer import DittoConfig
from test_v2_ditto_writer import DittoHTTP, TARGET, event_at


def test_producer_restarts_with_exact_health_and_issued_status(tmp_path, monkeypatch):
    source = Path(__file__).resolve().parents[1] / "velocitas-app/app/src"
    monkeypatch.syspath_prepend(str(source))
    from v2_producer import V2Producer

    identity = dict(vehicle_id=TARGET, session_id="session-1", session_generation=1)
    db = tmp_path / "producer.db"
    with pytest.raises(sqlite3.OperationalError):
        V2Producer(db, **identity)
    producer = V2Producer.provision(db, **identity)
    http = DittoHTTP()
    store = C5HealthStore(DittoConfig("http://ditto.invalid", "fixture", "fixture"),
                          initial_sessions={TARGET: "session-1"}, max_observations=3, request=http)
    event = event_at(0)
    health = json.dumps(event, indent=2).encode()
    reference = {key: event[key] for key in ("eventId", "sequence", "frame", "sourceTimestamp")}
    receipts = []

    def persist_health(topic, wire, *, qos, retain):
        assert (wire, qos, retain) == (health, 1, False)
        accepted = store.persist_health(topic, wire).envelope
        receipt = {key: accepted[key] for key in (
            "schemaVersion", "vehicleId", "sessionId", "sessionGeneration",
        )}
        receipts.append(json.dumps(dict(receipt, observationRef=reference)).encode())

    producer.queue_health(health)
    producer.queue_reset(reference, evaluation_timestamp=event["sourceTimestamp"], source_silent=True)
    assert producer.publish_pending_health(persist_health)
    status_transport = Mock(side_effect=ConnectionError("simulated status transport failure"))
    assert producer.publish_pending_status(status_transport) is None
    status_transport.assert_not_called()

    producer = V2Producer(db, **identity)
    assert producer.publish_pending_health(persist_health)
    assert receipts[0] == receipts[1]
    assert len(http.put_headers()) == 1
    assert producer.receive_receipt(f"sdv/{TARGET}/v2/health/receipt", receipts[-1], qos=1, retain=False)
    producer = V2Producer(db, **identity)
    assert not producer.publish_pending_health(persist_health)
    with pytest.raises(ConnectionError):
        producer.publish_pending_status(status_transport)
    attempted_topic, attempted_wire = status_transport.call_args.args
    assert status_transport.call_args.kwargs == {"qos": 1, "retain": False}

    def persist_status(topic, wire, *, qos, retain):
        assert (topic, wire, qos, retain) == (attempted_topic, attempted_wire, 1, False)
        assert store.persist_status(topic, wire).envelope["statusRevision"] == 1

    producer = V2Producer(db, **identity)
    assert producer.publish_pending_status(persist_status) == attempted_wire
    assert producer.publish_pending_status(persist_status) == attempted_wire
    assert len(http.put_headers()) == 2
    assert producer.acknowledge_status_transport(attempted_wire)
    assert not producer.receive_receipt(f"sdv/{TARGET}/v2/health/receipt", receipts[-1], qos=1, retain=False)
    assert producer.publish_pending_status(status_transport) is None
    status_transport.assert_called_once()


def test_validated_observations_drive_health_recovery_and_silence(tmp_path, monkeypatch):
    source = Path(__file__).resolve().parents[1] / "velocitas-app/app/src"
    monkeypatch.syspath_prepend(str(source))
    from v2_producer import V2Producer

    producer = V2Producer.provision(tmp_path / "producer.db", vehicle_id=TARGET,
                                   session_id="session-1", session_generation=1)
    http = DittoHTTP()
    store = C5HealthStore(DittoConfig("http://ditto.invalid", "fixture", "fixture"),
                          initial_sessions={TARGET: "session-1"}, max_observations=10, request=http)
    accepted = []

    def persist(topic, wire, *, qos, retain):
        assert (qos, retain) == (1, False)
        accepted.append(store.persist_health(topic, wire).envelope)

    for index, distance in enumerate((5, 20, 20, 20, 20, 20)):
        event = event_at(index * 500, lidar={"sensorAvailable": True, "distanceMeters": distance})
        observation = {key: value for key, value in event.items() if key not in (
            "health", "faults", "sourceSilent", "recoveryState", "recoveryStartedAt",
        )}
        assert producer.queue_observation(observation, evaluation_timestamp=event["sourceTimestamp"],
                                          received_at=index * 0.5)
        assert producer.publish_pending_health(persist)
    assert [event["health"] for event in accepted] == ["CRITICAL"] * 5 + ["HEALTHY"]
    assert [event["recoveryState"] for event in accepted] == ["NONE"] + ["IN_PROGRESS"] * 4 + ["NONE"]
    assert not producer.evaluate_silence(evaluation_timestamp=accepted[-1]["sourceTimestamp"], now=3)
    assert producer.evaluate_silence(evaluation_timestamp=accepted[-1]["sourceTimestamp"], now=3.01)
    assert producer.publish_pending_status(Mock()) is None


def test_acceptance_mqtt_bridge_requires_suback_and_routes_receipt(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from scripts.v2_dev import c5_acceptance

    source = Path(__file__).resolve().parents[1] / "velocitas-app/app/src"
    monkeypatch.syspath_prepend(str(source))
    from v2_producer import V2Producer

    producer = V2Producer.provision(tmp_path / "bridge.db", vehicle_id=TARGET,
                                   session_id="session-1", session_generation=1)
    client = Mock()
    client.subscribe.side_effect = [(0, 7), (0, 8)]
    client.publish.return_value = SimpleNamespace(rc=0, is_published=lambda: True)
    bridge = c5_acceptance.ProducerMqtt(producer, client, TARGET)
    event = event_at(0)
    utc = event["sourceTimestamp"]
    monkeypatch.setattr(c5_acceptance, "monotonic", lambda: 10)
    observation = {key: value for key, value in event.items() if key not in c5_acceptance._HEALTH_FIELDS}

    def deliver(topic, body):
        client.on_message(client, None, SimpleNamespace(
            topic=topic, payload=json.dumps(body).encode(), qos=1, retain=False,
        ))

    client.on_connect(client, None, {}, 0, None)
    client.subscribe.assert_called_once_with([(bridge.observations, 1), (bridge.receipts, 1)])
    deliver(bridge.observations, observation)
    client.on_subscribe(client, None, 6, [1, 1], None)
    bridge.tick(10, utc)
    client.publish.assert_not_called()

    client.on_subscribe(client, None, 7, [1, 1], None)
    deliver(bridge.observations, observation)
    bridge.tick(10, utc)
    health_topic, health_wire = client.publish.call_args.args
    assert health_topic == f"sdv/{TARGET}/v2/health"
    assert client.publish.call_args.kwargs == {"qos": 1, "retain": False}

    reference = {key: event[key] for key in ("eventId", "sequence", "frame", "sourceTimestamp")}
    producer.queue_reset(reference, evaluation_timestamp=utc, source_silent=True)
    client.on_disconnect(client, None, {}, 1, None)
    bridge.tick(11, utc)
    client.publish.assert_called_once()
    client.on_connect(client, None, {}, 0, None)
    client.on_subscribe(client, None, 8, [1, 1], None)
    bridge.tick(11, utc)
    assert client.publish.call_args.args == (health_topic, health_wire)
    assert client.publish.call_count == 2

    receipt = {key: event[key] for key in ("schemaVersion", "vehicleId", "sessionId", "sessionGeneration")}
    deliver(bridge.receipts, dict(receipt, observationRef=reference))
    bridge.tick(12, utc)
    status_topic, status_wire = client.publish.call_args.args
    assert status_topic == f"sdv/{TARGET}/v2/status"
    assert client.publish.call_args.kwargs == {"qos": 1, "retain": False}
    assert json.loads(status_wire)["observationRef"] == reference
    assert client.publish.call_count == 3
    bridge.tick(13, utc)
    assert producer.publish_pending_status(Mock()) is None


@pytest.mark.parametrize("restart", [False, True], ids=["same-process", "after-restart"])
def test_historical_observation_id_cannot_replace_pending_health(tmp_path, monkeypatch, restart):
    source = Path(__file__).resolve().parents[1] / "velocitas-app/app/src"
    monkeypatch.syspath_prepend(str(source))
    from v2_producer import V2Producer

    identity = dict(vehicle_id=TARGET, session_id="session-1", session_generation=1)
    db = tmp_path / "producer.db"
    producer = V2Producer.provision(db, **identity)
    transport = Mock()

    def queue(event, received_at):
        observation = {key: value for key, value in event.items() if key not in (
            "health", "faults", "sourceSilent", "recoveryState", "recoveryStartedAt",
        )}
        return producer.queue_observation(
            observation, evaluation_timestamp=event["sourceTimestamp"], received_at=received_at,
        )

    first = event_at(0, lidar={"sensorAvailable": True, "distanceMeters": 5})
    assert queue(first, 0)
    for index in range(1, 5):
        assert queue(event_at(index * 500), index * 0.5)
    assert producer.publish_pending_health(transport)
    pending = transport.call_args.args[1]
    assert json.loads(pending)["recoveryState"] == "IN_PROGRESS"
    if restart:
        producer = V2Producer(db, **identity)

    valid = event_at(2500)
    reused = dict(valid, eventId=first["eventId"])
    assert queue(reused, 2.5) is False
    assert producer.publish_pending_health(transport)
    assert transport.call_args.args[1] == pending

    assert queue(valid, 2.5)
    assert producer.publish_pending_health(transport)
    current = json.loads(transport.call_args.args[1])
    assert current["eventId"] == valid["eventId"]
    # Restart clears continuity; a rejected ID never supplies a recovery sample.
    assert current["health"] == ("CRITICAL" if restart else "HEALTHY")
    assert current["recoveryStartedAt"] == (valid["sourceTimestamp"] if restart else None)


def test_outbox_event_id_membership_is_bound_to_provisioned_session(tmp_path, monkeypatch):
    source = Path(__file__).resolve().parents[1] / "velocitas-app/app/src"
    monkeypatch.syspath_prepend(str(source))
    from v2_producer import V2Producer

    old_identity = dict(vehicle_id=TARGET, session_id="session-1", session_generation=1)
    new_identity = dict(vehicle_id=TARGET, session_id="authorized-successor", session_generation=2)
    old_path = tmp_path / "first.db"
    old = V2Producer.provision(old_path, **old_identity)
    first = event_at(0)
    initial_wire = json.dumps(first).encode()
    old.queue_health(initial_wire)
    old.queue_health(initial_wire)  # Exact pending wire remains idempotent.
    old.queue_health(json.dumps(event_at(1)).encode())
    conflicting = event_at(2, eventId=first["eventId"])
    old = V2Producer(old_path, **old_identity)
    with pytest.raises(ValueError, match="event ID"):
        old.queue_health(json.dumps(conflicting).encode())

    with pytest.raises(ValueError, match="provisioned identity"):
        V2Producer(old_path, **new_identity)
    successor = V2Producer.provision(tmp_path / "successor.db", **new_identity)
    with pytest.raises(ValueError, match="provisioned identity"):
        successor.queue_health(initial_wire)
    # The external authority must establish succession; local membership is per session.
    successor_wire = json.dumps(dict(conflicting, sessionId=new_identity["session_id"],
                                     sessionGeneration=2)).encode()
    successor.queue_health(successor_wire)
    transport = Mock()
    assert successor.publish_pending_health(transport)
    assert transport.call_args.args[1] == successor_wire


def test_outbox_without_event_id_membership_fails_closed(tmp_path, monkeypatch):
    source = Path(__file__).resolve().parents[1] / "velocitas-app/app/src"
    monkeypatch.syspath_prepend(str(source))
    from v2_producer import V2Producer

    identity = dict(vehicle_id=TARGET, session_id="session-1", session_generation=1)
    path = tmp_path / "legacy.db"
    producer = V2Producer.provision(path, **identity)
    producer.queue_health(json.dumps(event_at(0)).encode())
    producer.queue_health(json.dumps(event_at(1)).encode())
    with sqlite3.connect(path) as db:
        db.execute("DROP TABLE observation_ids")
    before = path.read_bytes()

    with pytest.raises(ValueError, match="lacks durable event ID membership"):
        V2Producer(path, **identity)
    assert path.read_bytes() == before


def test_silence_uses_monotonic_receipt_time_for_delayed_valid_observation(tmp_path, monkeypatch):
    source = Path(__file__).resolve().parents[1] / "velocitas-app/app/src"
    monkeypatch.syspath_prepend(str(source))
    from v2_producer import V2Producer

    producer = V2Producer.provision(tmp_path / "delayed.db", vehicle_id=TARGET,
                                   session_id="session-1", session_generation=1)
    event = event_at(0)
    observation = {key: value for key, value in event.items() if key not in (
        "health", "faults", "sourceSilent", "recoveryState", "recoveryStartedAt",
    )}
    utc = event_at(4000)["sourceTimestamp"]
    assert producer.queue_observation(observation, evaluation_timestamp=utc, received_at=100)
    assert not producer.evaluate_silence(evaluation_timestamp=utc, now=100)
    assert not producer.queue_observation(observation, evaluation_timestamp=utc, received_at=100.5)
    assert not producer.evaluate_silence(evaluation_timestamp=utc, now=100.5)
    assert producer.evaluate_silence(evaluation_timestamp=utc, now=100.501)
    assert not producer.evaluate_silence(evaluation_timestamp=utc, now=101)

    reference = {key: event[key] for key in ("eventId", "sequence", "frame", "sourceTimestamp")}
    receipt = {key: event[key] for key in ("schemaVersion", "vehicleId", "sessionId", "sessionGeneration")}
    assert producer.receive_receipt(f"sdv/{TARGET}/v2/health/receipt",
                                    json.dumps(dict(receipt, observationRef=reference)).encode(),
                                    qos=1, retain=False)
    reset = json.loads(producer.publish_pending_status(Mock()))
    assert (reset["observationRef"], reset["sourceSilent"], reset["recoveryState"]) == (
        reference, True, "NONE",
    )


def test_invalid_companion_resets_active_recovery_without_advancing_health(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from scripts.v2_dev import c5_acceptance

    source = Path(__file__).resolve().parents[1] / "velocitas-app/app/src"
    monkeypatch.syspath_prepend(str(source))
    from v2_producer import V2Producer

    producer = V2Producer.provision(tmp_path / "invalid.db", vehicle_id=TARGET,
                                   session_id="session-1", session_generation=1)
    client = Mock()
    client.subscribe.return_value = (0, 1)
    client.publish.return_value = SimpleNamespace(rc=0, is_published=lambda: True)
    bridge = c5_acceptance.ProducerMqtt(producer, client, TARGET)
    client.on_connect(client, None, {}, 0, None)
    client.on_subscribe(client, None, 1, [1, 1], None)

    def observation(event):
        return {key: value for key, value in event.items() if key not in c5_acceptance._HEALTH_FIELDS}

    def deliver(topic, body, now, utc):
        monkeypatch.setattr(c5_acceptance, "monotonic", lambda: now)
        client.on_message(client, None, SimpleNamespace(
            topic=topic, payload=json.dumps(body).encode(), qos=1, retain=False,
        ))
        bridge.tick(now, utc)

    def send(millis, distance=20):
        event = event_at(millis, lidar={"sensorAvailable": True, "distanceMeters": distance})
        deliver(bridge.observations, observation(event), millis / 1000, event["sourceTimestamp"])
        return event, json.loads(client.publish.call_args.args[1])

    send(0, distance=5)
    for millis in (500, 1000, 1500, 2000):
        current, health = send(millis)
    assert health["recoveryState"] == "IN_PROGRESS"
    reference = {key: current[key] for key in ("eventId", "sequence", "frame", "sourceTimestamp")}
    receipt = {key: current[key] for key in (
        "schemaVersion", "vehicleId", "sessionId", "sessionGeneration",
    )}
    deliver(bridge.receipts, dict(receipt, observationRef=reference), 2.0, current["sourceTimestamp"])

    invalid = event_at(2250, lidar={"sensorAvailable": True, "distanceMeters": None})
    publish_count = client.publish.call_count
    deliver(bridge.observations, observation(invalid), 2.25, invalid["sourceTimestamp"])
    assert client.publish.call_count == publish_count  # No replacement health publication.
    status_transport = Mock()
    wire = producer.publish_pending_status(status_transport)
    assert wire is not None, "invalid input did not queue a recovery reset"
    topic, sent = status_transport.call_args.args
    assert sent == wire
    assert status_transport.call_args.kwargs == {"qos": 1, "retain": False}
    assert producer.acknowledge_status_transport(wire)
    reset = json.loads(wire)
    assert topic == f"sdv/{TARGET}/v2/status"
    assert (reset["observationRef"], reset["recoveryState"], reset["recoveryStartedAt"]) == (
        reference, "NONE", None,
    )
    assert (reset["health"], reset["faults"], reset["sourceSilent"]) == (
        "CRITICAL", ["LIDAR_OBSTRUCTION"], False,
    )

    restarted, health = send(2500)
    assert (health["health"], health["faults"], health["recoveryStartedAt"]) == (
        "CRITICAL", ["LIDAR_OBSTRUCTION"], restarted["sourceTimestamp"],
    )
    for millis in (3000, 3500, 4000):
        _, health = send(millis)
        assert health["recoveryState"] == "IN_PROGRESS"
    _, health = send(4500)
    assert (health["health"], health["faults"], health["recoveryState"]) == ("HEALTHY", [], "NONE")


def test_pending_silence_survives_rejected_future_input_before_receipt(tmp_path, monkeypatch):
    source = Path(__file__).resolve().parents[1] / "velocitas-app/app/src"
    monkeypatch.syspath_prepend(str(source))
    from v2_producer import V2Producer

    producer = V2Producer.provision(tmp_path / "pending-silence.db", vehicle_id=TARGET,
                                   session_id="session-1", session_generation=1)
    transport = Mock()

    def queue(event, utc, received_at):
        observation = {key: value for key, value in event.items() if key not in (
            "health", "faults", "sourceSilent", "recoveryState", "recoveryStartedAt",
        )}
        return producer.queue_observation(observation, evaluation_timestamp=utc, received_at=received_at)

    fault = event_at(0, lidar={"sensorAvailable": True, "distanceMeters": 5})
    accepted = event_at(500)
    assert queue(fault, fault["sourceTimestamp"], 0)
    assert queue(accepted, accepted["sourceTimestamp"], 0.5)
    assert producer.publish_pending_health(transport)
    pending = transport.call_args.args[1]
    health = json.loads(pending)
    assert (health["health"], health["faults"], health["recoveryState"]) == (
        "CRITICAL", ["LIDAR_OBSTRUCTION"], "IN_PROGRESS",
    )

    utc = event_at(1001)["sourceTimestamp"]
    assert producer.evaluate_silence(evaluation_timestamp=utc, now=1.001)
    status_transport = Mock()
    assert producer.publish_pending_status(status_transport) is None
    assert not queue(event_at(2500), utc, 1.01)
    assert producer.publish_pending_health(transport)
    assert transport.call_args.args[1] == pending
    assert producer.publish_pending_status(status_transport) is None
    status_transport.assert_not_called()

    reference = {key: accepted[key] for key in ("eventId", "sequence", "frame", "sourceTimestamp")}
    receipt = {key: accepted[key] for key in ("schemaVersion", "vehicleId", "sessionId", "sessionGeneration")}
    assert producer.receive_receipt(f"sdv/{TARGET}/v2/health/receipt",
                                    json.dumps(dict(receipt, observationRef=reference)).encode(),
                                    qos=1, retain=False)
    wire = producer.publish_pending_status(status_transport)
    status_transport.assert_called_once_with(f"sdv/{TARGET}/v2/status", wire, qos=1, retain=False)
    status = json.loads(wire)
    assert status["observationRef"] == reference
    assert (status["health"], status["faults"]) == ("CRITICAL", ["LIDAR_OBSTRUCTION"])
    assert (status["recoveryState"], status["recoveryStartedAt"]) == ("NONE", None)
    assert status["sourceSilent"] is True
