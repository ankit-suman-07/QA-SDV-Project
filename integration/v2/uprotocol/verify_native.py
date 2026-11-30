#!/usr/bin/env python3
"""Exercise the native RPC over a dedicated TLS broker on an x86-64 Docker host."""

import argparse
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import threading
import time
import uuid


INTEGRATION = Path(__file__).resolve().parents[1]
VEHICLES = ("vehicle-001", "vehicle-002", "vehicle-003")
SOURCE_TIME = "2026-11-30T12:00:00.123Z"


class Backend(BaseHTTPRequestHandler):
    def do_GET(self):
        target = self.path.removeprefix("/api/v2/vehicles/").removesuffix("/state")
        if target not in VEHICLES or self.path != f"/api/v2/vehicles/{target}/state":
            self.send_error(404)
            return
        vehicle = target
        if self.server.delay:
            time.sleep(self.server.delay)
        health, availability, faults = {
            "vehicle-001": ("HEALTHY", "AVAILABLE", []),
            "vehicle-002": ("CRITICAL", "STALE", ["LIDAR_OBSTRUCTION"]),
            "vehicle-003": (None, "UNAVAILABLE", None),
        }[vehicle]
        if vehicle == "vehicle-002" and self.server.fresh_fault:
            availability = "AVAILABLE"
        body = json.dumps({
            "vehicleId": vehicle, "healthStatus": health, "availability": availability,
            "activeFaults": faults, "recoveryState": "RECOVERING" if faults else None,
            "recoveryStartedAt": SOURCE_TIME if faults else None,
            "sourceSilent": False if health else None,
            "sourceTimestamp": SOURCE_TIME if health else None,
            "lastEventId": f"{vehicle}-event" if health else None,
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except BrokenPipeError:
            pass

    def log_message(self, *_args):
        pass


def run(*args, **options):
    return subprocess.run(args, timeout=45, text=True, capture_output=True, **options)


def checked(result):
    if result.returncode:
        raise RuntimeError(result.stderr or result.stdout)
    return result.stdout


def await_ready(name):
    for _ in range(60):
        result = run("docker", "logs", name)
        if "READY up://sdv.diagnostics/" in result.stdout:
            return
        status = checked(run("docker", "inspect", "-f", "{{.State.Status}}", name)).strip()
        if status == "exited":
            raise RuntimeError(result.stderr or result.stdout)
        time.sleep(0.25)
    raise TimeoutError(f"{name} never registered its method")


def verify(args):
    with ExitStack() as cleanup:
        scratch = Path(cleanup.enter_context(tempfile.TemporaryDirectory(prefix="sdv-native-rpc-")))
        runtime = scratch / "runtime"
        project = f"sdv-native-rpc-{uuid.uuid4().hex[:8]}"
        with socket.socket() as port:
            port.bind(("127.0.0.1", 0))
            broker_port = port.getsockname()[1]
        env = os.environ | {
            "V2_RUNTIME": str(runtime), "V2_UID": str(os.getuid()), "V2_GID": str(os.getgid()),
            "V2_MQTT_PORT": str(broker_port), "SDV_ENABLE_NATIVE_DIAGNOSTICS": "1",
        }
        provision = run("sh", str(INTEGRATION / "setup-secrets.sh"), env=env)
        if provision.returncode:
            raise RuntimeError("isolated broker provisioning failed")
        override = scratch / "verbose.yaml"
        override.write_text("services:\n  broker:\n    command: [mosquitto, -c, /mosquitto/config/mosquitto.conf, -v]\n")
        compose = ("docker", "compose", "-p", project, "-f",
                   str(INTEGRATION / "mqtt.compose.yaml"), "-f", str(override))
        cleanup.callback(run, *compose, "down", env=env)
        checked(run(*compose, "up", "-d", env=env))
        for _ in range(50):
            try:
                with socket.create_connection(("127.0.0.1", broker_port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            raise TimeoutError("isolated broker did not open its listener")

        backend = cleanup.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Backend))
        backend.delay = 0
        backend.fresh_fault = False
        thread = threading.Thread(target=backend.serve_forever, daemon=True)
        thread.start()
        cleanup.callback(backend.shutdown)

        def command(role, vehicle, *correlation, cert=None):
            principal = f"diag-{'server' if role == 'serve' else 'client'}-{vehicle[-3:]}"
            return (
                "--network", "host", "--user", f"{os.getuid()}:{os.getgid()}",
                "-v", f"{cert or runtime / 'mqtt/server.crt'}:/tls/server.crt:ro",
                "-v", f"{runtime}/secrets/{principal}:/secrets/{principal}:ro",
                "-e", f"SDV_DIAG_MQTT_URI=ssl://127.0.0.1:{broker_port}",
                "-e", "SDV_DIAG_MQTT_CA=/tls/server.crt", "-e", "SDV_DIAG_SECRET_DIR=/secrets",
                "-e", f"SDV_DIAG_BACKEND_PORT={backend.server_port}",
                args.image, role, vehicle, *correlation,
            )

        servers = []
        for vehicle in VEHICLES:
            name = f"{project}-{vehicle}"
            cleanup.callback(run, "docker", "rm", "-f", name)
            checked(run("docker", "run", "-d", "--name", name, *command("serve", vehicle)))
            await_ready(name)
            servers.append(name)

        responses = []
        for vehicle in VEHICLES:
            stdout = checked(run("docker", "run", "--rm", *command("query", vehicle, "action-1", "trace-1")))
            response = json.loads(stdout)
            assert response["vehicleId"] == vehicle, response
            assert response["actionId"] == "action-1" and response["traceId"] == "trace-1", response
            assert response["requestId"] != response["responseId"], response
            uuid.UUID(response["requestId"])
            uuid.UUID(response["responseId"])
            responses.append(response)
            print(json.dumps(response), flush=True)

        healthy, fault, missing = responses
        assert (healthy["healthStatus"], healthy["availability"], healthy["activeFaults"]) == (
            "HEALTHY", "AVAILABLE", [])
        assert (fault["healthStatus"], fault["availability"], fault["activeFaults"]) == (
            "CRITICAL", "STALE", ["LIDAR_OBSTRUCTION"])
        assert fault["recoveryState"] == "RECOVERING" and fault["recoveryStartedAt"] == SOURCE_TIME
        assert fault["sourceTimestamp"] == SOURCE_TIME and fault["sourceSilent"] is False
        assert healthy["lastEventId"] == "vehicle-001-event"
        assert (missing["healthStatus"], missing["availability"], missing["activeFaults"]) == (
            None, "UNAVAILABLE", None)
        assert missing["sourceTimestamp"] is None and missing["sourceSilent"] is None

        backend.fresh_fault = True
        stdout = checked(run("docker", "run", "--rm", *command("query", VEHICLES[1])))
        fresh_fault = json.loads(stdout)
        assert fresh_fault["availability"] == "AVAILABLE" and fresh_fault["healthStatus"] == "CRITICAL"
        assert fresh_fault["activeFaults"] == ["LIDAR_OBSTRUCTION"]
        print(json.dumps(fresh_fault), flush=True)

        wrong_cert = scratch / "wrong.crt"
        checked(run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-subj", "/CN=Untrusted test certificate", "-keyout", str(scratch / "wrong.key"),
                    "-out", str(wrong_cert)))
        result = run("docker", "run", "--rm", *command("query", VEHICLES[0], cert=wrong_cert))
        assert result.returncode and not result.stdout.strip(), result.stdout
        print("Client rejected the broker when configured with a different trust anchor", flush=True)

        wrong_route = "sdv.diagnostics/B002/0/1/0/sdv.diagnostics/A002/0/1/A0"
        result = run(
            "docker", "run", "--rm", "--network", "host", "--user", f"{os.getuid()}:{os.getgid()}",
            "-v", f"{runtime}/mqtt/server.crt:/tls/server.crt:ro",
            "-v", f"{runtime}/secrets/diag-client-001:/secrets/password:ro",
            "--entrypoint", "sh", "eclipse-mosquitto:2.0.23",
            "-ec", 'exec mosquitto_pub -h 127.0.0.1 -p "$1" --cafile /tls/server.crt '
            '-V mqttv5 -i diag-acl-check -u diag-client-001 -P "$(cat /secrets/password)" '
            '-t "$2" -q 1 -m invalid', "sh", str(broker_port), wrong_route,
        )
        broker_log = checked(run(*compose, "logs", "--no-color", env=env))
        assert ("Denied PUBLISH from diag-acl-check" in broker_log
                and wrong_route in broker_log), result.stderr
        print("Broker denied client-001 publishing to vehicle-002", flush=True)

        def error_case(label, expected):
            result = run("docker", "run", "--rm", *command("query", VEHICLES[0]))
            assert result.returncode and expected in result.stderr, result.stderr
            elapsed = re.search(r"RPC failed after (\d+) ms", result.stderr)
            assert elapsed and 1200 <= int(elapsed[1]) <= 2000, result.stderr
            print(f"{label}: {result.stderr.strip()}", flush=True)

        backend.delay = 2
        error_case("Slow backend", "DeadlineExceeded")
        checked(run("docker", "rm", "-f", servers.pop(0)))
        error_case("Stopped listener with broker running", "DeadlineExceeded")
        backend.shutdown()
        backend.server_close()
        result = run("docker", "run", "--rm", *command("query", VEHICLES[1]))
        assert result.returncode and "Unavailable" in result.stderr, result.stderr
        print(f"Stopped backend with listener running: {result.stderr.strip()}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    verify(parser.parse_args())
