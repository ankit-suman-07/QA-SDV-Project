"""Offline V2 QoS 1 regressions at the production subscriber's Paho boundary."""

from copy import deepcopy
import json
from threading import Event, current_thread
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import urlsplit

import pytest

from ditto.c5_fingerprint import fingerprint_envelope
from ditto.mqtt_ingress import Ingress
from ditto.mqtt_subscriber import MqttConfig, Subscriber
from ditto.v1_writer import DittoConfig, DittoWriter
from test_v2_ditto_writer import DittoHTTP, TARGET, TOPIC, event_at, properties, write_properties


@pytest.fixture
def transport():
    http = DittoHTTP()
    client = Mock()
    client.subscribe.return_value = (0, 1)
    client.ack.return_value = 0
    acked = Event()
    snapshots = []

    def ack(mid, qos):
        snapshots.append((mid, qos, deepcopy(http.twins)))
        acked.set()
        return 0

    client.ack.side_effect = ack
    writer = DittoWriter(
        DittoConfig("http://ditto.invalid", "fixture", "fixture", attempts=1),
        request=lambda *args, **kwargs: request(*args, **kwargs),
    )
    request = http
    subscriber = Subscriber(Ingress(writer), MqttConfig(retry_seconds=0.001), client=client)
    subscriber.on_connect(client, None, {}, 0, None)
    release = Event()

    def deliver(mid, topic=TOPIC, *, event=None, payload=None):
        if payload is None:
            event = event_at(0) if event is None else event
            payload = json.dumps(event).encode()
        acked.clear()
        subscriber.on_message(client, None, SimpleNamespace(
            topic=topic, payload=payload, mid=mid, qos=1, retain=False,
        ))

    def replace_request(callback):
        nonlocal request
        request = callback

    try:
        yield http, client, acked, snapshots, release, deliver, replace_request
    finally:
        release.set()
        subscriber.stop()


def test_subscriber_requests_v2_health_at_qos_1_with_manual_ack(transport):
    _, client, *_ = transport
    client.manual_ack_set.assert_called_once_with(True)
    client.subscribe.assert_any_call("sdv/+/v2/health", qos=1)


def test_vehicle_003_ack_follows_persistence_and_exact_retry_skips_write(transport):
    http, client, acked, snapshots, release, deliver, _ = transport
    entered_put = Event()
    before = deepcopy(http.twins)

    def hold_put():
        entered_put.set()
        assert release.wait(5), "test did not release the pending write"

    http.before_put.append(hold_put)
    deliver(31)
    client.ack.assert_not_called()
    assert entered_put.wait(2), "valid V2 delivery did not reach the writer"
    client.ack.assert_not_called()
    assert http.twins == before

    release.set()
    assert acked.wait(2), "successful persistence did not trigger a transport ACK"
    expected = deepcopy(before)
    expected[TARGET]["features"]["v2"] = {"properties": properties(event_at(0))}
    assert snapshots == [(31, 1, expected)]

    deliver(32)
    assert acked.wait(2), "exact retry did not trigger a transport ACK"
    assert snapshots == [(31, 1, expected), (32, 1, expected)]
    assert len(http.put_headers()) == 1
    assert http.twins == expected


@pytest.mark.parametrize("failure", ["http-503", "lost-reply"])
def test_v2_delivery_remains_unacknowledged_until_persistence_is_confirmed(transport, failure):
    http, client, acked, snapshots, release, deliver, replace_request = transport
    retry_read = Event()
    before = deepcopy(http.twins)
    if failure == "http-503":
        http.before_put.append(lambda: 503)
    else:
        http.lose_reply = True

    def hold_retry(method, url, **kwargs):
        if method == "GET" and http.put_headers() and not retry_read.is_set():
            retry_read.set()
            assert release.wait(5), "test did not release the retry read"
        return http(method, url, **kwargs)

    replace_request(hold_retry)
    deliver(41)
    client.ack.assert_not_called()
    assert retry_read.wait(2), "write failure did not trigger a fresh storage read"
    client.ack.assert_not_called()
    expected = deepcopy(before)
    expected[TARGET]["features"]["v2"] = {"properties": properties(event_at(0))}
    assert http.twins == (before if failure == "http-503" else expected)

    release.set()
    assert acked.wait(2), "confirmed write or verified exact retry did not trigger ACK"
    assert snapshots == [(41, 1, expected)]
    assert len(http.put_headers()) == (2 if failure == "http-503" else 1)


def test_v2_topic_mismatch_is_rejected_before_ditto_access(transport, caplog):
    http, client, _, _, _, deliver, _ = transport
    before = deepcopy(http.twins)
    deliver(51, "sdv/vehicle-002/v2/health")
    assert http.calls == []
    assert http.twins == before
    assert "event_rejected code=TOPIC_MISMATCH" in caplog.text
    assert f"vehicle={TARGET!r} event={event_at(0)['eventId']!r}" in caplog.text
    # Existing subscriber policy disposes of invalid QoS 1 deliveries by ACK.
    client.ack.assert_called_once_with(51, 1)


@pytest.mark.parametrize(("prefix", "code"), [
    (b'{"eventId":"duplicate",', "DUPLICATE_KEY"),
    (b'{"fingerprint":"not-wire-metadata",', "UNKNOWN_FIELD"),
])
def test_invalid_raw_c5_health_uses_poison_ack_without_storage(transport, caplog, prefix, code):
    http, client, _, _, _, deliver, _ = transport
    before = deepcopy(http.twins)
    deliver(52, payload=prefix + json.dumps(event_at(0)).encode()[1:])
    assert http.calls == []
    assert http.twins == before
    assert f"event_rejected code={code}" in caplog.text
    if code == "DUPLICATE_KEY":
        assert "vehicle=None event=None" in caplog.text
    else:
        assert f"vehicle={TARGET!r} event={event_at(0)['eventId']!r}" in caplog.text
    client.ack.assert_called_once_with(52, 1)


@pytest.mark.parametrize("old_outcome", ["success", "http-503", "lost-reply"])
def test_reused_mid_cannot_ack_new_delivery_from_old_worker(transport, old_outcome):
    http, client, acked, snapshots, release_old, deliver, replace_request = transport
    old, new = event_at(0), event_at(1)
    old_put, new_put, release_new = Event(), Event(), Event()
    before = deepcopy(http.twins)

    def request(method, url, **kwargs):
        if method != "PUT":
            return http(method, url, **kwargs)
        event_id = write_properties(urlsplit(url).path, kwargs["data"])["lastEventId"]
        if event_id == old["eventId"] and not old_put.is_set():
            old_put.set()
            assert release_old.wait(5)
            if old_outcome == "http-503":
                http.before_put.append(lambda: 503)
            http.lose_reply = old_outcome == "lost-reply"
            try:
                return http(method, url, **kwargs)
            finally:
                http.lose_reply = False
        if event_id == new["eventId"]:
            new_put.set()
            assert release_new.wait(5)
        return http(method, url, **kwargs)

    replace_request(request)
    try:
        deliver(19, event=old)
        assert old_put.wait(2)
        client.ack.assert_not_called()
        client.on_disconnect(client, None, {}, 1, None)
        client.on_connect(client, None, {}, 0, None)
        deliver(19, event=new)
        client.ack.assert_not_called()

        release_old.set()
        # The shared vehicle worker reaches the second PUT only after it has
        # completed the old delivery, including any retry and ACK decision.
        assert new_put.wait(2)
        client.ack.assert_not_called()
        expected = deepcopy(before)
        expected[TARGET]["features"]["v2"] = {"properties": properties(old)}
        assert http.twins == expected
        assert len(http.put_headers()) == (2 if old_outcome == "http-503" else 1)

        release_new.set()
        assert acked.wait(2)
        expected[TARGET]["features"]["v2"]["properties"] = properties(new)
        assert snapshots == [(19, 1, expected)]
        assert http.twins == expected
        assert http.revisions[TARGET] == 2
        client.ack.assert_called_once_with(19, 1)
    finally:
        release_old.set()
        release_new.set()


def test_reused_mid_after_reconnect_is_isolated_across_vehicles(transport):
    http, client, acked, snapshots, release_old, deliver, replace_request = transport
    old_put = Event()
    old = event_at(0)
    other = "vehicle-001"
    new = event_at(1, vehicleId=other, eventId="vehicle-001-reconnected")
    before = deepcopy(http.twins)

    def request(method, url, **kwargs):
        if method == "PUT" and write_properties(urlsplit(url).path, kwargs["data"])["lastEventId"] == old["eventId"]:
            old_put.set()
            assert release_old.wait(5)
        return http(method, url, **kwargs)

    replace_request(request)
    deliver(19, event=old)
    assert old_put.wait(2)
    client.on_disconnect(client, None, {}, 1, None)
    client.on_connect(client, None, {}, 0, None)
    deliver(19, f"sdv/{other}/v2/health", event=new)
    assert acked.wait(2), "vehicle-001 was blocked by vehicle-003's pending write"
    expected = deepcopy(before)
    expected[other]["features"]["v2"]["properties"] = properties(new)
    assert snapshots == [(19, 1, expected)]

    release_old.set()
    client.on_message.__self__.wait_idle()
    expected[TARGET]["features"]["v2"] = {"properties": properties(old)}
    assert http.twins == expected
    assert http.revisions == {"vehicle-001": 1, "vehicle-002": 0, "vehicle-003": 1}
    client.ack.assert_called_once_with(19, 1)


