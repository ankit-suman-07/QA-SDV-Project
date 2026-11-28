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
