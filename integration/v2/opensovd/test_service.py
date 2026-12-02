import unittest
from unittest.mock import patch

from service import Adapter, DiagnosticError, Vehicle


def vehicle(number):
    return Vehicle(f"vehicle-{number:03}", 20000 + number, 21000 + number,
                   f"read-{number}", f"cda-{number}")


class FaultReadTests(unittest.TestCase):
    def setUp(self):
        self.adapter = Adapter(8082, [vehicle(n) for n in (1, 2, 3)], 2)
        self.calls = []

    def providers(self, availability="AVAILABLE", health="HEALTHY", faults=(),
                  recovery="NONE", native=None):
        def request(port, method, path, deadline, *, body=None, token=None, expected=(200,)):
            self.calls.append((port, method, path, body, token))
            if port == 8082:
                return {
                    "vehicleId": path.split("/")[-2], "availability": availability,
                    "healthStatus": health, "activeFaults": list(faults),
                    "recoveryState": recovery, "sourceTimestamp": "2026-11-30T11:00:00Z",
                    "sessionId": "approved-run", "sessionGeneration": 1, "lastEventId": "event-1",
                    "sourceSilent": False,
                }
            if path.endswith("/authorize"):
                return {"access_token": "signed-cda-token"}
            if path.endswith("testFailed%5D=true"):
                return {"items": native if native is not None else [
                    {"code": entry[3]["id"], "scope": "FaultMem", "status": {"test_failed": True}}
                    for entry in self.calls if entry[1] == "PUT"
                ]}
            return None
        return patch("service.request_json", side_effect=request)

    def assert_error(self, status, target, bearer):
        with self.assertRaises(DiagnosticError) as raised:
            self.adapter.read(target, bearer)
        self.assertEqual(raised.exception.status, status)

    def test_healthy_reads_native_empty_and_isolates_all_three(self):
        with self.providers():
            for n in (1, 2, 3):
                self.calls.clear()
                result = self.adapter.read(f"vehicle-{n:03}", f"Bearer read-{n}")
                self.assertEqual(result["items"], [])
                self.assertEqual(result["availability"], "AVAILABLE")
                self.assertEqual({c[0] for c in self.calls}, {8082, 20000 + n, 21000 + n})
                self.assertEqual(self.calls[-1][-1], "signed-cda-token")

    def test_retained_obstruction_and_sensor_failure_keep_source_semantics(self):
        for fault, code in (("LIDAR_OBSTRUCTION", "F1D001"), ("LIDAR_SENSOR_FAILURE", "F1D002")):
            self.calls.clear()
            with self.providers("STALE", "CRITICAL", (fault,), "RECOVERING"):
                result = self.adapter.read("vehicle-002", "Bearer read-2")
            self.assertEqual(result["items"][0]["code"], code)
            self.assertEqual(result["items"][0]["projectSeverity"], "CRITICAL")
            self.assertEqual(result["items"][0]["projectFaultCode"], fault)
            self.assertEqual(result["recoveryState"], "RECOVERING")
            self.assertEqual(result["sourceTimestamp"], "2026-11-30T11:00:00Z")

    def test_authorization_and_unknown_target_precede_provider_access(self):
        with self.providers():
            self.assert_error(401, "vehicle-001", None)
            self.assert_error(401, "vehicle-001", "Bearer wrong")
            self.assert_error(403, "vehicle-002", "Bearer read-1")
            self.assert_error(404, "vehicle-004", "Bearer read-1")
        self.assertEqual(self.calls, [])

    def test_unavailable_is_not_an_empty_native_result(self):
        with self.providers("UNAVAILABLE"):
            self.assert_error(503, "vehicle-001", "Bearer read-1")
        self.assertEqual([item[0] for item in self.calls], [8082])

    def test_rejects_disagreement_and_unsupported_source_fault(self):
        with self.providers(faults=("LIDAR_OBSTRUCTION",), health="WARNING", native=[]):
            self.assert_error(502, "vehicle-001", "Bearer read-1")
        with self.providers(faults=("UNMAPPED",), health="CRITICAL"):
            self.assert_error(502, "vehicle-001", "Bearer read-1")