def test_v2_suback_denial_preserves_v1_delivery_and_persistence_gated_ack(caplog):
    from paho.mqtt.packettypes import PacketTypes
    from paho.mqtt.reasoncodes import ReasonCode
    from test_ditto_v1_writer import FakeDitto
    from test_mqtt_ingress import fixture as v1_fixture

    http = FakeDitto()
    client = Mock()
    client.subscribe.side_effect = [(0, 11), (0, 12)]
    entered, release, acked = Event(), Event(), Event()
    vehicle_id = "vehicle-002"
    thing_id = f"sdv:{vehicle_id}"
    persisted_on_ack = []

    def request(method, url, **kwargs):
        if method == "PUT" and url.endswith(f"/things/{thing_id}/features/v1"):
            entered.set()
            assert release.wait(5), "test did not release V1 write"
        return http(method, url, **kwargs)

    def ack(mid, qos):
        if mid == 21:
            persisted_on_ack.append(deepcopy(http.things[thing_id].get("features", {})))
            acked.set()
        return 0

    client.ack.side_effect = ack
    writer = DittoWriter(DittoConfig("http://ditto.invalid", "fixture", "fixture"), request=request)
    writer.provision("nginx:fixture")
    before = deepcopy(http.things)
    http.calls.clear()
    subscriber = Subscriber(Ingress(writer), MqttConfig(), client=client)
    try:
        client.on_connect(client, None, {}, 0, None)
        client.subscribe.assert_any_call("sdv/+/health", qos=1)
        client.subscribe.assert_any_call("sdv/+/v2/health", qos=1)
        client.on_subscribe(client, None, 11, [ReasonCode(PacketTypes.SUBACK, identifier=1)], None)
        # MQTT 3.1.1 SUBACK 0x80 is exposed by Paho v2 callbacks as Unspecified error.
        client.on_subscribe(client, None, 12, [ReasonCode(PacketTypes.SUBACK, identifier=128)], None)
        client.disconnect.assert_not_called()

        client.on_message(client, None, SimpleNamespace(
            topic=TOPIC, payload=json.dumps(event_at(0)).encode(), qos=1, mid=20, retain=False,
        ))
        event = v1_fixture("vehicle-002-healthy")
        client.on_message(client, None, SimpleNamespace(
            topic=f"sdv/{vehicle_id}/health", payload=json.dumps(event).encode(),
            qos=1, mid=21, retain=False,
        ))
        assert entered.wait(2), "V1 delivery stopped after V2 subscription denial"
        assert not acked.is_set()
        assert http.things == before

        release.set()
        assert acked.wait(2), "V1 successful persistence did not trigger an ACK"
        expected = deepcopy(before)
        expected[thing_id]["features"] = {"v1": {"properties": properties(event)}}
        assert http.things == expected
        assert persisted_on_ack == [expected[thing_id]["features"]]
        assert [args for args, _ in client.ack.call_args_list if args[0] == 21] == [(21, 1)]
        assert all(f"/things/{thing_id}" in url for _, url, _ in http.calls)
        assert any("v2" in record.getMessage().lower() and "subscr" in record.getMessage().lower()
                   for record in caplog.records)
    finally:
        release.set()
        subscriber.stop()


def test_opt_in_status_uses_vehicle_worker_and_acks_only_after_persistence():
    config = MqttConfig()
    health_filters = ["sdv/+/health", "sdv/+/v2/health"]
    http = DittoHTTP()
    ingress = Ingress(DittoWriter(
        DittoConfig("http://ditto.invalid", "fixture", "fixture"), request=http,
    ))
    default_client = Mock()
    default_client.subscribe.side_effect = [(0, 1), (0, 2)]
    default = Subscriber(ingress, config, client=default_client)
    try:
        default.on_connect(default_client, None, {}, 0, None)
        assert [(args[0], kwargs["qos"]) for args, kwargs in
                default_client.subscribe.call_args_list] == [(topic, 1) for topic in health_filters]
    finally:
        default.stop()

    client = Mock()
    client.subscribe.side_effect = [(0, 11), (0, 12), (0, 13)]
    entered, release, confirmed, acked = Event(), Event(), Event(), Event()
    calls = []
    ack_snapshots = []
    topic = "sdv/vehicle-003/v2/status"
    status_filter = "sdv/+/v2/status"
    event = event_at(0)
    status = {
        **{field: event[field] for field in ("schemaVersion", "vehicleId", "sessionId", "sessionGeneration")},
        "statusEventId": "vehicle-003-reset-1",
        "statusRevision": 1,
        "evaluationTimestamp": event_at(1)["sourceTimestamp"],
        "observationRef": {field: event[field] for field in ("eventId", "sequence", "frame", "sourceTimestamp")},
        "recoveryState": "NONE",
        "recoveryStartedAt": None,
        "sourceSilent": False,
        "health": "CRITICAL",
        "faults": ["LIDAR_OBSTRUCTION"],
    }
    raw = json.dumps(status, indent=2).encode("utf-8")
    expected = fingerprint_envelope(topic, raw)

    def persist_status(status_topic, payload):
        calls.append((current_thread().name, status_topic, payload,
                      fingerprint_envelope(status_topic, payload)))
        entered.set()
        assert release.wait(5), "test did not release the pending status write"
        confirmed.set()
        return expected

    def ack(mid, qos):
        ack_snapshots.append((mid, qos, confirmed.is_set(), subscriber._generation))
        acked.set()
        return 0

    status_store = SimpleNamespace(persist_status=Mock(side_effect=persist_status))
    client.ack.side_effect = ack
    subscriber = Subscriber(ingress, config, client=client, status_store=status_store)
    try:
        subscriber.on_connect(client, None, {}, 0, None)
        client.manual_ack_set.assert_called_once_with(True)
        filters = {args[0]: kwargs["qos"] for args, kwargs in client.subscribe.call_args_list}
        assert filters == {name: 1 for name in [*health_filters, status_filter]}
        for mid in (11, 12, 13):
            subscriber.on_subscribe(client, None, mid, [1], None)
        generation = subscriber._generation
        subscriber.on_message(client, None, SimpleNamespace(
            topic=topic, payload=raw, mid=71, qos=1, retain=False,
        ))
        assert entered.wait(2), "status delivery did not reach the worker"
        assert calls == [("ingress-vehicle-003", topic, raw, expected)]
        assert not confirmed.is_set()
        client.ack.assert_not_called()
        assert http.calls == []

        release.set()
        assert acked.wait(2), "confirmed status persistence did not trigger an ACK"
        status_store.persist_status.assert_called_once_with(topic, raw)
        client.ack.assert_called_once_with(71, 1)
        assert ack_snapshots == [(71, 1, True, generation)]
        assert http.calls == []
    finally:
        release.set()
        subscriber.stop()


def test_status_worker_cannot_ack_reused_mid_after_reconnect():
    http = DittoHTTP()
    ingress = Ingress(DittoWriter(
        DittoConfig("http://ditto.invalid", "fixture", "fixture"), request=http,
    ))
    client = Mock()
    client.subscribe.side_effect = [(0, mid) for mid in (11, 12, 13, 21, 22, 23)]
    old_entered, new_entered = Event(), Event()
    release_old, release_new = Event(), Event()
    status_acked, health_acked = Event(), Event()
    transitions = []
    ack_snapshots = []
    topic = f"sdv/{TARGET}/v2/status"
    health = event_at(0)
    old = {
        **{field: health[field] for field in (
            "schemaVersion", "vehicleId", "sessionId", "sessionGeneration", "health", "faults",
        )},
        "statusEventId": "vehicle-003-before-reconnect",
        "statusRevision": 1,
        "evaluationTimestamp": event_at(1)["sourceTimestamp"],
        "observationRef": {field: health[field] for field in (
            "eventId", "sequence", "frame", "sourceTimestamp",
        )},
        "recoveryState": "NONE",
        "recoveryStartedAt": None,
        "sourceSilent": False,
    }
    new = dict(old, statusEventId="vehicle-003-after-reconnect", statusRevision=2,
               evaluationTimestamp=event_at(2)["sourceTimestamp"], sourceSilent=True)
    raw_old, raw_new = (json.dumps(status).encode("utf-8") for status in (old, new))
    gates = {raw_old: (old_entered, release_old), raw_new: (new_entered, release_new)}

    def persist_status(status_topic, payload):
        fingerprint = fingerprint_envelope(status_topic, payload)
        entered, release = gates[payload]
        transitions.append(("entered", payload, current_thread().name))
        entered.set()
        assert release.wait(5), "test did not release the pending status write"
        transitions.append(("confirmed", payload, current_thread().name))
        return fingerprint

    def ack(mid, qos):
        ack_snapshots.append((mid, qos, subscriber._generation, tuple(transitions)))
        (status_acked if mid == 71 else health_acked).set()
        return 0

    status_store = SimpleNamespace(persist_status=Mock(side_effect=persist_status))
    client.ack.side_effect = ack
    subscriber = Subscriber(ingress, MqttConfig(), client=client, status_store=status_store)

    def connect(*subscription_mids):
        client.on_connect(client, None, {}, 0, None)
        for subscription_mid in subscription_mids:
            client.on_subscribe(client, None, subscription_mid, [1], None)
        return subscriber._generation

    def deliver(delivery_topic, payload, mid):
        client.on_message(client, None, SimpleNamespace(
            topic=delivery_topic, payload=payload, mid=mid, qos=1, retain=False,
        ))

    worker = f"ingress-{TARGET}"
    before = deepcopy(http.twins)
    try:
        generation_a = connect(11, 12, 13)
        deliver(topic, raw_old, 71)
        assert old_entered.wait(2)
        client.ack.assert_not_called()

        client.on_disconnect(client, None, {}, 1, None)
        generation_b = connect(21, 22, 23)
        assert generation_b > generation_a
        deliver(topic, raw_new, 71)
        assert not new_entered.is_set()
        client.ack.assert_not_called()

        release_old.set()
        assert new_entered.wait(2), "new-generation status did not reach the worker"
        expected = [("entered", raw_old, worker), ("confirmed", raw_old, worker),
                    ("entered", raw_new, worker)]
        assert transitions == expected
        client.ack.assert_not_called()
        assert http.calls == []

        release_new.set()
        assert status_acked.wait(2), "new-generation status did not trigger a PUBACK"
        expected.append(("confirmed", raw_new, worker))
        assert ack_snapshots == [(71, 1, generation_b, tuple(expected))]
        client.ack.assert_called_once_with(71, 1)
        assert status_store.persist_status.call_count == 2

        deliver(TOPIC, json.dumps(health).encode("utf-8"), 72)
        assert health_acked.wait(2), "ordinary health delivery did not trigger a PUBACK"
        before[TARGET]["features"]["v2"] = {"properties": properties(health)}
        assert http.twins == before
        assert len(http.put_headers()) == 1
        assert [args for args, _ in client.ack.call_args_list] == [(71, 1), (72, 1)]
        assert status_store.persist_status.call_count == 2
    finally:
        release_old.set()
        release_new.set()
        subscriber.stop()


