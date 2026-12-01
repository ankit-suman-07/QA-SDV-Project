"""MQTT 3.1.1 transport for B1. Instantiate with B2's TwinWriter adapter."""
from dataclasses import dataclass, field
import logging
import math
import os
from queue import Empty, Full, Queue
from threading import Event, Lock, Thread

from ditto.mqtt_ingress import (MAX_PAYLOAD_BYTES, EventError, V2_VEHICLES, VEHICLES,
                                WatermarkError, decode_event, decode_v2_health, encode_json,
                                is_v2_health_topic)

LOG = logging.getLogger(__name__)
_V1_HEALTH_FILTER = 'sdv/+/health'
_V2_HEALTH_FILTER = 'sdv/+/v2/health'
_V2_STATUS_FILTER = 'sdv/+/v2/status'


@dataclass(frozen=True)
class MqttConfig:
    host: str = 'localhost'
    port: int = 1883
    client_id: str = 'sdv-v1-twin-ingress'
    username: str | None = None
    password: str | None = field(default=None, repr=False)
    tls_ca: str | None = None
    keepalive: int = 60
    queue_size: int = 100
    retry_seconds: float = 1.0

    def __post_init__(self):
        if not self.host.strip() or not self.client_id.strip():
            raise ValueError('MQTT host and stable client ID are required')
        if not 1 <= self.port <= 65535 or self.keepalive <= 0 or self.queue_size <= 0:
            raise ValueError('invalid MQTT port, keepalive or queue size')
        if not math.isfinite(self.retry_seconds) or self.retry_seconds <= 0:
            raise ValueError('retry seconds must be finite and positive')
        if self.password is not None and self.username is None:
            raise ValueError('MQTT password requires username')

    @classmethod
    def from_env(cls, environ=None):
        env = os.environ if environ is None else environ
        return cls(host=env.get('SDV_MQTT_HOST', 'localhost'),
                   port=int(env.get('SDV_MQTT_PORT', '1883')),
                   client_id=env.get('SDV_MQTT_CLIENT_ID', 'sdv-v1-twin-ingress'),
                   username=env.get('SDV_MQTT_USERNAME'), password=env.get('SDV_MQTT_PASSWORD'),
                   tls_ca=env.get('SDV_MQTT_TLS_CA'),
                   keepalive=int(env.get('SDV_MQTT_KEEPALIVE', '60')),
                   queue_size=int(env.get('SDV_MQTT_QUEUE_SIZE', '100')),
                   retry_seconds=float(env.get('SDV_MQTT_RETRY_SECONDS', '1')))


def create_client(config):
    # Lazy import keeps domain tests and existing legacy paths dependency-free.
    import paho.mqtt.client as mqtt
    return mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                       client_id=config.client_id, clean_session=False,
                       protocol=mqtt.MQTTv311, manual_ack=True)


