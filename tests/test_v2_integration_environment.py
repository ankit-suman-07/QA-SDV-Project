"""Offline checks for the initial C5 integration configuration."""

import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("v2_integration_prepare", ROOT / "integration/v2/prepare.py")
prepare = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(prepare)


class InitialSessionTest(unittest.TestCase):
    def test_fixture_matches_all_registered_launcher_identities(self):
        path = ROOT / "tests/fixtures/v2/integration/synthetic-sessions.json"
        fixture = json.loads(path.read_text())
        self.assertEqual(fixture["fixtureLabel"], "SYNTHETIC")
        self.assertEqual(prepare.validate_sessions(fixture["sessions"]), fixture["sessions"])

    def test_carla_mapping_preserves_the_actual_identity(self):
        manifest = {"provenance": "CARLA", "sessionId": "carla-session", "sessionGeneration": 1,
                    "vehicles": [{"vehicleId": vehicle} for vehicle in prepare.VEHICLES]}
        expected = {vehicle: {"sessionId": "carla-session", "sessionGeneration": 1}
                    for vehicle in prepare.VEHICLES}
        self.assertEqual(prepare.sessions_from_carla(manifest), expected)
        for generation in (True, 1.0, 0, 2):
            with self.subTest(generation=generation), self.assertRaises(ValueError):
                prepare.sessions_from_carla(dict(manifest, sessionGeneration=generation))

    def test_incomplete_duplicate_and_padded_manifest_rejected(self):
        rows = [{"vehicleId": vehicle} for vehicle in prepare.VEHICLES]
        manifest = {"provenance": "CARLA", "sessionId": "carla-session", "sessionGeneration": 1}
        for malformed in (rows[:2], rows + rows[:1], rows[:2] + [{"vehicleId": "vehicle-004"}]):
            with self.subTest(rows=malformed), self.assertRaises(ValueError):
                prepare.sessions_from_carla(dict(manifest, vehicles=malformed))
        with self.assertRaises(ValueError):
            prepare.sessions_from_carla(dict(manifest, vehicles=rows, sessionId=" padded "))

    def test_both_manifest_commands_reject_ambiguous_fields_before_startup(self):
        manifest = {
            "provenance": "CARLA",
            "vehicles": [
                {"vehicleId": vehicle, "sessionId": f"run-{vehicle}",
                 "sessionGeneration": 1, "broker": "127.0.0.1", "brokerPort": 55556 + index}
                for index, vehicle in enumerate(prepare.VEHICLES)
            ],
        }
        wire = json.dumps(manifest)
        cases = [
            (wire.replace('"sessionId":', '"sessionId": "conflicting", "sessionId":', 1),
             "Duplicate JSON key: sessionId"),
            (wire.replace('"vehicleId":', '"vehicleId": "vehicle-003", "vehicleId":', 1),
             "Duplicate JSON key: vehicleId"),
            (wire.replace('"vehicles":', '"vehicles": [], "vehicles":', 1),
             "Duplicate JSON key: vehicles"),
            (json.dumps(dict(manifest, sessionId="conflicting", sessionGeneration=1)),
             "vehicle session conflicts with shared session"),
        ]
        for malformed, message in cases:
            with tempfile.TemporaryDirectory() as directory:
                source = Path(directory) / "manifest.json"
                destination = Path(directory) / "sessions.json"
                state = Path(directory) / "publisher-state"
                source.write_text(malformed, encoding="utf-8")
                commands = [
                    ["integration/v2/prepare.py", "manifest", str(source), str(destination),
                     "--approval-reference", "offline-test"],
                    ["-m", "scripts.v2_dev.observation_publisher", "--manifest", str(source),
                     "--vehicle", "vehicle-001", "--state-dir", str(state)],
                ]
                for command in commands:
                    with self.subTest(message=message, command=command[0]):
                        result = subprocess.run([sys.executable, *command], cwd=ROOT,
                                                capture_output=True, text=True, input="")
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn(message, result.stderr)
                        self.assertFalse(destination.exists())
                        self.assertFalse(state.exists())

    def test_per_vehicle_carla_sessions_and_legacy_shared_copy(self):
        rows = [
            {"vehicleId": vehicle, "sessionId": f"run-{vehicle}", "sessionGeneration": 1}
            for vehicle in prepare.VEHICLES
        ]
        manifest = {"provenance": "CARLA", "vehicles": rows}
        self.assertEqual(prepare.sessions_from_carla(manifest), {
            row["vehicleId"]: {"sessionId": row["sessionId"], "sessionGeneration": 1}
            for row in rows
        })
        shared = {"sessionId": "legacy", "sessionGeneration": 1}
        manifest.update(shared, vehicles=[dict(row, **shared) for row in rows])
        self.assertEqual(prepare.sessions_from_carla(manifest),
                         dict.fromkeys(prepare.VEHICLES, shared))

    def test_rejects_incomplete_or_ambiguous_vehicle_sessions(self):
        rows = [
            {"vehicleId": vehicle, "sessionId": f"run-{vehicle}", "sessionGeneration": 1}
            for vehicle in prepare.VEHICLES
        ]
        for first in (
            {"vehicleId": rows[0]["vehicleId"], "sessionId": rows[0]["sessionId"]},
            dict(rows[0], vehicleId=rows[1]["vehicleId"]),
            dict(rows[0], sessionId=rows[1]["sessionId"]),
            dict(rows[0], sessionGeneration=True),
            dict(rows[0], sessionGeneration=2),
        ):
            with self.subTest(first=first), self.assertRaises(ValueError):
                prepare.sessions_from_carla({"provenance": "CARLA", "vehicles": [first, *rows[1:]]})
        with self.assertRaises(ValueError):
            prepare.sessions_from_carla({"provenance": "CARLA", "vehicles": rows,
                                         "sessionId": "shared", "sessionGeneration": 1})

    def test_occupied_ditto_boundary_prevents_all_writes(self):
        requests = []

        def request(method, path):
            requests.append((method, path))
            return 200 if path == "things/sdv:vehicle-002" else 404, {}, b""

        with self.assertRaisesRegex(RuntimeError, "vehicle-002"):
            prepare.provision(request)
        self.assertTrue(requests)
        self.assertTrue(all(method == "GET" for method, _ in requests))