def test_status_unresolved_write_waits_for_exact_durable_retry_before_ack():
    from hashlib import sha256

    from ditto.v1_writer import DittoError
    from test_c5_ditto_store import saved, send, store
    from test_v2_ditto_writer import PROPERTIES_PATH

    http = DittoHTTP()
    accepted = send(store(http))
    health = accepted.envelope
    before = deepcopy(saved(http))
    before_etag = http.etag(TARGET)
    initial_puts = len(http.put_headers())
    status = {
        **{field: health[field] for field in (
            "schemaVersion", "vehicleId", "sessionId", "sessionGeneration", "health", "faults",
        )},
        "statusEventId": "vehicle-003-lost-status-response",
        "statusRevision": 1,
        "evaluationTimestamp": event_at(1)["sourceTimestamp"],
        "observationRef": {field: health[field] for field in (
            "eventId", "sequence", "frame", "sourceTimestamp",
        )},
        "recoveryState": "NONE",
        "recoveryStartedAt": None,
        "sourceSilent": True,
    }
    topic = f"sdv/{TARGET}/v2/status"
    raw = json.dumps(status, indent=2).encode("utf-8")
    expected = fingerprint_envelope(topic, raw)
    replay_record = {
        "idHash": sha256(status["statusEventId"].encode("utf-8")).hexdigest(),
        "fingerprint": expected.sha256,
    }

    # Ditto commits once, loses the response, and the first reconciliation
    # read returns the pre-write properties instead of the committed record.
    def first_attempt_request(method, url, **kwargs):
        response = http(method, url, **kwargs)
        if method == "GET" and url.endswith(PROPERTIES_PATH) and http.etag(TARGET) != before_etag:
            return http.response(200, before, {"ETag": before_etag})
        return response

    second_entered, final_entered, acked = Event(), Event(), Event()
    release_second, release_final = Event(), Event()
    attempts, outcomes, ack_snapshots = [], [], []

    def persist_status(delivery_topic, payload):
        attempts.append((current_thread().name, delivery_topic, payload))
        if len(attempts) == 1:
            http.lose_reply = True
            try:
                return store(http, request=first_attempt_request).persist_status(delivery_topic, payload)
            except DittoError as error:
                outcomes.append(error.code)
                raise
            finally:
                http.lose_reply = False
        if len(attempts) == 2:
            second_entered.set()
            assert release_second.wait(5), "test did not release the additional unresolved attempt"
            outcomes.append("C5_WRITE_UNRESOLVED")
            raise DittoError("C5_WRITE_UNRESOLVED")

        final_entered.set()
        assert release_final.wait(5), "test did not release durable reconciliation"
        ledger = saved(http)["_ingress"]
        assert ledger["statusHighWatermark"] == status["statusRevision"]
        assert ledger["statusRecords"] == {"1": replay_record}
        assert all(ledger["latest"][field] == value for field, value in
                   status["observationRef"].items())
        result = store(http).persist_status(delivery_topic, payload)
        assert result == expected
        outcomes.append("durably-reconciled")
        return result

    client = Mock()
    client.subscribe.side_effect = [(0, 11), (0, 12), (0, 13)]
    health_request = Mock(side_effect=AssertionError("status reached ordinary health transport"))
    ingress = Ingress(DittoWriter(
        DittoConfig("http://ditto.invalid", "fixture", "fixture"), request=health_request,
    ))

    def ack(mid, qos):
        ack_snapshots.append((mid, qos, subscriber._generation, tuple(outcomes)))
        acked.set()
        return 0

    client.ack.side_effect = ack
    subscriber = Subscriber(ingress, MqttConfig(retry_seconds=0.001), client=client,
                            status_store=SimpleNamespace(persist_status=persist_status))
    try:
        client.on_connect(client, None, {}, 0, None)
        for mid in (11, 12, 13):
            client.on_subscribe(client, None, mid, [1], None)
        generation = subscriber._generation
        client.on_message(client, None, SimpleNamespace(
            topic=topic, payload=raw, mid=73, qos=1, retain=False,
        ))
        assert second_entered.wait(2), "subscriber did not retry the first unresolved write"
        assert outcomes == ["C5_WRITE_UNRESOLVED"]
        client.ack.assert_not_called()
        client.publish.assert_not_called()
        health_request.assert_not_called()
        committed = deepcopy(http.twins)
        committed_etag = http.etag(TARGET)
        assert committed_etag != before_etag
        assert len(http.put_headers()) == initial_puts + 1

        release_second.set()
        assert final_entered.wait(2), "subscriber did not retry the additional unresolved write"
        assert outcomes == ["C5_WRITE_UNRESOLVED"] * 2
        client.ack.assert_not_called()
        client.publish.assert_not_called()
        health_request.assert_not_called()

        release_final.set()
        assert acked.wait(2), "durable reconciliation did not trigger a PUBACK"
        assert attempts == [(f"ingress-{TARGET}", topic, raw)] * 3
        assert ack_snapshots == [
            (73, 1, generation, ("C5_WRITE_UNRESOLVED", "C5_WRITE_UNRESOLVED", "durably-reconciled")),
        ]
        client.ack.assert_called_once_with(73, 1)
        client.publish.assert_not_called()
        health_request.assert_not_called()
        assert len(http.put_headers()) == initial_puts + 1
        assert http.twins == committed and http.etag(TARGET) == committed_etag
    finally:
        release_second.set()
        release_final.set()
        subscriber.stop()


def test_status_suback_denial_preserves_authorized_health_delivery(caplog):
    from paho.mqtt.packettypes import PacketTypes
    from paho.mqtt.reasoncodes import ReasonCode

    http = DittoHTTP()
    before = deepcopy(http.twins)
    ingress = Ingress(DittoWriter(
        DittoConfig("http://ditto.invalid", "fixture", "fixture"), request=http,
    ))
    ingress.process = Mock(wraps=ingress.process)
    health_filters = ["sdv/+/health", "sdv/+/v2/health"]
    status_filter = "sdv/+/v2/status"
    default_client = Mock()
    default_client.subscribe.side_effect = [(0, 1), (0, 2)]
    default = Subscriber(ingress, MqttConfig(), client=default_client)
    try:
        default_client.on_connect(default_client, None, {}, 0, None)
        assert [args[0] for args, _ in default_client.subscribe.call_args_list] == health_filters
    finally:
        default.stop()

    client = Mock()
    client.subscribe.side_effect = [(0, 11), (0, 12), (0, 13)]
    status_store = SimpleNamespace(persist_status=Mock())
    entered, release, acked = Event(), Event(), Event()
    ack_snapshots = []

    def hold_put():
        entered.set()
        assert release.wait(5), "test did not release the health write"

    def ack(mid, qos):
        ack_snapshots.append((mid, qos, deepcopy(http.twins)))
        acked.set()
        return 0

    client.ack.side_effect = ack
    subscriber = Subscriber(ingress, MqttConfig(), client=client, status_store=status_store)
    try:
        client.on_connect(client, None, {}, 0, None)
        assert [(args[0], kwargs["qos"]) for args, kwargs in client.subscribe.call_args_list] == [
            (topic, 1) for topic in [*health_filters, status_filter]
        ]
        granted = ReasonCode(PacketTypes.SUBACK, identifier=1)
        denied = ReasonCode(PacketTypes.SUBACK, identifier=128)
        for mid in (11, 12):
            client.on_subscribe(client, None, mid, [granted], None)
        assert subscriber._subscription_state[status_filter] == "pending"
        client.on_subscribe(client, None, 13, [denied], None)
        assert subscriber._subscription_state == {
            **dict.fromkeys(health_filters, "granted"), status_filter: "denied",
        }
        assert any(f"mqtt_subscription_denied topic={status_filter}" in record.getMessage()
                   for record in caplog.records)
        client.disconnect.assert_not_called()
        client.ack.assert_not_called()
        client.publish.assert_not_called()
        status_store.persist_status.assert_not_called()

        event = event_at(0)
        raw = json.dumps(event, indent=2).encode("utf-8")
        http.before_put.append(hold_put)
        client.on_message(client, None, SimpleNamespace(
            topic=TOPIC, payload=raw, mid=74, qos=1, retain=False,
        ))
        assert entered.wait(2), "authorized health delivery did not reach the writer"
        ingress.process.assert_called_once_with(TOPIC, raw)
        client.ack.assert_not_called()
        assert http.twins == before

        release.set()
        assert acked.wait(2), "confirmed health persistence did not trigger a PUBACK"
        before[TARGET]["features"]["v2"] = {"properties": properties(event)}
        assert http.twins == before
        assert ack_snapshots == [(74, 1, before)]
        assert len(http.put_headers()) == 1
        client.ack.assert_called_once_with(74, 1)
        client.disconnect.assert_not_called()
        client.publish.assert_not_called()
        status_store.persist_status.assert_not_called()
    finally:
        release.set()
        subscriber.stop()


