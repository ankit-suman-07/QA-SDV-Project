"""Render an offline V2 Kanto review plan, without contacting any runtime."""
import argparse
import ipaddress
import json
from pathlib import PurePosixPath
import re
import sys

from render_pilot_config import _host, _image, _port, load_config


VEHICLE = "vehicle-002"
VEHICLES = {"vehicle-001", VEHICLE, "vehicle-003"}
PRODUCER = f"producer-{VEHICLE}"
ENTRYPOINT = ["python", "-m", "scripts.v2_dev.c5_acceptance", "producer"]
FIELDS = {
    "scope", "vehicleId", "sessionId", "sessionGeneration", "image", "imageEntrypoint",
    "approvalReference", "ownershipReference", "kantoPublisher", "dockerPublisher",
    "kuksa", "mqtt", "sessionsPath", "outboxPath",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fields(value, expected, label):
    require(type(value) is dict and value.keys() == expected, f"Missing or unsupported {label} fields")


def reference(value, label, approved):
    require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]*", value),
            f"Missing or invalid {label}")
    if approved:
        parts = re.split(r"[-_.:/]+", value.lower())
        require(not set(parts) & {"synthetic", "example", "placeholder", "changeme", "todo", "tbd", "unset"},
                f"Placeholder in {label}")
    return value


def runtime_path(value, label, approved):
    require(isinstance(value, str) and value.startswith("/") and not value.startswith("//"),
            f"{label} must be an absolute container path")
    path = PurePosixPath(value)
    require(path.name and str(path) == value and ".." not in path.parts, f"Invalid {label}")
    reference(value[1:], label, approved)
    return value


def endpoint(config, approved):
    host = _host(config["host"], remote=False)
    if approved:
        require(not host.endswith((".invalid", ".example", ".test")), "Placeholder endpoint host")
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            reference(host, "endpoint host", approved)
        else:
            address = getattr(address, "ipv4_mapped", None) or address
            require(not any(address in ipaddress.ip_network(network) for network in
                            ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32")),
                    "Documentation-only endpoint address")
    return host, _port(config["port"])


def render_plan(config, sessions):
    fields(config, FIELDS, "pilot configuration")
    require(config["scope"] in ("synthetic", "approved"), "Explicit pilot input scope required")
    approved = config["scope"] == "approved"
    require(config["vehicleId"] == VEHICLE, "Pilot vehicle must be vehicle-002")
    require(config["kantoPublisher"] is True and config["dockerPublisher"] is False,
            "Pilot must declare exclusive Kanto publisher ownership")
    approval = reference(config["approvalReference"], "session approval reference", approved)
    ownership = reference(config["ownershipReference"], "publisher ownership reference", approved)
    image = _image(config["image"])
    require("@sha256:" in image, "An explicit V2 image digest is required")
    reference(image.split("@", 1)[0], "image repository", approved)
    require(config["imageEntrypoint"] == ENTRYPOINT, "Image must run the V2 C5 producer entrypoint")

    fields(sessions, VEHICLES, "session map")
    session_ids = set()
    for entry in sessions.values():
        fields(entry, {"sessionId", "sessionGeneration"}, "session")
        require(type(entry["sessionGeneration"]) is int and entry["sessionGeneration"] == 1,
                "The C5 launcher requires initial generation 1")
        session_ids.add(reference(entry["sessionId"], "session ID", approved))
    require(len(session_ids) == len(VEHICLES), "Vehicles must have distinct sessions")
    require(type(config["sessionGeneration"]) is int and config["sessionGeneration"] == 1
            and config["sessionId"] == sessions[VEHICLE]["sessionId"], "Pilot session mismatch")

    kuksa, mqtt = config["kuksa"], config["mqtt"]
    fields(kuksa, {"vehicleId", "host", "port"}, "KUKSA binding")
    require(kuksa["vehicleId"] == VEHICLE, "KUKSA must route to the pilot vehicle")
    kuksa_host, kuksa_port = endpoint(kuksa, approved)
    fields(mqtt, {"host", "port", "clientId", "username", "tlsCaPath", "passwordSecretRef"}, "MQTT binding")
    mqtt_host, mqtt_port = endpoint(mqtt, approved)
    require(mqtt["username"] == PRODUCER, "MQTT username must match the pilot ACL")
    require(mqtt["passwordSecretRef"] == f"secrets/{PRODUCER}", "Missing or invalid MQTT secret reference")
    client_id = reference(mqtt["clientId"], "MQTT client ID", approved)
    ca = runtime_path(mqtt["tlsCaPath"], "MQTT TLS CA path", approved)
    sessions_path = runtime_path(config["sessionsPath"], "session map path", approved)
    outbox = runtime_path(config["outboxPath"], "outbox path", approved)
    require(PurePosixPath(outbox).name == f"{VEHICLE}.sqlite3", "Outbox must be dedicated to the pilot")
    require(len({ca, sessions_path, outbox}) == 3, "Runtime paths must be distinct")

    env = {
        "SDV_V2_ACCEPTANCE": "1",
        "SDV_V2_APPROVAL_REFERENCE": approval,
        "SDV_V2_VEHICLE_ID": VEHICLE,
        "SDV_V2_SESSIONS_FILE": sessions_path,
        "SDV_V2_OUTBOX": outbox,
        "SDV_MQTT_HOST": mqtt_host,
        "SDV_MQTT_PORT": mqtt_port,
        "SDV_MQTT_CLIENT_ID": client_id,
        "SDV_MQTT_USERNAME": PRODUCER,
        "SDV_MQTT_TLS_CA": ca,
    }
    return {
        "scope": config["scope"],
        "deploymentReady": False,
        "descriptor": {
            "container_name": f"autonomoushealthapp-{VEHICLE}-v2-pilot",
            "image": {"name": image},
            "host_config": {"devices": [], "network_mode": "host", "privileged": False},
            "config": {"env": [f"{key}={value}" for key, value in env.items()]},
        },
        "expectedImageEntrypoint": ENTRYPOINT,
        "session": sessions[VEHICLE],
        "adapter": {"vehicleId": VEHICLE, "broker": kuksa_host, "brokerPort": kuksa_port},
        "secretRefs": {"SDV_MQTT_PASSWORD": mqtt["passwordSecretRef"]},
        "publisherOwnership": {"kanto": True, "docker": False, "reference": ownership},
        "requiresRuntimeVerification": [
            "Review the pinned image entrypoint and host network bindings",
            "Resolve secret injection, session and CA mounts, and durable outbox mount",
            "Verify exclusive publisher ownership and distinct peer routes",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--sessions", required=True)
    args = parser.parse_args()
    try:
        plan = render_plan(load_config(args.config), load_config(args.sessions))
    except (ValueError, OSError) as error:
        # Parser and file errors may contain operator input or private paths.
        message = str(error) if type(error) is ValueError else "unreadable or malformed JSON input"
        print(f"Static preflight failed: {message}", file=sys.stderr)
        return 1
    print(json.dumps(plan, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
