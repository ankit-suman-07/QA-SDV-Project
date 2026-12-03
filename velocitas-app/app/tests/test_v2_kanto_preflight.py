"""Offline tests for the V2 Kanto pilot preflight."""
import copy
import importlib.util
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
PILOT = ROOT / "velocitas-app/kanto"
SPEC = importlib.util.spec_from_file_location("v2_pilot_preflight", PILOT / "v2_pilot_preflight.py")
preflight = importlib.util.module_from_spec(SPEC)
with patch.object(sys, 'path', [str(PILOT), *sys.path]):
    SPEC.loader.exec_module(preflight)


class PilotPreflightTest(unittest.TestCase):
    def setUp(self):
        self.config = {
            "scope": "synthetic",
            "vehicleId": "vehicle-002",
            "sessionId": "synthetic-c5-002",
            "sessionGeneration": 1,
            "image": "registry.example.invalid/sdv/v2-producer@sha256:" + "a" * 64,
            "imageEntrypoint": ["python", "-m", "scripts.v2_dev.c5_acceptance", "producer"],
            "approvalReference": "synthetic-approval",
            "ownershipReference": "synthetic-ownership",
            "kantoPublisher": True,
            "dockerPublisher": False,
            "kuksa": {"vehicleId": "vehicle-002", "host": "kuksa.example.invalid", "port": 55557},
            "mqtt": {
                "host": "mqtt.example.invalid", "port": 18884, "clientId": "synthetic-vehicle-002",
                "username": "producer-vehicle-002", "tlsCaPath": "/runtime/mqtt/server.crt",
                "passwordSecretRef": "secrets/producer-vehicle-002",
            },
            "sessionsPath": "/runtime/sessions.json",
            "outboxPath": "/runtime/outboxes/vehicle-002.sqlite3",
        }
        self.sessions = json.loads(
            (ROOT / "tests/fixtures/v2/integration/synthetic-sessions.json").read_bytes()
        )["sessions"]

    def test_synthetic_pilot_renders_non_deploying_plan(self):
        result = preflight.render_plan(self.config, self.sessions)
        self.assertFalse(result["deploymentReady"])
        descriptor = result["descriptor"]
        self.assertEqual(descriptor["image"]["name"], self.config["image"])
        self.assertFalse(descriptor["host_config"]["privileged"])
        self.assertIn("SDV_V2_VEHICLE_ID=vehicle-002", descriptor["config"]["env"])
        self.assertNotIn("SDV_MQTT_PASSWORD=", json.dumps(descriptor))
        self.assertEqual(result["secretRefs"]["SDV_MQTT_PASSWORD"], "secrets/producer-vehicle-002")
        self.assertEqual(result["adapter"]["vehicleId"], "vehicle-002")

    def test_missing_or_incompatible_bindings_are_rejected(self):
        for field, value in (
            ("image", None), ("image", "v2-producer:local"),
            ("imageEntrypoint", ["python3", "src/main.py"]),
            ("vehicleId", "vehicle-003"), ("sessionId", "different-session"),
            ("sessionGeneration", True), ("sessionGeneration", 2),
            ("dockerPublisher", True), ("kantoPublisher", False),
            ("ownershipReference", None), ("outboxPath", None),
        ):
            with self.subTest(field=field, value=value):
                with self.assertRaises(ValueError):
                    preflight.render_plan(dict(self.config, **{field: value}), self.sessions)

    def test_endpoint_secret_and_peer_routing_are_rejected_when_invalid(self):
        for section, field, value in (
            ("kuksa", "host", None), ("mqtt", "host", None), ("mqtt", "port", True),
            ("mqtt", "tlsCaPath", None), ("mqtt", "passwordSecretRef", None),
            ("mqtt", "passwordSecretRef", "inline-password"), ("mqtt", "password", "embedded"),
            ("kuksa", "vehicleId", "vehicle-003"), ("mqtt", "username", "producer-vehicle-003"),
        ):
            with self.subTest(section=section, field=field):
                config = copy.deepcopy(self.config)
                config[section][field] = value
                with self.assertRaises(ValueError):
                    preflight.render_plan(config, self.sessions)

    def test_synthetic_and_placeholder_values_cannot_pass_as_approved(self):
        with self.assertRaises(ValueError):
            preflight.render_plan(dict(self.config, scope="approved"), self.sessions)

    def test_peer_session_cannot_reuse_pilot_session(self):
        self.sessions["vehicle-001"] = dict(self.sessions["vehicle-002"])
        with self.assertRaises(ValueError):
            preflight.render_plan(self.config, self.sessions)