@pytest.mark.parametrize(("case", "code"), [
    ("malformed-json", "MALFORMED_JSON"),
    ("missing-status-id", "MISSING_FIELD"),
    ("invalid-status-id", "INVALID_TYPE"),
    ("unsupported-schema", "UNSUPPORTED_VERSION"),
    ("vehicle-mismatch", "TOPIC_MISMATCH"),
    ("oversized", "MALFORMED_JSON"),
    ("retained", "INVALID_MQTT_DELIVERY"),
])
def test_invalid_status_is_rejected_before_persistence_and_valid_status_still_acks(case, code, caplog):
    from ditto.mqtt_ingress import MAX_PAYLOAD_BYTES

    http = DittoHTTP()
    before = deepcopy(http.twins)
    ingress = Ingress(DittoWriter(
        DittoConfig("http://ditto.invalid", "fixture", "fixture"), request=http,
    ))
    ingress.process = Mock(wraps=ingress.process)
    client = Mock()
    client.subscribe.side_effect = [(0, 11), (0, 12), (0, 13)]
    entered, release, confirmed, acked = Event(), Event(), Event(), Event()
    dispatches = []
    acknowledgments = []
    topic = f"sdv/{TARGET}/v2/status"
    observation = event_at(0)
    status = {
        **{field: observation[field] for field in (
            "schemaVersion", "vehicleId", "sessionId", "sessionGeneration", "health", "faults",
        )},
        "statusEventId": "vehicle-003-reset-after-rejection",
        "statusRevision": 1,
        "evaluationTimestamp": event_at(1)["sourceTimestamp"],
        "observationRef": {field: observation[field] for field in (
            "eventId", "sequence", "frame", "sourceTimestamp",
        )},
        "recoveryState": "NONE",
        "recoveryStartedAt": None,
        "sourceSilent": False,
    }
    raw = json.dumps(status, indent=2).encode("utf-8")
    fingerprint = fingerprint_envelope(topic, raw)
    invalid = dict(status)
    if case == "missing-status-id":
        del invalid["statusEventId"]
    elif case == "invalid-status-id":
        invalid["statusEventId"] = " "
    elif case == "unsupported-schema":
        invalid["schemaVersion"] = "1.0.0"
    elif case == "vehicle-mismatch":
        invalid["vehicleId"] = "vehicle-002"
    bad_raw = json.dumps(invalid, indent=2).encode("utf-8")
    if case == "malformed-json":
        bad_raw = raw[:-1]
    elif case == "oversized":
        bad_raw = raw.ljust(MAX_PAYLOAD_BYTES + 1, b" ")
        assert len(bad_raw) == 65_537

    def persist_status(delivery_topic, payload):
        dispatches.append((current_thread().name, delivery_topic, payload))
        entered.set()
        assert release.wait(5), "test did not release the pending status write"
        confirmed.set()
        return fingerprint

    def ack(mid, qos):
        acknowledgments.append((mid, qos, confirmed.is_set()))
        if mid == 76:
            acked.set()
        return 0

    status_store = SimpleNamespace(persist_status=Mock(side_effect=persist_status))
    client.ack.side_effect = ack
    subscriber = Subscriber(ingress, MqttConfig(), client=client, status_store=status_store)

    def deliver(payload, mid, *, retained=False):
        client.on_message(client, None, SimpleNamespace(
            topic=topic, payload=payload, mid=mid, qos=1, retain=retained,
        ))

    try:
        client.on_connect(client, None, {}, 0, None)
        for mid in (11, 12, 13):
            client.on_subscribe(client, None, mid, [1], None)

        deliver(bad_raw, 75, retained=case == "retained")
        assert acknowledgments == [(75, 1, False)]
        client.ack.assert_called_once_with(75, 1)
        assert [record.args[:2] for record in caplog.records
                if record.msg.startswith("event_rejected")] == [(code, topic)]
        assert not any(record.msg.startswith("event_persisted") for record in caplog.records)
        status_store.persist_status.assert_not_called()
        ingress.process.assert_not_called()
        client.publish.assert_not_called()
        assert http.calls == [] and http.twins == before

        deliver(raw, 76)
        assert entered.wait(2), "valid status did not reach the vehicle worker"
        assert dispatches == [(f"ingress-{TARGET}", topic, raw)]
        assert acknowledgments == [(75, 1, False)]

        release.set()
        assert acked.wait(2), "confirmed status did not trigger a PUBACK"
        assert acknowledgments == [(75, 1, False), (76, 1, True)]
        status_store.persist_status.assert_called_once_with(topic, raw)
        ingress.process.assert_not_called()
        client.publish.assert_not_called()
        assert http.calls == [] and http.twins == before
    finally:
        release.set()
        subscriber.stop()

def test_opt_in_shared_store_routes_v2_health_before_ack():
    http = DittoHTTP()
    client = Mock()
    client.subscribe.side_effect = [(0, 11), (0, 12), (0, 13)]

    entered = Event()
    release = Event()
    confirmed = Event()
    acked = Event()
    calls = []

    topic = TOPIC
    raw = json.dumps(event_at(0)).encode("utf-8")

    def persist_health(health_topic, payload):
        calls.append((current_thread().name, health_topic, payload))
        entered.set()

        assert release.wait(5), "Health persistence was not released"
        confirmed.set()

        return fingerprint_envelope(health_topic, payload)

    def ack(mid, qos):
        assert confirmed.is_set(), "PUBACK before durable persistence"
        acked.set()
        return 0

    shared_store = SimpleNamespace(
        persist_health=Mock(side_effect=persist_health),
        persist_status=Mock(),
    )

    ingress = Ingress(
        DittoWriter(
            DittoConfig("http://ditto.invalid", "fixture", "fixture"),
            request=http,
        )
    )

    client.ack.side_effect = ack

    subscriber = Subscriber(
        ingress,
        MqttConfig(retry_seconds=0.001),
        client=client,
        status_store=shared_store,
    )

    try:
        subscriber.on_connect(client, None, {}, 0, None)

        for mid in (11, 12, 13):
            subscriber.on_subscribe(client, None, mid, [1], None)

        subscriber.on_message(
            client,
            None,
            SimpleNamespace(
                topic=topic,
                payload=raw,
                mid=81,
                qos=1,
                retain=False,
            ),
        )

        assert entered.wait(2), (
            "V2 health did not reach shared_store.persist_health"
        )

        assert calls == [
            ("ingress-vehicle-003", topic, raw)
        ]

        assert not confirmed.is_set()
        client.ack.assert_not_called()

        assert http.calls == [], (
            "Health incorrectly used the ordinary Ditto writer"
        )

        release.set()

        assert acked.wait(2), "Confirmed persistence did not trigger PUBACK"

        client.ack.assert_called_once_with(81, 1)
        shared_store.persist_health.assert_called_once_with(topic, raw)
        shared_store.persist_status.assert_not_called()

        assert http.calls == []

    finally:
        release.set()
        subscriber.stop()

def test_strict_shared_store_rejects_missing_health_persistence():
    ingress = Ingress(
        DittoWriter(
            DittoConfig("http://ditto.invalid", "fixture", "fixture"),
            request=DittoHTTP(),
        )
    )

    incomplete_store = SimpleNamespace(
        persist_status=Mock()
    )

    subscriber = None
    try:
        with pytest.raises(ValueError, match="persist_health"):
            subscriber = Subscriber(
                ingress,
                MqttConfig(),
                client=Mock(),
                status_store=incomplete_store,
                require_shared_store=True,
            )
    finally:
        if subscriber is not None:
            subscriber.stop()

