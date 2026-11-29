"""Explicit C5 acceptance entry point. The default Velocitas entry point remains V1."""

import argparse
from datetime import datetime, timezone
import logging
import os
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event, Lock
from time import monotonic

from ditto.c5_ditto_store import C5HealthStore
from ditto.c5_fingerprint import fingerprint_decoded_envelope
from ditto.mqtt_ingress import MAX_PAYLOAD_BYTES, EventError, Ingress, decode_json
from ditto.mqtt_subscriber import MqttConfig, Subscriber, create_client
from ditto.v1_writer import DittoConfig, DittoWriter
from scripts.v2_dev.contract import ContractError, validate


LOG = logging.getLogger(__name__)
_TICK = 0.1
_ACK_TIMEOUT = 15
_HEALTH_FIELDS = {"health", "faults", "recoveryState", "recoveryStartedAt", "sourceSilent"}


def _companion(topic, event):
    validate(event, topic)
    if _HEALTH_FIELDS.intersection(event):
        raise ValueError("companion cannot supply health decisions")
    lidar = event["lidar"]
    if not lidar["sensorAvailable"]:
        health, faults = "CRITICAL", ["LIDAR_SENSOR_FAILURE"]
    elif lidar["distanceMeters"] <= 10:
        health = "CRITICAL" if lidar["distanceMeters"] <= 5 else "WARNING"
        faults = ["LIDAR_OBSTRUCTION"]
    else:
        health, faults = "HEALTHY", []
    # Reuse the strict health schema for the shared companion fields.
    fingerprint_decoded_envelope(topic.removesuffix("/observations") + "/health", dict(
        event, health=health, faults=faults, recoveryState="NONE",
        recoveryStartedAt=None, sourceSilent=False,
    ))
    return event


class ProducerMqtt:
    """Bridge one producer to its exact observation and receipt subscriptions."""

    def __init__(self, producer, client, vehicle):
        self.producer = producer
        self.client = client
        prefix = f"sdv/{vehicle}/v2"
        self.observations = prefix + "/observations"
        self.receipts = prefix + "/health/receipt"
        self.ready = Event()
        self.failed = Event()
        self._lock = Lock()
        self._mid = None
        self._generation = 0
        self._queue = Queue(maxsize=256)
        self._health_due = 0
        self._health_delay = 1
        self._status_due = 0
        self._status_inflight = None
        client.on_connect = self.on_connect
        client.on_disconnect = self.on_disconnect
        client.on_subscribe = self.on_subscribe
        client.on_message = self.on_message

    def on_connect(self, client, userdata, flags, reason_code, properties):
        with self._lock:
            self.ready.clear()
            self._generation += 1
            self._mid = None
            if reason_code != 0:
                self.failed.set()
                return
            result, self._mid = client.subscribe([(self.observations, 1), (self.receipts, 1)])
            if result != 0:
                self.failed.set()

    def on_disconnect(self, client, userdata, flags, reason_code, properties):
        with self._lock:
            self.ready.clear()
            self._mid = None
            self._generation += 1

    def on_subscribe(self, client, userdata, mid, reasons, properties):
        with self._lock:
            if mid != self._mid:
                return
            if len(reasons) != 2 or any(reason != 1 for reason in reasons):
                self.failed.set()
                return
            self.ready.set()

    def on_message(self, client, userdata, message):
        with self._lock:
            if (not self.ready.is_set() or message.topic not in (self.observations, self.receipts)
                    or message.qos != 1 or message.retain):
                return
            try:
                wire = bytes(message.payload[:MAX_PAYLOAD_BYTES + 1])
                self._queue.put_nowait((self._generation, message.topic, wire, monotonic()))
            except Full:
                self.failed.set()

    def tick(self, now, utc):
        if self.failed.is_set():
            raise RuntimeError("MQTT connection, subscription, or queue failed")
        with self._lock:
            if not self.ready.is_set():
                return
            generation = self._generation

        # Keep each tick bounded so observation floods do not starve timers.
        for _ in range(16):
            try:
                received_generation, topic, wire, received = self._queue.get_nowait()
            except Empty:
                break
            if received_generation != generation:
                continue
            if topic == self.receipts:
                self.producer.receive_receipt(topic, wire, qos=1, retain=False)
                continue
            event = None
            try:
                event = decode_json(wire, max_bytes=MAX_PAYLOAD_BYTES)
                _companion(topic, event)
                if self.producer.queue_observation(event, evaluation_timestamp=utc, received_at=received):
                    self._health_due, self._health_delay = now, 1
            except (ContractError, EventError, ValueError, RecursionError, OverflowError):
                LOG.warning("Rejected invalid V2 observation on configured subscription")
                self.producer.reject_observation(event, evaluation_timestamp=utc)

        self.producer.evaluate_silence(evaluation_timestamp=utc, now=now)

        def publish(topic, payload, *, qos, retain):
            with self._lock:
                if self.failed.is_set() or not self.ready.is_set() or generation != self._generation:
                    raise ConnectionError("MQTT generation changed")
                info = self.client.publish(topic, payload, qos=qos, retain=retain)
            if info.rc != 0:
                raise ConnectionError("local MQTT publication was not accepted")
            return info

        if now >= self._health_due:
            try:
                self.producer.publish_pending_health(publish)
            except ConnectionError:
                pass
            finally:
                self._health_due = now + self._health_delay
                self._health_delay = min(self._health_delay * 2, 16)

        if self._status_inflight is not None:
            wire, info, deadline = self._status_inflight
            if info.is_published():
                self.producer.acknowledge_status_transport(wire)
                self._status_inflight = None
            elif now >= deadline:
                self._status_inflight = None
        if self._status_inflight is None and now >= self._status_due:
            self._status_due = now + 1

            def send_status(topic, wire, *, qos, retain):
                self._status_inflight = (wire, publish(topic, wire, qos=qos, retain=retain), now + _ACK_TIMEOUT)

            try:
                self.producer.publish_pending_status(send_status)
            except ConnectionError:
                pass