class Subscriber:
    """Bounded per-vehicle workers and explicit persistence-gated MQTT ACKs.

    Reconnects use the same persistent broker session and always resubscribe.
    A failing downstream is retried at retry_seconds without ACK or watermark
    advancement. Another vehicle continues independently. Queue overflow is a
    visible fatal stop, leaving work unacknowledged for broker replay on restart.
    Status dispatch is opt-in. Production use requires a shared durable
    health/status store and the same authorized sessions.
    Never run two subscribers/writers for the same individual twins.
    """

    def __init__(self, ingress, config=None, *, client=None,
                 status_store=None, require_shared_store=False, receipt_publisher=None):

        if receipt_publisher is not None:
            if not require_shared_store or not callable(receipt_publisher):
                raise ValueError("receipt_publisher requires a callable and require_shared_store")

        if require_shared_store:
            if status_store is None:
                raise ValueError(
                    "require_shared_store requires status_store"
                )

            if not callable(getattr(status_store, "persist_health", None)):
                raise ValueError(
                    "require_shared_store requires persist_health"
                )

            if not callable(getattr(status_store, "persist_status", None)):
                raise ValueError(
                    "require_shared_store requires persist_status"
                )

        self.ingress = ingress
        self._status_store = status_store
        self._receipt_publisher = receipt_publisher
        self.config = config or MqttConfig.from_env()
        self.client = client if client is not None else create_client(self.config)
        self._stopping = Event()
        self._session_lock = Lock()
        self._generation = 0
        self._connected = False
        self._fatal = None
        self._subscription_mids = {}
        self._subscription_state = {}
        self._v2_enabled = bool(
            getattr(ingress, 'supports_v2', False)
            or require_shared_store
        )
        vehicles = V2_VEHICLES if self._v2_enabled or status_store is not None else VEHICLES
        self._queues = {vehicle: Queue(self.config.queue_size) for vehicle in vehicles}
        self.client.manual_ack_set(True)
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)
        if self.config.username is not None:
            self.client.username_pw_set(self.config.username, self.config.password)
        if self.config.tls_ca:
            self.client.tls_set(ca_certs=self.config.tls_ca)
        self.client.on_connect = self.on_connect
        self.client.on_disconnect = self.on_disconnect
        self.client.on_subscribe = self.on_subscribe
        self.client.on_message = self.on_message
        self._threads = [Thread(target=self._worker, args=(queue,), daemon=True,
                                name=f'ingress-{vehicle}')
                         for vehicle, queue in self._queues.items()]
        for thread in self._threads:
            thread.start()

    def _fail(self, code):
        LOG.error('mqtt_failure code=%s', code)
        self._fatal = code
        self._stopping.set()
        with self._session_lock:
            self._connected = False
            self._generation += 1
        self.client.disconnect()

    def on_connect(self, client, userdata, flags, reason_code, properties):
        if self._stopping.is_set():
            client.disconnect()
            return
        with self._session_lock:
            self._generation += 1
            self._connected = reason_code == 0
            self._subscription_mids.clear()
            self._subscription_state.clear()
        if reason_code != 0:
            LOG.warning('mqtt_connection_rejected')
            return
        topics = [_V1_HEALTH_FILTER]
        if self._v2_enabled:
            topics.append(_V2_HEALTH_FILTER)
        if self._status_store is not None:
            topics.append(_V2_STATUS_FILTER)
        for topic in topics:
            result, mid = client.subscribe(topic, qos=1)
            if result != 0:
                if topic == _V1_HEALTH_FILTER:
                    self._fail('SUBSCRIBE_FAILED')
                    return
                with self._session_lock:
                    self._subscription_state[topic] = 'denied'
                LOG.warning('mqtt_subscription_failed topic=%s result=%s', topic, result)
                continue
            with self._session_lock:
                self._subscription_mids[mid] = topic
                self._subscription_state[topic] = 'pending'

    def on_subscribe(self, client, userdata, mid, reason_codes, properties):
        # Each MQTT 3.1.1 SUBSCRIBE above contains one filter. Paho v2 passes
        # the packet ID and the ordered list of results for that packet.
        granted = len(reason_codes or ()) == 1 and reason_codes[0] == 1
        with self._session_lock:
            topic = self._subscription_mids.pop(mid, None)
            if topic is not None:
                self._subscription_state[topic] = 'granted' if granted else 'denied'
        if topic is None and (self._v2_enabled or self._status_store is not None):
            LOG.warning('mqtt_unmatched_suback mid=%s', mid)
        elif granted:
            if topic is not None:
                LOG.info('mqtt_subscription_granted topic=%s qos=1', topic)
        elif topic in (_V2_HEALTH_FILTER, _V2_STATUS_FILTER):
            LOG.warning('mqtt_subscription_denied topic=%s results=%s', topic, reason_codes)
        else:
            self._fail('SUBSCRIBE_QOS_REJECTED')

    def on_disconnect(self, client, userdata, flags, reason_code, properties):
        with self._session_lock:
            self._connected = False
            self._generation += 1
            self._subscription_mids.clear()
            self._subscription_state.clear()
        if not self._stopping.is_set():
            LOG.warning('mqtt_disconnected reconnect_pending=true')

    def _ack(self, mid, qos, generation):
        failed = False
        with self._session_lock:
            if self._connected and generation == self._generation and qos == 1:
                failed = self.client.ack(mid, qos) != 0
        if failed:
            self._fail('ACK_FAILED')

    def on_message(self, client, userdata, message):
        if self._stopping.is_set():
            return
        with self._session_lock:
            generation = self._generation
            v2_denied = self._subscription_state.get(_V2_HEALTH_FILTER) == 'denied'
            status_denied = self._subscription_state.get(_V2_STATUS_FILTER) == 'denied'
        topic = message.topic
        try:
            if message.retain or message.qos != 1:
                raise EventError('INVALID_MQTT_DELIVERY')
            if isinstance(topic, str) and topic.endswith('/v2/status'):
                if self._status_store is None or status_denied:
                    raise EventError('V2_SUBSCRIPTION_UNAVAILABLE')
                from ditto.c5_fingerprint import fingerprint_envelope

                event = fingerprint_envelope(topic, message.payload).envelope
                event_id = event['statusEventId']
                persist = self._status_store.persist_status

            else:
                decoder = decode_event
                persist = self.ingress.process

                if is_v2_health_topic(topic):
                    if not self._v2_enabled or v2_denied:
                        raise EventError('V2_SUBSCRIPTION_UNAVAILABLE')

                    decoder = decode_v2_health

                    shared_health_persist = getattr(
                        self._status_store, 'persist_health', None
                    )
                    if callable(shared_health_persist):
                        persist = shared_health_persist

                event = decoder(topic, message.payload)
                event_id = event['eventId']

        except EventError as error:
            LOG.warning('event_rejected code=%s topic=%r vehicle=%r event=%r',
                        error.code, message.topic, error.vehicle_id, error.event_id)
            self._ack(message.mid, message.qos, generation)
            return
        # Enqueue only validated, size-limited input; never block the network loop.
        try:
            vehicle = event['vehicleId']
            self._queues[vehicle].put_nowait(
                (topic, bytes(message.payload), message.mid, message.qos, generation,
                 persist, vehicle, event_id))
        except Full:
            self._fail('QUEUE_FULL')

    def _publish_health_receipt(self, persisted):
        """Queue the proposed receipt through an explicitly injected publisher."""
        event = persisted.envelope
        receipt = {field: event[field] for field in (
            'schemaVersion', 'vehicleId', 'sessionId', 'sessionGeneration',
        )}
        receipt['observationRef'] = {field: event[field] for field in (
            'eventId', 'sequence', 'frame', 'sourceTimestamp',
        )}
        payload = encode_json(receipt)
        if len(payload) > MAX_PAYLOAD_BYTES:
            raise ValueError('HEALTH_RECEIPT_TOO_LARGE')
        result = self._receipt_publisher(f"sdv/{event['vehicleId']}/v2/health/receipt",
                                         payload, qos=1, retain=False)
        if result.rc != 0:
            raise RuntimeError('HEALTH_RECEIPT_PUBLISH_FAILED')

    def _worker(self, queue):
        while not self._stopping.is_set():
            try:
                topic, payload, mid, qos, generation, persist, vehicle, event_id = queue.get(timeout=0.1)
            except Empty:
                continue
            try:
                while not self._stopping.is_set():
                    try:
                        persisted = persist(topic, payload)
                    except EventError as error:
                        LOG.warning('event_rejected code=%s topic=%r vehicle=%r event=%r',
                                    error.code, topic, vehicle, event_id)
                    except Exception as error:
                        # The C5 store raises this exact pre-write error only for confirmed capacity.
                        if (type(error) is WatermarkError and error.args == ('C5_REPLAY_CAPACITY',)
                                and (is_v2_health_topic(topic) or topic.endswith('/v2/status'))):
                            LOG.warning('event_rejected code=%s topic=%r vehicle=%r event=%r',
                                        'C5_REPLAY_CAPACITY', topic, vehicle, event_id)
                        else:
                            # Do not log dependency exception text: URLs may contain credentials.
                            LOG.error('persistence_pending code=%s topic=%r vehicle=%r event=%r',
                                      getattr(error, 'code', type(error).__name__),
                                      topic, vehicle, event_id)
                            self._stopping.wait(self.config.retry_seconds)
                            continue
                    else:
                        LOG.info('event_persisted topic=%r vehicle=%r event=%r',
                                 topic, vehicle, event_id)
                        if self._receipt_publisher is not None and is_v2_health_topic(topic):
                            try:
                                self._publish_health_receipt(persisted)
                            except Exception as error:
                                # Local publish failure says nothing about durable health state.
                                # Retry through the store so only the current exact event emits a receipt.
                                LOG.error('receipt_pending code=%s topic=%r vehicle=%r event=%r',
                                          type(error).__name__, topic, vehicle, event_id)
                                self._stopping.wait(self.config.retry_seconds)
                                continue
                    self._ack(mid, qos, generation)
                    break
            finally:
                queue.task_done()

    def wait_idle(self):
        """Wait for queued writes while running; can block during downstream outage."""
        for queue in self._queues.values():
            queue.join()

    def run(self):
        # Paho's threaded loop: worker threads ack and publish receipts, and only one
        # network thread writes the socket. With loop_forever on this thread, Paho writes
        # those packets directly from the workers, concurrently with the loop, which
        # corrupts TLS records ("bad record mac") and drops the connection.
        try:
            self.client.connect_async(self.config.host, self.config.port, self.config.keepalive)
            self.client.loop_start()
            while not self._stopping.wait(0.5):
                pass
            if self._fatal:
                raise RuntimeError(self._fatal)
        finally:
            self.stop()
            self.client.loop_stop()

    def stop(self):
        self._stopping.set()
        with self._session_lock:
            self._connected = False
            self._generation += 1
        self.client.disconnect()
        for thread in self._threads:
            thread.join(timeout=2)
            if thread.is_alive():
                LOG.error('writer_shutdown_pending worker=%s', thread.name)