def test_strict_shared_store_orders_health_and_status():
    http = DittoHTTP()
    ingress = Ingress(DittoWriter(
        DittoConfig("http://ditto.invalid", "fixture", "fixture"),
        request=http,
    ))

    client = Mock()
    client.subscribe.side_effect = [(0, 11), (0, 12), (0, 13)]

    health_entered = Event()
    status_entered = Event()
    health_release = Event()
    status_release = Event()
    health_acked = Event()
    status_acked = Event()

    calls = []
    acks = []

    health_event = event_at(0)
    health_raw = json.dumps(health_event).encode("utf-8")

    status_topic = "sdv/vehicle-003/v2/status"
    status_event = {
        **{
            field: health_event[field]
            for field in (
                "schemaVersion", "vehicleId",
                "sessionId", "sessionGeneration"
            )
        },
        "statusEventId": "vehicle-003-reset-shared",
        "statusRevision": 1,
        "evaluationTimestamp": event_at(1)["sourceTimestamp"],
        "observationRef": {
            field: health_event[field]
            for field in (
                "eventId", "sequence", "frame", "sourceTimestamp"
            )
        },
        "recoveryState": "NONE",
        "recoveryStartedAt": None,
        "sourceSilent": False,
        "health": "CRITICAL",
        "faults": ["LIDAR_OBSTRUCTION"],
    }
    status_raw = json.dumps(status_event).encode("utf-8")

    def persist_health(topic, payload):
        calls.append((current_thread().name, topic, payload))
        health_entered.set()
        assert health_release.wait(5)
        return fingerprint_envelope(topic, payload)

    def persist_status(topic, payload):
        calls.append((current_thread().name, topic, payload))
        status_entered.set()
        assert status_release.wait(5)
        return fingerprint_envelope(topic, payload)

    def ack(mid, qos):
        acks.append((mid, qos))
        if mid == 81:
            health_acked.set()
        elif mid == 82:
            status_acked.set()
        return 0

    client.ack.side_effect = ack

    shared_store = SimpleNamespace(
        persist_health=Mock(side_effect=persist_health),
        persist_status=Mock(side_effect=persist_status),
    )

    subscriber = Subscriber(
        ingress,
        MqttConfig(retry_seconds=0.001),
        client=client,
        status_store=shared_store,
        require_shared_store=True,
    )

    def deliver(topic, payload, mid):
        subscriber.on_message(
            client, None,
            SimpleNamespace(
                topic=topic,
                payload=payload,
                mid=mid,
                qos=1,
                retain=False,
            ),
        )

    try:
        subscriber.on_connect(client, None, {}, 0, None)

        for mid in (11, 12, 13):
            subscriber.on_subscribe(client, None, mid, [1], None)

        deliver(TOPIC, health_raw, 81)
        assert health_entered.wait(2)

        deliver(status_topic, status_raw, 82)

        # Status cannot overtake the blocked health write.
        assert not status_entered.is_set()
        assert acks == []

        health_release.set()
        assert health_acked.wait(2)
        assert status_entered.wait(2)

        # Status persistence is still blocked.
        assert acks == [(81, 1)]

        status_release.set()
        assert status_acked.wait(2)

        assert acks == [(81, 1), (82, 1)]

        assert calls == [
            ("ingress-vehicle-003", TOPIC, health_raw),
            ("ingress-vehicle-003", status_topic, status_raw),
        ]

        shared_store.persist_health.assert_called_once_with(
            TOPIC, health_raw
        )
        shared_store.persist_status.assert_called_once_with(
            status_topic, status_raw
        )

        # Neither message used the ordinary Ditto writer.
        assert http.calls == []

    finally:
        health_release.set()
        status_release.set()
        subscriber.stop()

def test_strict_shared_store_enables_v2_health_without_legacy_v2_writer():
    client = Mock()
    client.subscribe.side_effect = [
        (0, 11),
        (0, 12),
        (0, 13),
    ]

    # Legacy ingress has no V2 writer capability.
    ingress = SimpleNamespace(
        supports_v2=False,
        process=Mock(),
    )

    shared_store = SimpleNamespace(
        persist_health=Mock(),
        persist_status=Mock(),
    )

    subscriber = Subscriber(
        ingress,
        MqttConfig(),
        client=client,
        status_store=shared_store,
        require_shared_store=True,
    )

    try:
        subscriber.on_connect(client, None, {}, 0, None)

        subscribed = {
            args[0]: kwargs["qos"]
            for args, kwargs in client.subscribe.call_args_list
        }

        assert subscribed == {
            "sdv/+/health": 1,
            "sdv/+/v2/health": 1,
            "sdv/+/v2/status": 1,
        }, "Strict shared store must enable both V2 subscriptions"

        # Verify actual health delivery without a legacy V2 writer.
        acked = Event()

        def ack(mid, qos):
            acked.set()
            return 0

        client.ack.side_effect = ack

        raw = json.dumps(event_at(0)).encode("utf-8")

        subscriber.on_message(
            client,
            None,
            SimpleNamespace(
                topic=TOPIC,
                payload=raw,
                mid=83,
                qos=1,
                retain=False,
            ),
        )

        assert acked.wait(2), "Health delivery was not acknowledged"

        shared_store.persist_health.assert_called_once_with(
            TOPIC, raw
        )
        shared_store.persist_status.assert_not_called()
        ingress.process.assert_not_called()
        client.ack.assert_called_once_with(83, 1)
    finally:
        subscriber.stop()


def test_shared_c5_store_persists_health_and_same_observation_status_before_ack(monkeypatch, caplog):
    from hashlib import sha256

    from ditto.c5_ditto_store import C5HealthStore
    from test_v2_ditto_writer import FEATURE_PATH, PROPERTIES_PATH

    http = DittoHTTP()
    legacy_request = Mock(side_effect=AssertionError("V2 delivery reached the legacy writer"))
    config = DittoConfig("http://ditto.invalid", "fixture", "fixture")
    ingress = Ingress(DittoWriter(config, request=legacy_request))
    shared_store = C5HealthStore(config, initial_sessions={TARGET: "session-1"},
                                 max_observations=3, request=http)
    client = Mock()
    client.subscribe.side_effect = [(0, 11), (0, 12), (0, 13)]
    entered, release = (Event(), Event()), (Event(), Event())
    acked = {mid: Event() for mid in (81, 82, 83)}
    snapshots = []
    workers = []
    retry_returns = []
    retry_returns_at_ack = []

    def hold_put(index):
        workers.append(current_thread())
        entered[index].set()
        assert release[index].wait(5), "test did not release the conditional PUT"

    def ack(mid, qos):
        snapshots.append((mid, qos, deepcopy(http.twins)))
        if mid == 83:
            retry_returns_at_ack.append(tuple(retry_returns))
        acked[mid].set()
        return 0

    client.ack.side_effect = ack
    http.before_put.extend([lambda: hold_put(0), lambda: hold_put(1)])
    subscriber = Subscriber(ingress, MqttConfig(), client=client,
                            status_store=shared_store, require_shared_store=True)
    queue = subscriber._queues[TARGET]
    queue.put_nowait = Mock(wraps=queue.put_nowait)

    def deliver(topic, raw, mid):
        client.on_message(client, None, SimpleNamespace(
            topic=topic, payload=raw, mid=mid, qos=1, retain=False,
        ))

    try:
        client.on_connect(client, None, {}, 0, None)
        assert client.subscribe.call_args_list == [
            ((topic,), {"qos": 1}) for topic in ("sdv/+/health", "sdv/+/v2/health", "sdv/+/v2/status")
        ]
        for mid in (11, 12, 13):
            client.on_subscribe(client, None, mid, [1], None)

        event = event_at(0, health="CRITICAL", faults=["LIDAR_OBSTRUCTION"],
                         recoveryState="IN_PROGRESS",
                         recoveryStartedAt=event_at(0)["sourceTimestamp"])
        assert event["vehicleId"] == TARGET == "vehicle-003"
        health_raw = json.dumps(event, indent=2).encode("utf-8")
        accepted = fingerprint_envelope(TOPIC, health_raw)
        before = deepcopy(http.twins)
        deliver(TOPIC, health_raw, 81)
        assert entered[0].wait(2), "health PUT did not reach Ditto"
        client.ack.assert_not_called()
        assert http.twins == before
        release[0].set()
        assert acked[81].wait(2), "health persistence did not trigger a PUBACK"

        committed_health = deepcopy(http.twins)
        props = committed_health[TARGET]["features"]["v2"]["properties"]
        observation_ledger = deepcopy(props["_ingress"])
        ref = {"eventId": props["lastEventId"],
               **{field: props[field] for field in ("sequence", "frame", "sourceTimestamp")}}
        assert ref == {field: event[field] for field in ref}
        assert {key: value for key, value in props.items() if key != "_ingress"} == properties(event)
        assert observation_ledger["latest"] == {
            **ref, "sessionId": "session-1", "sessionGeneration": 1, "fingerprint": accepted.sha256,
        }
        assert observation_ledger["observationCount"] == 1
        assert observation_ledger["observationIds"] == {
            sha256(event["eventId"].encode("utf-8")).hexdigest(): True,
        }
        before[TARGET]["features"]["v2"] = {"properties": props}
        assert committed_health == before
        assert snapshots == [(81, 1, committed_health)]
        health_etag = http.etag(TARGET)

        status = {
            **{field: props[field] for field in (
                "schemaVersion", "vehicleId", "sessionId", "sessionGeneration", "health", "faults",
            )},
            "statusEventId": "vehicle-003-shared-store-reset",
            "statusRevision": 1,
            "evaluationTimestamp": event_at(1)["sourceTimestamp"],
            "observationRef": ref,
            "recoveryState": "NONE",
            "recoveryStartedAt": None,
            "sourceSilent": props["sourceSilent"],
        }
        status_topic = f"sdv/{TARGET}/v2/status"
        status_raw = json.dumps(status, indent=2).encode("utf-8")
        fingerprint = fingerprint_envelope(status_topic, status_raw)
        deliver(status_topic, status_raw, 82)
        assert entered[1].wait(2), "status PUT did not reach Ditto"
        client.ack.assert_called_once_with(81, 1)
        assert http.twins == committed_health
        release[1].set()
        assert acked[82].wait(2), "status persistence did not trigger a PUBACK"

        committed_status = deepcopy(committed_health)
        updated = committed_status[TARGET]["features"]["v2"]["properties"]
        updated.update(recoveryState="NONE", recoveryStartedAt=None)
        updated["_ingress"].update(statusHighWatermark=1, statusRecords={"1": {
            "idHash": sha256(status["statusEventId"].encode("utf-8")).hexdigest(),
            "fingerprint": fingerprint.sha256,
        }})
        assert http.twins == committed_status
        assert snapshots == [(81, 1, committed_health), (82, 1, committed_status)]
        status_etag = http.etag(TARGET)

        persist_status = shared_store.persist_status

        def observe_retry(topic, raw):
            result = persist_status(topic, raw)
            retry_returns.append((topic, raw, result))
            return result

        monkeypatch.setattr(shared_store, "persist_status", observe_retry)
        log_start = len(caplog.records)
        deliver(status_topic, status_raw, 83)
        assert acked[83].wait(2), "exact status retry did not trigger a PUBACK"
        assert retry_returns_at_ack == [((status_topic, status_raw, fingerprint),)], (
            "successful status reconciliation was not observed before retry PUBACK"
        )
        assert retry_returns == [(status_topic, status_raw, fingerprint)]
        _, _, reconciled = retry_returns[0]
        assert reconciled.envelope["observationRef"] == ref
        assert reconciled.envelope["statusEventId"] == status["statusEventId"]
        assert reconciled.envelope["statusRevision"] == status["statusRevision"]
        assert not any(record.msg.startswith("event_rejected") for record in caplog.records[log_start:])
        assert snapshots[-1] == (83, 1, committed_status)
        assert http.twins == committed_status and http.etag(TARGET) == status_etag
        writes = [(path, headers) for method, path, headers in http.calls if method == "PUT"]
        assert [path for path, _ in writes] == [FEATURE_PATH, PROPERTIES_PATH]
        assert writes[0][1]["If-None-Match"] == "*"
        assert writes[1][1]["If-Match"] == health_etag
        assert workers[0] is workers[1] and workers[0].name == f"ingress-{TARGET}"
        queued = [args[0] for args, _ in queue.put_nowait.call_args_list]
        generation = subscriber._generation
        assert queued == [
            (TOPIC, health_raw, 81, 1, generation, shared_store.persist_health, TARGET, event["eventId"]),
            (status_topic, status_raw, 82, 1, generation, persist_status, TARGET,
             status["statusEventId"]),
            (status_topic, status_raw, 83, 1, generation, shared_store.persist_status, TARGET,
             status["statusEventId"]),
        ]
        assert [args for args, _ in client.ack.call_args_list] == [(81, 1), (82, 1), (83, 1)]
        legacy_request.assert_not_called()
        client.publish.assert_not_called()
    finally:
        for gate in release:
            gate.set()
        subscriber.stop()


