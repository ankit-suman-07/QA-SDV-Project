"""Exercise the private MQTT and Ditto boundaries with disposable probe data."""

import argparse
import json
from contextlib import ExitStack
from pathlib import Path
from queue import Queue

from prepare import READER, VEHICLES, WRITER, ditto_request


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def check_mqtt(runtime, port):
    from paho.mqtt import client as mqtt

    def connect(stack, user, *, accepted=True):
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv5)
        connections, subscribed, published, received = (Queue() for _ in range(4))
        client.on_connect = lambda c, u, f, reason, p: connections.put(reason)
        client.on_subscribe = lambda c, u, mid, reasons, p: subscribed.put(reasons)
        client.on_publish = lambda c, u, mid, reason, p: published.put(reason)
        client.on_message = lambda c, u, message: received.put(message.topic)
        client.tls_set(str(runtime / "mqtt/server.crt"))
        if user is not None:
            client.username_pw_set(user, (runtime / "secrets" / user).read_text().strip())
        client.connect("127.0.0.1", port)
        client.loop_start()
        stack.callback(client.loop_stop)
        stack.callback(client.disconnect)
        require(connections.get(timeout=5).is_failure != accepted, "Unexpected MQTT connection result")

        def subscribe(*topics):
            require(client.subscribe([(topic, 1) for topic in topics])[0] == 0, "SUBSCRIBE failed")
            require(len(subscribed.get(timeout=5)) == len(topics), "Missing SUBACK results")

        def publish(topic, *, allowed=True):
            require(client.publish(topic, b"private ACL probe", qos=1).rc == 0, "Local publish failed")
            reason = published.get(timeout=5)
            require(reason.is_failure != allowed, "Unexpected broker authorization result")
            if not allowed:
                require(reason == "Not authorized", "Expected broker publish denial")

        return subscribe, publish, received

    with ExitStack() as stack:
        connect(stack, None, accepted=False)
        subscribe_ingress, publish_receipt, ingress = connect(stack, "c5-ingress")
        subscribe_ingress("sdv/+/v2/health", "sdv/+/v2/status", "sdv/+/health")
        producers, adapters = {}, {}
        for vehicle in VEHICLES:
            producers[vehicle] = connect(stack, f"producer-{vehicle}")
            adapters[vehicle] = connect(stack, f"adapter-{vehicle}")
            # A granted wildcard SUBACK is insufficient. Check actual ACL-filtered delivery.
            producers[vehicle][0]("sdv/+/v2/observations", "sdv/+/v2/health/receipt")
        for vehicle in VEHICLES:
            root = f"sdv/{vehicle}/v2"
            next_vehicle = VEHICLES[(VEHICLES.index(vehicle) + 1) % len(VEHICLES)]
            other = f"sdv/{next_vehicle}/v2"
            _, producer_publish, messages = producers[vehicle]
            _, adapter_publish, _ = adapters[vehicle]
            adapter_publish(root + "/observations")
            require(messages.get(timeout=5) == root + "/observations", "Wrong observation route")
            producer_publish(root + "/health")
            require(ingress.get(timeout=5) == root + "/health", "Wrong health route")
            producer_publish(root + "/status")
            require(ingress.get(timeout=5) == root + "/status", "Wrong status route")
            publish_receipt(root + "/health/receipt")
            require(messages.get(timeout=5) == root + "/health/receipt", "Wrong receipt route")
            adapter_publish(other + "/observations", allowed=False)
            producer_publish(other + "/health", allowed=False)
            producer_publish(other + "/status", allowed=False)
            producer_publish(root + "/health/receipt", allowed=False)
            producer_publish(root + "/../health/receipt", allowed=False)
        # Ordered delivery to each client was checked above. Allow a small
        # interval to detect any additional, unauthorized delivery.
        from queue import Empty
        for _, _, messages in producers.values():
            try:
                messages.get(timeout=0.3)
            except Empty:
                continue
            raise RuntimeError("Cross-vehicle delivery reached a producer")
    print("MQTT TLS, anonymous denial, four topic routes and cross-vehicle denials passed")


def check_ditto(runtime, port):
    def client(user):
        return ditto_request(port, (runtime / "secrets" / user).read_text().strip(), user)

    writer, reader = client(WRITER), client(READER)
    wrong_password = ditto_request(port, "invalid disposable credential")
    for vehicle in VEHICLES:
        path = f"things/sdv:{vehicle}"
        status, _, raw = reader("GET", path)
        require(status == 200 and not json.loads(raw).get("features"), "Expected fresh Thing")
        require(wrong_password("GET", path)[0] == 401, "Unauthorized Ditto access")
        feature = path + "/features/c5-preflight"
        create = {"If-None-Match": "*"}
        initial = {"properties": {"probe": 1}}
        require(reader("PUT", feature, payload=initial, conditions=create)[0] in (403, 404),
                "Read-only identity could write")
        require(writer("PUT", feature, payload=initial, conditions=create)[0] == 201,
                "Conditional feature creation failed")
        try:
            require(writer("PUT", feature, payload=initial, conditions=create)[0] == 412,
                    "Conditional creation overwrote a feature")
            properties = feature + "/properties"
            status, headers, _ = writer("GET", properties)
            require(status == 200 and headers.get("ETag"), "Missing properties ETag")
            match = {"If-Match": headers["ETag"]}
            require(writer("PUT", properties, payload={"probe": 2}, conditions=match)[0] == 204,
                    "Conditional properties update failed")
            require(writer("PUT", properties, payload={"probe": 3}, conditions=match)[0] == 412,
                    "Stale ETag update was accepted")
            status, _, raw = reader("GET", properties)
            require(status == 200 and json.loads(raw) == {"probe": 2}, "Unexpected probe readback")
        finally:
            status, headers, _ = writer("GET", feature)
            require(status == 200 and headers.get("ETag"), "Probe cleanup lacks ETag")
            require(writer("DELETE", feature, conditions={"If-Match": headers["ETag"]})[0] == 204,
                    "Probe cleanup failed")
        status, _, raw = writer("GET", path)
        require(status == 200 and not json.loads(raw).get("features"), "Probe left feature state")
    print("Ditto credentials, three policies, conditional writes, stale ETags and cleanup passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("component", choices=("mqtt", "ditto"))
    parser.add_argument("runtime", type=Path)
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    if args.component == "mqtt":
        check_mqtt(args.runtime, args.port or 18884)
    else:
        check_ditto(args.runtime, args.port or 18084)