def _required(name):
    value = os.environ.get(name)
    if not value or not value.strip():
        raise ValueError(f"{name} must be supplied")
    return value


def _settings():
    from v2_receipt_gate import HealthReceiptGate
    if os.environ.get("SDV_V2_ACCEPTANCE") != "1":
        raise ValueError("SDV_V2_ACCEPTANCE=1 is required for this separate acceptance launcher")
    _required("SDV_V2_APPROVAL_REFERENCE")
    for name in ("HOST", "PORT", "CLIENT_ID", "USERNAME", "PASSWORD", "TLS_CA"):
        _required("SDV_MQTT_" + name)
    # This file is a deployment input from the session authority. It is not
    # an authentication protocol and the launcher never creates authorizations.
    with Path(_required("SDV_V2_SESSIONS_FILE")).open("rb") as handle:
        sessions = decode_json(handle.read(MAX_PAYLOAD_BYTES + 1), max_bytes=MAX_PAYLOAD_BYTES)
    if type(sessions) is not dict or not sessions:
        raise ValueError("a nonempty generation-1 authorization manifest is required")
    for vehicle, entry in sessions.items():
        if (type(entry) is not dict or entry.keys() != {"sessionId", "sessionGeneration"}
                or type(entry["sessionGeneration"]) is not int or entry["sessionGeneration"] != 1):
            raise ValueError("the C5 store requires provisioned initial generation 1")
        HealthReceiptGate(vehicle_id=vehicle, session_id=entry["sessionId"], session_generation=1)
    return MqttConfig.from_env(), sessions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=("provision", "producer", "ingress"))
    options = parser.parse_args()
    config, sessions = _settings()
    logging.basicConfig(level=logging.INFO)

    if options.role == "ingress":
        for name in ("BASE_URL", "USERNAME", "PASSWORD"):
            _required("SDV_DITTO_" + name)
        ditto = DittoConfig.from_env()
        max_observations = int(_required("SDV_V2_MAX_OBSERVATIONS"))
        if max_observations < 1:
            raise ValueError("SDV_V2_MAX_OBSERVATIONS must be positive")
        store = C5HealthStore(
            ditto, initial_sessions={vehicle: entry["sessionId"] for vehicle, entry in sessions.items()},
            max_observations=max_observations,
            max_metadata_bytes=int(_required("SDV_V2_MAX_METADATA_BYTES")),
        )
        client = create_client(config)
        subscriber = Subscriber(Ingress(DittoWriter(ditto)), config, client=client,
                                status_store=store, require_shared_store=True,
                                receipt_publisher=client.publish)
        try:
            subscriber.run()
        except KeyboardInterrupt:
            pass
        return

    from v2_producer import V2Producer
    vehicle = _required("SDV_V2_VEHICLE_ID")
    if vehicle not in sessions:
        raise ValueError("configured vehicle has no externally provisioned initial session")
    identity = dict(vehicle_id=vehicle, session_id=sessions[vehicle]["sessionId"], session_generation=1)
    path = _required("SDV_V2_OUTBOX")
    if options.role == "provision":
        V2Producer.provision(path, **identity)
        return
    producer = V2Producer(path, **identity)
    client = create_client(config)
    client.manual_ack_set(False)
    # Receipts and observations are acknowledged by Paho; the durable outbox
    # regenerates a lost receipt by retrying the original health publication.
    client.username_pw_set(config.username, config.password)
    client.tls_set(ca_certs=config.tls_ca)
    client.reconnect_delay_set(min_delay=1, max_delay=16)
    bridge = ProducerMqtt(producer, client, identity["vehicle_id"])
    client.connect_async(config.host, config.port, config.keepalive)
    client.loop_start()
    try:
        deadline = monotonic() + _ACK_TIMEOUT
        while not bridge.ready.wait(_TICK):
            if bridge.failed.is_set():
                raise RuntimeError("MQTT connection or required subscription rejected")
            if monotonic() >= deadline:
                raise RuntimeError("MQTT connection or required SUBACK timed out")
        while not bridge.failed.wait(_TICK):
            bridge.tick(monotonic(), datetime.now(timezone.utc).isoformat())
        raise RuntimeError("MQTT connection, subscription, or queue failed")
    except KeyboardInterrupt:
        pass
    finally:
        client.disconnect()
        client.loop_stop()


if __name__ == "__main__":
    main()