def test_health_receipt_publishes_only_after_confirmed_c5_persistence(monkeypatch):
    from ditto.c5_ditto_store import C5HealthStore
    from ditto.mqtt_ingress import MAX_PAYLOAD_BYTES, decode_json

    event = event_at(0)
    raw = json.dumps(event, indent=2).encode("utf-8")
    accepted = fingerprint_envelope(TOPIC, raw)
    assert event["vehicleId"] == TARGET == "vehicle-003"
    assert (event["sessionId"], event["sessionGeneration"]) == ("session-1", 1)
    observation_ref = {key: event[key] for key in ("eventId", "sequence", "frame", "sourceTimestamp")}
    expected_receipt = {
        "schemaVersion": "2.0.0",
        "vehicleId": TARGET,
        "sessionId": "session-1",
        "sessionGeneration": 1,
        "observationRef": observation_ref,
    }

    def verify_delivery(*, enable_receipts):
        http = DittoHTTP()
        before = deepcopy(http.twins)
        legacy_request = Mock(side_effect=AssertionError("C5 health reached the legacy writer"))
        config = DittoConfig("http://ditto.invalid", "fixture", "fixture")
        ingress = Ingress(DittoWriter(config, request=legacy_request))
        store = C5HealthStore(config, initial_sessions={TARGET: "session-1"},
                              max_observations=3, request=http)
        client = Mock()
        client.subscribe.side_effect = [(0, 11), (0, 12), (0, 13)]
        entered, release, acked, published = Event(), Event(), Event(), Event()
        results, ack_snapshots, receipt_snapshots = [], [], []

        def hold_put():
            entered.set()
            assert release.wait(5), "test did not release the health write"

        persist_health = store.persist_health

        def observe_health(topic, payload):
            result = persist_health(topic, payload)
            results.append((topic, payload, result))
            return result

        def snapshot():
            return tuple(results), deepcopy(http.twins)

        def ack(mid, qos):
            ack_snapshots.append((mid, qos, snapshot()))
            acked.set()
            return 0

        def publish_receipt(topic, payload, *, qos, retain):
            receipt_snapshots.append(snapshot())
            published.set()
            return SimpleNamespace(rc=0, mid=90)

        monkeypatch.setattr(store, "persist_health", observe_health)
        client.ack.side_effect = ack
        client.publish.side_effect = publish_receipt
        http.before_put.append(hold_put)
        options = {"receipt_publisher": client.publish} if enable_receipts else {}
        subscriber = Subscriber(ingress, MqttConfig(), client=client, status_store=store,
                                require_shared_store=True, **options)
        try:
            client.on_connect(client, None, {}, 0, None)
            for mid in (11, 12, 13):
                client.on_subscribe(client, None, mid, [1], None)
            client.on_message(client, None, SimpleNamespace(
                topic=TOPIC, payload=raw, mid=89, qos=1, retain=False,
            ))
            assert entered.wait(2), "health delivery did not reach the real C5 store"
            client.publish.assert_not_called()
            client.ack.assert_not_called()
            assert results == [] and http.twins == before
            assert "v2" not in http.twins[TARGET]["features"]

            release.set()
            assert acked.wait(2), "confirmed health persistence did not trigger PUBACK"
            if enable_receipts:
                assert published.wait(2), "confirmed health persistence did not publish a receipt"
        finally:
            release.set()
            subscriber.stop()

        committed = deepcopy(http.twins)
        props = committed[TARGET]["features"]["v2"]["properties"]
        assert {key: value for key, value in props.items() if key != "_ingress"} == properties(event)
        assert props["_ingress"]["latest"] == {
            **observation_ref, "sessionId": "session-1", "sessionGeneration": 1,
            "fingerprint": accepted.sha256,
        }
        assert props["_ingress"]["observationCount"] == 1
        assert len(http.put_headers()) == 1
        after_persistence = ((TOPIC, raw, accepted),), committed
        assert ack_snapshots == [(89, 1, after_persistence)]
        client.ack.assert_called_once_with(89, 1)
        legacy_request.assert_not_called()
        if enable_receipts:
            assert receipt_snapshots == [after_persistence]
            client.publish.assert_called_once()
            (topic, payload), kwargs = client.publish.call_args
            assert topic == "sdv/vehicle-003/v2/health/receipt"
            assert kwargs == {"qos": 1, "retain": False}
            wire = payload.encode("utf-8") if isinstance(payload, str) else payload
            assert isinstance(wire, bytes) and len(wire) <= MAX_PAYLOAD_BYTES
            assert decode_json(wire, max_bytes=MAX_PAYLOAD_BYTES) == expected_receipt
        else:
            client.publish.assert_not_called()

    verify_delivery(enable_receipts=False)
    verify_delivery(enable_receipts=True)


def test_failed_health_receipt_publish_retries_without_duplicate_ditto_write(monkeypatch, caplog):
    from ditto.c5_ditto_store import C5HealthStore
    from ditto.mqtt_ingress import MAX_PAYLOAD_BYTES, decode_json
    from test_v2_ditto_writer import FEATURE_PATH

    event = event_at(0)
    raw = json.dumps(event, indent=2).encode("utf-8")
    accepted = fingerprint_envelope(TOPIC, raw)
    expected_receipt = {
        "schemaVersion": "2.0.0",
        "vehicleId": TARGET,
        "sessionId": "session-1",
        "sessionGeneration": 1,
        "observationRef": {
            key: event[key] for key in ("eventId", "sequence", "frame", "sourceTimestamp")
        },
    }
    http = DittoHTTP()
    legacy_request = Mock(side_effect=AssertionError("C5 health reached the legacy writer"))
    config = DittoConfig("http://ditto.invalid", "fixture", "fixture")
    ingress = Ingress(DittoWriter(config, request=legacy_request))
    store = C5HealthStore(config, initial_sessions={TARGET: "session-1"},
                          max_observations=3, request=http)
    client = Mock()
    client.subscribe.side_effect = [(0, 11), (0, 12), (0, 13)]
    retry_entered, release_retry = Event(), Event()
    publish_entered, release_publish, acked = Event(), Event(), Event()
    results, local_acceptances, ack_snapshots = [], [], []
    persist_health = store.persist_health

    def observe_health(topic, payload):
        if len(results) == 1:
            retry_entered.set()
            assert release_retry.wait(5), "test did not release the durable retry"
        result = persist_health(topic, payload)
        results.append((topic, payload, result))
        return result

    def publish_receipt(topic, payload, *, qos, retain):
        if client.publish.call_count == 1:
            raise ConnectionError("fixture: local receipt publication failed")
        publish_entered.set()
        assert release_publish.wait(5), "test did not release the receipt publisher"
        local_acceptances.append((topic, payload, qos, retain))
        return SimpleNamespace(rc=0, mid=92)

    def ack(mid, qos):
        ack_snapshots.append((mid, qos, subscriber._generation, tuple(local_acceptances)))
        acked.set()
        return 0

    monkeypatch.setattr(store, "persist_health", observe_health)
    client.publish.side_effect = publish_receipt
    client.ack.side_effect = ack
    subscriber = Subscriber(ingress, MqttConfig(retry_seconds=0.001), client=client,
                            status_store=store, require_shared_store=True,
                            receipt_publisher=client.publish)
    try:
        client.on_connect(client, None, {}, 0, None)
        for mid in (11, 12, 13):
            client.on_subscribe(client, None, mid, [1], None)
        generation = subscriber._generation
        client.on_message(client, None, SimpleNamespace(
            topic=TOPIC, payload=raw, mid=91, qos=1, retain=False,
        ))
        assert retry_entered.wait(2), "receipt failure did not trigger the worker retry"
        client.publish.assert_called_once()
        client.ack.assert_not_called()
        assert not local_acceptances
        assert results == [(TOPIC, raw, accepted)]

        committed = deepcopy(http.twins)
        etag = http.etag(TARGET)
        props = committed[TARGET]["features"]["v2"]["properties"]
        assert {key: value for key, value in props.items() if key != "_ingress"} == properties(event)
        assert props["_ingress"]["latest"] == {
            **expected_receipt["observationRef"],
            "sessionId": "session-1", "sessionGeneration": 1, "fingerprint": accepted.sha256,
        }
        assert props["_ingress"]["observationCount"] == 1
        assert len(http.put_headers()) == 1

        release_retry.set()
        assert publish_entered.wait(2), "successful durable health reconciliation was not observed"
        assert results == [(TOPIC, raw, accepted)] * 2
        assert http.twins == committed and http.etag(TARGET) == etag
        assert len(http.put_headers()) == 1
        client.ack.assert_not_called()
        assert not local_acceptances

        release_publish.set()
        assert acked.wait(2), "local receipt acceptance did not release the inbound PUBACK"
        assert len(local_acceptances) == 1
        topic, payload, qos, retain = local_acceptances[0]
        assert topic == "sdv/vehicle-003/v2/health/receipt"
        assert qos == 1 and retain is False
        assert isinstance(payload, bytes) and len(payload) <= MAX_PAYLOAD_BYTES
        assert decode_json(payload, max_bytes=MAX_PAYLOAD_BYTES) == expected_receipt
        assert client.publish.call_count == 2
        assert client.publish.call_args_list[0] == client.publish.call_args_list[1]
        client.ack.assert_called_once_with(91, 1)
        assert ack_snapshots == [(91, 1, generation, tuple(local_acceptances))]
        assert http.twins == committed and http.etag(TARGET) == etag
        assert [path for method, path, _ in http.calls if method == "PUT"] == [FEATURE_PATH]
        assert not any(record.msg.startswith("event_rejected") for record in caplog.records)
        legacy_request.assert_not_called()
    finally:
        release_retry.set()
        release_publish.set()
        subscriber.stop()


def test_unresolved_health_persistence_produces_no_receipt_or_puback(monkeypatch, caplog):
    import requests

    from ditto.c5_ditto_store import C5HealthStore
    from ditto.v1_writer import DittoError
    from test_v2_ditto_writer import FEATURE_PATH, THING_PATH

    event = event_at(0)
    raw = json.dumps(event, indent=2).encode("utf-8")
    assert (event["vehicleId"], event["sessionId"], event["sessionGeneration"]) == (
        TARGET, "session-1", 1,
    )
    http = DittoHTTP()
    before, etag = deepcopy(http.twins), http.etag(TARGET)
    legacy_request = Mock(side_effect=AssertionError("C5 health reached the legacy writer"))
    config = DittoConfig("http://ditto.invalid", "fixture", "fixture")
    ingress = Ingress(DittoWriter(config, request=legacy_request))
    store = C5HealthStore(config, initial_sessions={TARGET: "session-1"},
                          max_observations=3, request=http)
    persist_health = store.persist_health
    status = Mock(wraps=store.persist_status)
    client = Mock()
    client.subscribe.side_effect = [(0, 11), (0, 12), (0, 13)]
    retry_entered, release_retry = Event(), Event()
    calls, errors, results = [], [], []

    def timeout_before_commit():
        raise requests.Timeout("fixture: health PUT timed out before commit")

    def observe_health(topic, payload):
        calls.append((topic, payload))
        if len(calls) > 1:
            retry_entered.set()
            assert release_retry.wait(5), "test did not release the health retry"
        try:
            result = persist_health(topic, payload)
        except DittoError as error:
            errors.append(error.code)
            raise
        results.append(result)
        return result

    http.before_put.extend((timeout_before_commit, timeout_before_commit))
    monkeypatch.setattr(store, "persist_health", observe_health)
    monkeypatch.setattr(store, "persist_status", status)
    client.disconnect.side_effect = release_retry.set
    subscriber = Subscriber(ingress, MqttConfig(retry_seconds=0.001), client=client,
                            status_store=store, require_shared_store=True,
                            receipt_publisher=client.publish)
    try:
        client.on_connect(client, None, {}, 0, None)
        for mid in (11, 12, 13):
            client.on_subscribe(client, None, mid, [1], None)
        client.on_message(client, None, SimpleNamespace(
            topic=TOPIC, payload=raw, mid=93, qos=1, retain=False,
        ))
        assert retry_entered.wait(2), "unresolved health write did not enter the worker retry"
        assert calls == [(TOPIC, raw), (TOPIC, raw)]
        assert errors == ["C5_WRITE_UNRESOLVED"]
        assert results == []
        assert len(http.put_headers()) == 1
        methods_and_paths = [(method, path) for method, path, _ in http.calls]
        put_index = methods_and_paths.index(("PUT", FEATURE_PATH))
        assert ("GET", THING_PATH) in methods_and_paths[put_index + 1:]
        assert http.twins == before and http.etag(TARGET) == etag
        assert "v2" not in http.twins[TARGET]["features"]
        assert any(record.msg.startswith("persistence_pending")
                   and "C5_WRITE_UNRESOLVED" in record.getMessage()
                   for record in caplog.records)
    finally:
        # stop() sets the shutdown flag before disconnect releases the retry gate.
        subscriber.stop()

    client.publish.assert_not_called()
    client.ack.assert_not_called()
    legacy_request.assert_not_called()
    status.assert_not_called()
    assert not any(record.msg.startswith("event_rejected") for record in caplog.records)
    assert http.twins == before and http.etag(TARGET) == etag


def test_health_receipt_reconnect_does_not_ack_reused_packet_before_new_persistence():
    from ditto.c5_ditto_store import C5HealthStore
    from ditto.mqtt_ingress import decode_json

    old, new = event_at(0), event_at(1)
    old_raw, new_raw = (json.dumps(event, indent=2).encode("utf-8") for event in (old, new))
    http = DittoHTTP()
    config = DittoConfig("http://ditto.invalid", "fixture", "fixture")
    legacy_request = Mock(side_effect=AssertionError("C5 health reached the legacy writer"))
    ingress = Ingress(DittoWriter(config, request=legacy_request))
    store = C5HealthStore(config, initial_sessions={TARGET: "session-1"},
                          max_observations=3, request=http)
    client = Mock()
    client.subscribe.side_effect = [(0, mid) for mid in (11, 12, 13, 21, 22, 23)]
    old_entered, new_entered = Event(), Event()
    release_old, release_new, acked = Event(), Event(), Event()
    publications, acks = [], []

    def hold_put(entered, release):
        entered.set()
        assert release.wait(5), "test did not release the health PUT"

    http.before_put.extend((
        lambda: hold_put(old_entered, release_old),
        lambda: hold_put(new_entered, release_new),
    ))

    def latest():
        return deepcopy(http.twins[TARGET]["features"]["v2"]["properties"]["_ingress"]["latest"])

    def publish(topic, payload, *, qos, retain):
        publications.append((topic, decode_json(payload), qos, retain, latest()))
        return SimpleNamespace(rc=0)

    def ack(mid, qos):
        acks.append((mid, qos, subscriber._generation, latest()))
        acked.set()
        return 0

    client.publish.side_effect = publish
    client.ack.side_effect = ack
    subscriber = Subscriber(ingress, MqttConfig(), client=client, status_store=store,
                            require_shared_store=True, receipt_publisher=client.publish)

    def connect(*mids):
        client.on_connect(client, None, {}, 0, None)
        for mid in mids:
            client.on_subscribe(client, None, mid, [1], None)
        return subscriber._generation

    def deliver(payload):
        client.on_message(client, None, SimpleNamespace(
            topic=TOPIC, payload=payload, mid=71, qos=1, retain=False,
        ))

    def expected(event, raw):
        reference = {key: event[key] for key in ("eventId", "sequence", "frame", "sourceTimestamp")}
        session = {"sessionId": "session-1", "sessionGeneration": 1}
        receipt = {"schemaVersion": "2.0.0", "vehicleId": TARGET,
                   **session, "observationRef": reference}
        persisted = {**reference, **session, "fingerprint": fingerprint_envelope(TOPIC, raw).sha256}
        return f"sdv/{TARGET}/v2/health/receipt", receipt, 1, False, persisted

    old_receipt, new_receipt = expected(old, old_raw), expected(new, new_raw)
    try:
        generation_a = connect(11, 12, 13)
        deliver(old_raw)
        assert old_entered.wait(2), "old delivery did not reach the C5 health PUT"
        assert "v2" not in http.twins[TARGET]["features"]
        client.publish.assert_not_called()
        client.ack.assert_not_called()

        client.on_disconnect(client, None, {}, 1, None)
        generation_b = connect(21, 22, 23)
        assert generation_b > generation_a
        deliver(new_raw)
        assert not new_entered.is_set()
        client.publish.assert_not_called()
        client.ack.assert_not_called()

        release_old.set()
        assert new_entered.wait(2), "new delivery did not reach its own C5 health PUT"
        client.ack.assert_not_called()
        assert latest() == old_receipt[-1]
        delayed = list(publications)
        assert delayed in ([], [old_receipt])
        assert client.publish.call_count == len(delayed)

        release_new.set()
        assert acked.wait(2), "new delivery did not receive a PUBACK after persistence"
    finally:
        release_old.set()
        release_new.set()
        subscriber.stop()

    client.ack.assert_called_once_with(71, 1)
    assert acks == [(71, 1, generation_b, new_receipt[-1])]
    assert publications == delayed + [new_receipt]
    assert client.publish.call_count == len(publications)
    assert latest() == new_receipt[-1]
    assert len(http.put_headers()) == 2
    legacy_request.assert_not_called()


def test_superseded_health_replay_cannot_regenerate_receipt(monkeypatch, caplog):
    from ditto.c5_ditto_store import C5HealthStore
    from ditto.mqtt_ingress import EventError, decode_json

    old, new = event_at(0), event_at(1)
    old_raw, new_raw = (json.dumps(event, indent=2).encode("utf-8") for event in (old, new))
    http = DittoHTTP()
    config = DittoConfig("http://ditto.invalid", "fixture", "fixture")
    legacy_request = Mock(side_effect=AssertionError("C5 health reached the legacy writer"))
    ingress = Ingress(DittoWriter(config, request=legacy_request))
    store = C5HealthStore(config, initial_sessions={TARGET: "session-1"},
                          max_observations=3, request=http)
    persist_health = store.persist_health
    status = Mock(wraps=store.persist_status)
    calls, results, rejections, receipts = [], [], [], []

    def observe_health(topic, raw):
        calls.append((topic, raw))
        try:
            result = persist_health(topic, raw)
        except EventError as error:
            rejections.append(error.code)
            raise
        results.append(result)
        return result

    monkeypatch.setattr(store, "persist_health", observe_health)
    monkeypatch.setattr(store, "persist_status", status)
    client = Mock()
    client.subscribe.side_effect = [(0, 11), (0, 12), (0, 13)]
    acknowledged = {mid: Event() for mid in (81, 82, 83)}

    def publish(topic, payload, *, qos, retain):
        receipts.append((topic, decode_json(payload), qos, retain))
        return SimpleNamespace(rc=0)

    def ack(mid, qos):
        acknowledged[mid].set()
        return 0

    client.publish.side_effect = publish
    client.ack.side_effect = ack
    subscriber = Subscriber(ingress, MqttConfig(), client=client, status_store=store,
                            require_shared_store=True, receipt_publisher=client.publish)

    def deliver(payload, mid):
        client.on_message(client, None, SimpleNamespace(
            topic=TOPIC, payload=payload, mid=mid, qos=1, retain=False,
        ))
        assert acknowledged[mid].wait(2), f"delivery {mid} did not reach its ACK outcome"

    def latest():
        return http.twins[TARGET]["features"]["v2"]["properties"]["_ingress"]["latest"]

    try:
        client.on_connect(client, None, {}, 0, None)
        for mid in (11, 12, 13):
            client.on_subscribe(client, None, mid, [1], None)

        for mid, event, raw in ((81, old, old_raw), (82, new, new_raw)):
            deliver(raw, mid)
            accepted = fingerprint_envelope(TOPIC, raw)
            reference = {key: event[key] for key in (
                "eventId", "sequence", "frame", "sourceTimestamp",
            )}
            session = {"sessionId": "session-1", "sessionGeneration": 1}
            assert results[-1] == accepted
            assert latest() == {**reference, **session, "fingerprint": accepted.sha256}
            assert receipts[-1] == (
                f"sdv/{TARGET}/v2/health/receipt",
                {"schemaVersion": "2.0.0", "vehicleId": TARGET,
                 **session, "observationRef": reference},
                1, False,
            )
            assert len(http.put_headers()) == len(receipts) == mid - 80

        committed, etag, current = deepcopy(http.twins), http.etag(TARGET), deepcopy(latest())
        published, successful = deepcopy(receipts), list(results)
        writes = deepcopy(http.put_headers())
        assert rejections == []

        deliver(old_raw, 83)
        assert calls == [(TOPIC, old_raw), (TOPIC, new_raw), (TOPIC, old_raw)]
        assert rejections == ["EVENT_ID_CONFLICT"]
        assert results == successful
        assert [record.args for record in caplog.records
                if record.msg.startswith("event_rejected")] == [
            ("EVENT_ID_CONFLICT", TOPIC, TARGET, old["eventId"]),
        ]
    finally:
        subscriber.stop()

    assert [args for args, _ in client.ack.call_args_list] == [(81, 1), (82, 1), (83, 1)]
    assert receipts == published and client.publish.call_count == 2
    assert http.put_headers() == writes
    assert http.twins == committed and http.etag(TARGET) == etag
    assert latest() == current and current["eventId"] == new["eventId"]
    legacy_request.assert_not_called()
    status.assert_not_called()


@pytest.mark.parametrize("confirmed_capacity", [True, False], ids=["capacity", "uncertain"])
def test_status_capacity_rejection_and_uncertain_write_preserve_queue_order(confirmed_capacity, caplog):
    from ditto.mqtt_ingress import WatermarkError
    from ditto.v1_writer import DittoError
    from test_c5_ditto_store import saved, send, store

    http = DittoHTTP()
    writer = store(http)
    accepted = send(writer)
    event = accepted.envelope
    before = deepcopy(http.twins)
    before_etag = http.etag(TARGET)
    capacity_limited = store(http, max_metadata_bytes=1)
    topic = f"sdv/{TARGET}/v2/status"
    status = {
        **{field: event[field] for field in (
            "schemaVersion", "vehicleId", "sessionId", "sessionGeneration", "health", "faults",
        )},
        "statusEventId": "status-first",
        "statusRevision": 1,
        "evaluationTimestamp": event["sourceTimestamp"],
        "observationRef": {field: event[field] for field in ("eventId", "sequence", "frame", "sourceTimestamp")},
        "recoveryState": "NONE",
        "recoveryStartedAt": None,
        "sourceSilent": True,
    }
    first = json.dumps(status).encode()
    later = json.dumps(dict(status, statusEventId="status-later", statusRevision=2)).encode()
    next_attempt, release, finished = Event(), Event(), Event()
    attempts, outcomes = [], []

    def persist_status(delivery_topic, payload):
        attempts.append(payload)
        if len(attempts) == 2:
            next_attempt.set()
            assert release.wait(5), "test did not release persistence"
        if payload == first and confirmed_capacity:
            try:
                return capacity_limited.persist_status(delivery_topic, payload)
            except WatermarkError as error:
                outcomes.append(error.args)
                raise
        if len(attempts) == 1:
            outcomes.append(("C5_WRITE_UNRESOLVED",))
            raise DittoError("C5_WRITE_UNRESOLVED")
        return writer.persist_status(delivery_topic, payload)

    client = Mock()
    client.subscribe.side_effect = [(0, 11), (0, 12), (0, 13)]

    def ack(mid, qos):
        if mid == 95:
            finished.set()
        return 0

    client.ack.side_effect = ack
    health_request = Mock(side_effect=AssertionError("status reached the legacy health writer"))
    ingress = Ingress(DittoWriter(DittoConfig("http://ditto.invalid", "fixture", "fixture"),
                                  request=health_request))
    subscriber = Subscriber(ingress, MqttConfig(retry_seconds=0.001), client=client,
                            status_store=SimpleNamespace(persist_status=persist_status))
    try:
        client.on_connect(client, None, {}, 0, None)
        for mid in (11, 12, 13):
            client.on_subscribe(client, None, mid, [1], None)
        for mid, wire in ((94, first), (95, later)):
            client.on_message(client, None, SimpleNamespace(
                topic=topic, payload=wire, mid=mid, qos=1, retain=False,
            ))

        assert next_attempt.wait(2), "worker did not reach the next persistence attempt"
        assert http.twins == before and http.etag(TARGET) == before_etag
        assert len(http.put_headers()) == 1
        if confirmed_capacity:
            assert outcomes == [("C5_REPLAY_CAPACITY",)]
            assert attempts == [first, later], "worker retried the terminal capacity rejection"
            client.ack.assert_called_once_with(94, 1)
        else:
            assert outcomes == [("C5_WRITE_UNRESOLVED",)]
            assert attempts == [first, first]
            client.ack.assert_not_called()
        release.set()
        assert finished.wait(2), "later eligible status did not complete"
    finally:
        release.set()
        subscriber.stop()

    assert attempts == ([first, later] if confirmed_capacity else [first, first, later])
    assert [call.args for call in client.ack.call_args_list] == [(94, 1), (95, 1)]
    assert len(http.put_headers()) == (2 if confirmed_capacity else 3)
    ledger = saved(http)["_ingress"]
    assert ledger["statusHighWatermark"] == 2
    assert set(ledger["statusRecords"]) == ({"2"} if confirmed_capacity else {"1", "2"})
    assert ledger["latest"]["fingerprint"] == accepted.sha256
    assert all(http.twins[vehicle] == twin for vehicle, twin in before.items() if vehicle != TARGET)
    rejections = [record.args for record in caplog.records if record.msg.startswith("event_rejected")]
    assert rejections == ([("C5_REPLAY_CAPACITY", topic, TARGET, "status-first")] if confirmed_capacity else [])
    client.publish.assert_not_called()
    health_request.assert_not_called()
