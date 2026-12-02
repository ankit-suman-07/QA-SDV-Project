"""Checkpoint 1 contract checks and the first pipeline acceptance test."""

import hashlib
import json
import unittest
from importlib import import_module
from pathlib import Path

from ditto.c5_fingerprint import fingerprint_decoded_envelope, validate_status_reference
from ditto.c5_replay_ledger import new_ledger, record_observation
from ditto.mqtt_ingress import EventError
from scripts.v1_dev.contract import parse_timestamp


FIXTURES = Path(__file__).parent / "fixtures" / "v2" / "beam"
BASELINE = FIXTURES / "three-vehicle-baseline"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


class BeamAnalyticsContractTest(unittest.TestCase):
    def test_baseline_fixture_matches_v2_wire_contract(self):
        manifest = read_json(BASELINE / "manifest.json")
        expected = read_json(BASELINE / "expected-summary.json")
        raw = (BASELINE / "capture.jsonl").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), manifest["captureSha256"])
        rows = raw.splitlines()
        self.assertEqual(len(rows), 5)
        with self.assertRaises(json.JSONDecodeError):
            json.loads(rows[-1])

        start = parse_timestamp(manifest["windowStart"])
        end = parse_timestamp(manifest["windowEnd"])
        self.assertEqual((end - start).total_seconds(), 4)
        deliveries = []
        for line in rows[:-1]:
            row = json.loads(line)
            payload = row["payload"]
            vehicle = payload["vehicleId"]
            self.assertEqual(row["boundary"], "health")
            self.assertIn({"sessionId": payload["sessionId"],
                           "sessionGeneration": payload["sessionGeneration"]},
                          manifest["authorizedSessions"][vehicle])
            source = parse_timestamp(payload["sourceTimestamp"])
            processed = parse_timestamp(payload["processingTimestamp"])
            observed = parse_timestamp(row["observedAt"])
            self.assertTrue(start <= source <= processed <= observed < end)
            self.assertEqual((observed - start).total_seconds(), row["observerElapsedSeconds"])
            self.assertEqual(payload["provenance"], "SYNTHETIC")
            fingerprint = fingerprint_decoded_envelope(row["topic"], payload)
            deliveries.append((vehicle, fingerprint.sha256))

        self.assertEqual(sorted(vehicle for vehicle, _ in set(deliveries)),
                         sorted(manifest["authorizedSessions"]))
        self.assertEqual(deliveries[0], deliveries[-1])
        self.assertEqual(len(set(deliveries)), 3)
        self.assertEqual(expected["captureSha256"], manifest["captureSha256"])
        self.assertEqual(expected["scope"], "SYNTHETIC_CHECK")
        self.assertEqual(expected["observedUniqueHealth"], 3)
        self.assertEqual(expected["duplicateHealthDeliveries"], 1)
        self.assertEqual(expected["analyticsParserRejectedLines"], 1)
        self.assertEqual(expected["observedVehicleCoverage"], {"seen": 3, "expected": 3})
        self.assertEqual(expected["observedUniqueHealthPerSecond"], 0.75)
        for channel in ("healthReceipts", "ingressDispositions"):
            self.assertEqual(manifest["evidence"][channel], "NOT_CAPTURED")
        for metric in ("confirmedUniqueHealth", "confirmedVehicleCoverage",
                       "acceptedUniqueHealthPerSecond", "ingressRejectedDeliveries"):
            self.assertIsNone(expected[metric])

    def test_episode_fixture_matches_v2_wire_contract(self):
        directory = FIXTURES / "episode-boundaries"
        manifest = read_json(directory / "manifest.json")
        raw = (directory / "capture.jsonl").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), manifest["captureSha256"])
        ledgers = {vehicle: new_ledger(vehicle, "session-1", 1)
                   for vehicle in manifest["authorizedSessions"]}
        observation_by_vehicle = {}
        stale = []
        status_count = 0
        for line in raw.splitlines():
            row = json.loads(line)
            event = fingerprint_decoded_envelope(row["topic"], row["payload"])
            vehicle = event.envelope["vehicleId"]
            if row["boundary"] == "status":
                ref = event.envelope["observationRef"]
                previous = observation_by_vehicle[vehicle]
                observed = {key: previous[key] for key in ref}
                validate_status_reference(event.envelope, dict(previous, observationRef=observed),
                                          source_silent=previous["sourceSilent"])
                self.assertTrue(event.envelope["sourceSilent"])
                status_count += 1
                continue
            try:
                ledgers[vehicle] = record_observation(ledgers[vehicle], event, max_observations=30)
            except EventError as error:
                self.assertEqual(error.code, "OUT_OF_ORDER")
                stale.append(event.envelope["eventId"])
                continue
            observation_by_vehicle[vehicle] = event.envelope

        self.assertEqual(stale, ["vehicle-002-stale"])
        self.assertEqual(status_count, 1)
        self.assertEqual(observation_by_vehicle["vehicle-002"]["eventId"], "vehicle-002-unfinished")
        self.assertEqual(manifest["evidence"]["ingressDispositions"], "NOT_CAPTURED")

    def test_three_vehicle_baseline_deduplicates_observed_health(self):
        try:
            pipeline = import_module("analytics.beam.pipeline")
        except ModuleNotFoundError as error:
            if error.name not in {"analytics", "analytics.beam", "analytics.beam.pipeline"}:
                raise
            self.fail("Checkpoint 2 must supply analytics.beam.pipeline.run_capture "
                      "to transform the five baseline lines into the expected summary.")

        actual = pipeline.run_capture(
            manifest_path=BASELINE / "manifest.json",
            capture_path=BASELINE / "capture.jsonl",
        )
        self.assertEqual(actual, read_json(BASELINE / "expected-summary.json"))


    def test_receipt_correlation_separates_observed_and_persisted_health(self):
        from copy import deepcopy
        from tempfile import TemporaryDirectory

        from jsonschema import Draft202012Validator, FormatChecker

        pipeline = import_module("analytics.beam.pipeline")
        directory = FIXTURES / "receipt-correlation"
        manifest_path = directory / "manifest.json"
        capture_path = directory / "capture.jsonl"
        manifest = read_json(manifest_path)
        raw = capture_path.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), manifest["captureSha256"])

        contracts = Path(__file__).resolve().parents[1] / "analytics" / "beam" / "contracts"

        def validator(name):
            return Draft202012Validator(
                read_json(contracts / f"{name}.schema.json"), format_checker=FormatChecker()
            )

        validator("capture-manifest").validate(manifest)
        row_validator = validator("capture-row")
        rows = [json.loads(line) for line in raw.splitlines()]
        self.assertEqual(len(rows), 9)
        for row in rows:
            row_validator.validate(row)

        expected = {
            "schemaVersion": "1.0.0",
            "scope": "SYNTHETIC_CHECK",
            "captureDurationSeconds": 4,
            "observedUniqueHealth": 3,
            "confirmedUniqueHealth": 2,
            "observedHealthByVehicle": {"vehicle-001": 1, "vehicle-002": 1, "vehicle-003": 1},
            "confirmedHealthByVehicle": {"vehicle-001": 1, "vehicle-002": 1, "vehicle-003": 0},
            "observedVehicleCoverage": {"seen": 3, "expected": 3},
            "confirmedVehicleCoverage": {"seen": 2, "expected": 3},
            "observedUniqueHealthPerSecond": 0.75,
            "acceptedUniqueHealthPerSecond": 0.5,
            "duplicateHealthDeliveries": 1,
            "conflictingDeliveries": 0,
            "analyticsParserRejectedLines": 0,
            "analyticsValidationRejectedLines": 1,
            "ingressRejectedDeliveries": None,
        }
        summary_validator = validator("summary")

        def check_result(manifest_path, capture_path, validation_rejects):
            result = pipeline.run_capture(manifest_path=manifest_path, capture_path=capture_path)
            summary_validator.validate(result)
            expected_metrics = dict(expected, analyticsValidationRejectedLines=validation_rejects)
            self.assertEqual({metric: result[metric] for metric in expected_metrics}, expected_metrics)
            self.assertEqual(result["evidence"], manifest["evidence"])

        # The wrong sequence is structurally valid but unmatched. The unauthorized
        # session is a validation reject. Neither confirms vehicle-003.
        check_result(manifest_path, capture_path, validation_rejects=1)

        # Independently change the remaining join fields on receipts for vehicle-003.
        # Each probe would confirm it if its changed field were ignored.
        exact_ref = {key: rows[2]["payload"][key] for key in rows[7]["payload"]["observationRef"]}
        template = deepcopy(rows[7])
        template["payload"]["observationRef"] = exact_ref
        probes = []
        for field, value in (
            ("eventId", "vehicle-003-other"),
            ("frame", exact_ref["frame"] + 1),
            ("sourceTimestamp", exact_ref["sourceTimestamp"].replace("Z", "+00:00")),
        ):
            probe = deepcopy(template)
            probe["payload"]["observationRef"][field] = value
            probes.append(probe)

        other_vehicle = deepcopy(template)
        other_vehicle["payload"]["vehicleId"] = "vehicle-001"
        other_vehicle["topic"] = "sdv/vehicle-001/v2/health/receipt"
        probes.append(other_vehicle)
        other_generation = deepcopy(template)
        other_generation["payload"]["sessionGeneration"] += 1
        probes.append(other_generation)

        for probe in probes:
            row_validator.validate(probe)
        augmented = raw + b"".join((json.dumps(probe) + "\n").encode("utf-8") for probe in probes)
        with TemporaryDirectory() as temp_dir:
            temp_capture = Path(temp_dir) / "capture.jsonl"
            temp_manifest = Path(temp_dir) / "manifest.json"
            temp_capture.write_bytes(augmented)
            temp_manifest.write_text(
                json.dumps(dict(manifest, captureSha256=hashlib.sha256(augmented).hexdigest())),
                encoding="utf-8",
            )
            check_result(temp_manifest, temp_capture, validation_rejects=2)


    def test_status_reset_does_not_inflate_health_or_receipt_counts(self):
        from tempfile import TemporaryDirectory

        from jsonschema import Draft202012Validator, FormatChecker

        pipeline = import_module("analytics.beam.pipeline")
        fixture = FIXTURES / "status-correlation"
        manifest_path = fixture / "manifest.json"
        capture_path = fixture / "capture.jsonl"
        manifest = read_json(manifest_path)
        raw = capture_path.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), manifest["captureSha256"])
        lines = raw.splitlines(keepends=True)
        rows = [json.loads(line) for line in lines]
        self.assertEqual(len(rows), 11)

        contracts = Path(__file__).resolve().parents[1] / "analytics" / "beam" / "contracts"

        def validator(name):
            return Draft202012Validator(
                read_json(contracts / f"{name}.schema.json"), format_checker=FormatChecker()
            )

        validator("capture-manifest").validate(manifest)
        row_validator = validator("capture-row")
        for row in rows:
            row_validator.validate(row)
            if row["boundary"] != "healthReceipt":
                fingerprint_decoded_envelope(row["topic"], row["payload"])

        # Check the recovery reset against the existing C5 contract validator.
        health, reset = rows[2]["payload"], rows[6]["payload"]
        reference = {name: health[name] for name in reset["observationRef"]}
        validate_status_reference(reset, dict(health, observationRef=reference),
                                  source_silent=health["sourceSilent"])
        self.assertEqual((health["recoveryState"], reset["recoveryState"]), ("IN_PROGRESS", "NONE"))
        self.assertIsNotNone(health["recoveryStartedAt"])
        self.assertIsNone(reset["recoveryStartedAt"])
        self.assertFalse(health["sourceSilent"])
        self.assertTrue(reset["sourceSilent"])
        self.assertEqual((reset["health"], reset["faults"]), ("CRITICAL", ["LIDAR_OBSTRUCTION"]))

        expected = {
            "schemaVersion": "1.0.0",
            "scope": "SYNTHETIC_CHECK",
            "captureDurationSeconds": 4,
            "observedUniqueHealth": 3,
            "confirmedUniqueHealth": 2,
            "observedHealthByVehicle": {"vehicle-001": 1, "vehicle-002": 1, "vehicle-003": 1},
            "confirmedHealthByVehicle": {"vehicle-001": 1, "vehicle-002": 1, "vehicle-003": 0},
            "observedVehicleCoverage": {"seen": 3, "expected": 3},
            "confirmedVehicleCoverage": {"seen": 2, "expected": 3},
            "observedUniqueHealthPerSecond": 0.75,
            "acceptedUniqueHealthPerSecond": 0.5,
            "duplicateHealthDeliveries": 0,
            "analyticsParserRejectedLines": 0,
            "ingressRejectedDeliveries": None,
        }

        # Compare with the identical health and receipt records without statuses.
        without_status = b"".join(line for line, row in zip(lines, rows, strict=True)
                                  if row["boundary"] != "status")
        with TemporaryDirectory() as tmp:
            control_capture = Path(tmp) / "capture.jsonl"
            control_manifest = Path(tmp) / "manifest.json"
            control_capture.write_bytes(without_status)
            control_manifest.write_text(json.dumps(dict(
                manifest, captureSha256=hashlib.sha256(without_status).hexdigest(),
                evidence=dict(manifest["evidence"], status="NOT_CAPTURED"),
            )), encoding="utf-8")
            control = pipeline.run_capture(manifest_path=control_manifest, capture_path=control_capture)
        self.assertEqual({field: control[field] for field in expected}, expected)

        with TemporaryDirectory() as tmp:
            projection_path = Path(tmp) / "status-projection.json"
            result = pipeline.run_capture(
                manifest_path=manifest_path, capture_path=capture_path,
                status_projection_path=projection_path,
            )
            projections = read_json(projection_path)
        self.assertEqual([item["vehicleId"] for item in projections], ["vehicle-001", "vehicle-002"])
        self.assertEqual(projections[0]["observationRef"]["eventId"], rows[0]["payload"]["eventId"])
        self.assertEqual(projections[0]["health"], "HEALTHY")
        self.assertFalse(projections[0]["sourceSilent"])
        self.assertEqual(projections[1], {
            "vehicleId": "vehicle-002",
            "sessionId": health["sessionId"],
            "sessionGeneration": health["sessionGeneration"],
            "statusEventId": "reset-3",
            "statusRevision": 3,
            "statusWatermark": 3,
            "before": {
                "recoveryState": "IN_PROGRESS",
                "recoveryStartedAt": health["sourceTimestamp"],
                "sourceSilent": False,
            },
            "observationRef": reference,
            "recoveryState": "NONE",
            "recoveryStartedAt": None,
            "sourceSilent": True,
            "health": "CRITICAL",
            "faults": ["LIDAR_OBSTRUCTION"],
        })
        validator("summary").validate(result)
        self.assertEqual({field: result[field] for field in expected}, expected)
        self.assertEqual(result["observedUniqueStatus"], 2)
        self.assertEqual(result["duplicateStatusDeliveries"], 1)
        self.assertEqual(result["conflictingDeliveries"], 0)
        self.assertEqual(result["analyticsValidationRejectedLines"], 3)
        self.assertEqual(result["evidence"], manifest["evidence"])
        self.assertEqual(result["evidence"]["statusReadback"], "NOT_CAPTURED")
        self.assertEqual(result["episodes"], control["episodes"])


    def test_beam_rejects_numeric_underflow_before_float_conversion(self):
        from tempfile import TemporaryDirectory

        from ditto.c5_fingerprint import fingerprint_envelope

        pipeline = import_module("analytics.beam.pipeline")
        manifest = read_json(BASELINE / "manifest.json")
        manifest["evidence"]["healthReceipts"] = "CAPTURED"
        row = json.loads((BASELINE / "capture.jsonl").read_bytes().splitlines()[0])
        event = row["payload"]
        event.update(health="CRITICAL", faults=["LIDAR_OBSTRUCTION"])
        event["lidar"]["distanceMeters"] = "DISTANCE_TOKEN"
        receipt_payload = {
            **{key: event[key] for key in ("schemaVersion", "vehicleId", "sessionId", "sessionGeneration")},
            "observationRef": {key: event[key] for key in ("eventId", "sequence", "frame", "sourceTimestamp")},
        }
        receipt = {
            "boundary": "healthReceipt",
            "topic": row["topic"] + "/receipt",
            "payload": receipt_payload,
            "observedAt": "2026-01-01T00:00:00.300Z",
            "observerElapsedSeconds": 0.3,
        }
        envelope = json.dumps(event, separators=(",", ":")).encode("utf-8")
        self.assertEqual(envelope.count(b'"DISTANCE_TOKEN"'), 1)
        # Insert the original numeric token before either decoder sees the payload.
        for token, valid in ((b"0", True), (b"1e-6", True), (b"1e-400", False)):
            with self.subTest(token=token), TemporaryDirectory() as tmp:
                wire = envelope.replace(b'"DISTANCE_TOKEN"', token)
                if valid:
                    fingerprint_envelope(row["topic"], wire)
                else:
                    with self.assertRaises(EventError) as rejected:
                        fingerprint_envelope(row["topic"], wire)
                    self.assertEqual(rejected.exception.code, "NUMERIC_UNDERFLOW")

                wrapper = json.dumps(dict(row, payload="PAYLOAD_TOKEN"), separators=(",", ":")).encode("utf-8")
                raw = wrapper.replace(b'"PAYLOAD_TOKEN"', wire) + b"\n"
                raw += json.dumps(receipt, separators=(",", ":")).encode("utf-8") + b"\n"
                directory = Path(tmp)
                capture_path = directory / "capture.jsonl"
                capture_path.write_bytes(raw)
                manifest_path = directory / "manifest.json"
                manifest_path.write_text(json.dumps(dict(
                    manifest, captureSha256=hashlib.sha256(raw).hexdigest(),
                )), encoding="utf-8")

                summary = pipeline.run_capture(manifest_path=manifest_path, capture_path=capture_path)
                fields = (
                    "observedUniqueHealth", "confirmedUniqueHealth",
                    "observedUniqueHealthPerSecond", "acceptedUniqueHealthPerSecond",
                    "analyticsValidationRejectedLines", "analyticsParserRejectedLines",
                    "ingressRejectedDeliveries",
                )
                count = int(valid)
                self.assertEqual(
                    {**{key: summary[key] for key in fields},
                     "observedVehicles": summary["observedVehicleCoverage"]["seen"],
                     "confirmedVehicles": summary["confirmedVehicleCoverage"]["seen"],
                     "vehicleObserved": summary["observedHealthByVehicle"][event["vehicleId"]],
                     "vehicleConfirmed": summary["confirmedHealthByVehicle"][event["vehicleId"]],
                     "episodeCount": len(summary["episodes"] or [])},
                    {"observedUniqueHealth": count, "confirmedUniqueHealth": count,
                     "observedUniqueHealthPerSecond": count / 4, "acceptedUniqueHealthPerSecond": count / 4,
                     "analyticsValidationRejectedLines": int(not valid), "analyticsParserRejectedLines": 0,
                     "ingressRejectedDeliveries": None, "observedVehicles": count, "confirmedVehicles": count,
                     "vehicleObserved": count, "vehicleConfirmed": count, "episodeCount": count},
                )


class BeamEpisodeContractTest(unittest.TestCase):
    def run_episode_capture(self, fixture, *, drop_event=None, status_projection_path=None,
                            recovery_projection_path=None):
        from tempfile import TemporaryDirectory

        from jsonschema import Draft202012Validator, FormatChecker

        directory = FIXTURES / fixture
        manifest = read_json(directory / "manifest.json")
        raw = (directory / "capture.jsonl").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), manifest["captureSha256"])
        contracts = Path(__file__).resolve().parents[1] / "analytics" / "beam" / "contracts"

        def validator(name):
            return Draft202012Validator(
                read_json(contracts / f"{name}.schema.json"), format_checker=FormatChecker()
            )

        validator("capture-manifest").validate(manifest)
        row_validator = validator("capture-row")
        if drop_event is not None:
            retained = [line for line in raw.splitlines(keepends=True)
                        if json.loads(line)["payload"].get("eventId") != drop_event]
            self.assertEqual(len(retained), len(raw.splitlines()) - 1)
            raw = b"".join(retained)
            manifest["captureSha256"] = hashlib.sha256(raw).hexdigest()
        for line in raw.splitlines():
            row = json.loads(line)
            row_validator.validate(row)
            fingerprint_decoded_envelope(row["topic"], row["payload"])

        pipeline = import_module("analytics.beam.pipeline")
        with TemporaryDirectory() as tmp:
            capture_path = Path(tmp) / "capture.jsonl"
            manifest_path = Path(tmp) / "manifest.json"
            capture_path.write_bytes(raw)
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            summary = pipeline.run_capture(
                manifest_path=manifest_path, capture_path=capture_path,
                status_projection_path=status_projection_path,
                recovery_projection_path=recovery_projection_path,
            )
        validator("summary").validate(summary)
        return summary

    def test_fault_episode_counts_distinct_onsets(self):
        summary = self.run_episode_capture("episode-boundaries")
        episodes = summary["episodes"]
        self.assertIsNotNone(episodes, "The observed fault history must produce episode records.")
        self.assertEqual(
            [(item["vehicleId"], item["sessionId"], item["sessionGeneration"],
              item["faultCode"], item["onsetSourceTimestamp"]) for item in episodes],
            [("vehicle-002", "session-1", 1, "LIDAR_OBSTRUCTION", timestamp)
             for timestamp in ("2026-01-01T00:00:00.250Z", "2026-01-01T00:00:03.000Z")],
        )

    def test_status_reset_interrupts_recovery_without_completion(self):
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as tmp:
            projection_path = Path(tmp) / "projection.json"
            summary = self.run_episode_capture(
                "interrupted-and-censored", status_projection_path=projection_path,
            )
            projection, = read_json(projection_path)

        self.assertEqual(projection["vehicleId"], "vehicle-002")
        self.assertEqual(projection["before"]["recoveryState"], "IN_PROGRESS")
        self.assertEqual(projection["recoveryState"], "NONE")
        self.assertIsNone(projection["recoveryStartedAt"])
        self.assertTrue(projection["sourceSilent"])
        self.assertEqual((projection["health"], projection["faults"]),
                         ("CRITICAL", ["LIDAR_OBSTRUCTION"]))
        self.assertIsNotNone(summary["episodes"], "An interrupted recovery must retain the open fault.")
        vehicle_episodes = [item for item in summary["episodes"] if item["vehicleId"] == "vehicle-002"]
        self.assertEqual(len(vehicle_episodes), 1)
        self.assertEqual(vehicle_episodes[0]["onsetSourceTimestamp"], "2026-01-01T00:00:00.250Z")
        self.assertEqual(vehicle_episodes[0]["state"], "RIGHT_CENSORED")
        self.assertIsNone(vehicle_episodes[0]["completedSourceTimestamp"])
        self.assertIsNone(vehicle_episodes[0]["observedDurationSeconds"])

    def test_recovery_duration_requires_complete_sequence(self):
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as tmp:
            projection = Path(tmp) / "recovery.json"
            summary = self.run_episode_capture("episode-boundaries", recovery_projection_path=projection)
            recovery_window, = read_json(projection)
        self.assertEqual(recovery_window["recoveryStartedAt"], "2026-01-01T00:00:00.350Z")
        self.assertEqual(recovery_window["completedSourceTimestamp"], "2026-01-01T00:00:02.350Z")
        self.assertEqual(recovery_window["recoveryWindowSeconds"], 2.0)
        self.assertIsNotNone(summary["episodes"], "The complete sequence must yield a recovery record.")
        completed = [item for item in summary["episodes"] if item["state"] == "COMPLETED"]
        self.assertEqual(len(completed), 1)
        recovery = completed[0]
        self.assertEqual(recovery["onsetSourceTimestamp"], "2026-01-01T00:00:00.250Z")
        self.assertEqual(recovery["completedSourceTimestamp"], "2026-01-01T00:00:02.350Z")
        duration = (parse_timestamp(recovery["completedSourceTimestamp"])
                    - parse_timestamp(recovery["onsetSourceTimestamp"])).total_seconds()
        self.assertEqual(duration, 2.1)
        self.assertAlmostEqual(recovery["observedDurationSeconds"], duration)
        self.assertIsNone(recovery["confirmedDurationSeconds"])
        self.assertIsNone(recovery["clearToRecoverySeconds"])

    def test_missing_observation_cannot_certify_recovery(self):
        # Omitting the 0.750 s sample leaves a 0.900 s gap during recovery.
        # The later HEALTHY row remains authoritative as a health classification.
        summary = self.run_episode_capture("episode-boundaries", drop_event="vehicle-002-s1-0.5")
        self.assertIsNotNone(summary["episodes"], "Keep the known onset when continuity is missing.")
        episodes = summary["episodes"]
        self.assertEqual(len(episodes), 3)
        post_gap, incomplete, subsequent = episodes
        self.assertEqual(post_gap["state"], "GAP")
        self.assertIsNone(post_gap["onsetSourceTimestamp"])
        self.assertEqual(incomplete["state"], "GAP")
        self.assertEqual(incomplete["onsetSourceTimestamp"], "2026-01-01T00:00:00.250Z")
        self.assertEqual(subsequent["state"], "RIGHT_CENSORED")
        for episode in episodes:
            self.assertIsNone(episode["completedSourceTimestamp"])
            self.assertIsNone(episode["observedDurationSeconds"])
            self.assertIsNone(episode["confirmedDurationSeconds"])
            self.assertIsNone(episode["clearToRecoverySeconds"])

    def test_left_and_right_censored_episodes_are_not_invented(self):
        summary = self.run_episode_capture("interrupted-and-censored")
        self.assertIsNotNone(summary["episodes"], "Censored intervals must be represented explicitly.")
        episodes = summary["episodes"]
        self.assertEqual(
            [(item["vehicleId"], item["sessionId"], item["sessionGeneration"], item["faultCode"],
              item["state"], item["onsetSourceTimestamp"]) for item in episodes],
            [
                ("vehicle-001", "session-1", 1, "LIDAR_SENSOR_FAILURE", "BOTH_CENSORED", None),
                ("vehicle-002", "session-1", 1, "LIDAR_OBSTRUCTION", "RIGHT_CENSORED",
                 "2026-01-01T00:00:00.250Z"),
                ("vehicle-003", "session-1", 1, "LIDAR_OBSTRUCTION", "RIGHT_CENSORED",
                 "2026-01-01T00:00:00.250Z"),
            ],
        )
        for episode in episodes:
            self.assertIsNone(episode["completedSourceTimestamp"])
            self.assertIsNone(episode["observedDurationSeconds"])
            self.assertIsNone(episode["confirmedDurationSeconds"])
            self.assertIsNone(episode["clearToRecoverySeconds"])


    def test_confirmed_recovery_requires_complete_persistence_evidence(self):
        from copy import deepcopy
        from tempfile import TemporaryDirectory

        from jsonschema import Draft202012Validator, FormatChecker

        pipeline = import_module("analytics.beam.pipeline")
        directory = FIXTURES / "confirmed-recovery"
        manifest = read_json(directory / "manifest.json")
        capture = (directory / "capture.jsonl").read_bytes()
        self.assertEqual(hashlib.sha256(capture).hexdigest(), manifest["captureSha256"])
        rows = [json.loads(line) for line in capture.splitlines()]
        contracts = Path(__file__).resolve().parents[1] / "analytics" / "beam" / "contracts"

        def validator(name):
            return Draft202012Validator(
                read_json(contracts / f"{name}.schema.json"), format_checker=FormatChecker()
            )

        validator("capture-manifest").validate(manifest)
        row_validator = validator("capture-row")
        summary_validator = validator("summary")
        missing_id = "vehicle-002-s1-0.5"

        def is_intermediate_receipt(row):
            return (row["boundary"] == "healthReceipt"
                    and row["payload"]["observationRef"]["eventId"] == missing_id)

        intermediate, = [row for row in rows if is_intermediate_receipt(row)]
        missing = [row for row in rows if not is_intermediate_receipt(row)]
        unrelated = deepcopy(intermediate)
        unrelated["payload"]["observationRef"]["eventId"] = "uncaptured-health"
        duplicate = dict(intermediate, observedAt="2026-01-01T00:00:02.500Z",
                         observerElapsedSeconds=2.5)
        gap = [row for row in missing if row["payload"].get("eventId") != missing_id]
        provenance = directory / "provenance.txt"
        digest = "ac701ca65ed24b1d8992a75ce0788e31475c017afc97dd1a552c9d3f6070fc7e"

        for label, records, observed, confirmed, state in (
            ("all health receipts", rows, 10, 8, "COMPLETED"),
            ("missing intermediate receipt", missing, 10, 7, "COMPLETED"),
            ("unrelated receipt", [*missing, unrelated], 10, 7, "COMPLETED"),
            ("duplicate receipt", [*rows, duplicate], 10, 8, "COMPLETED"),
            ("observation gap", gap, 9, 7, "GAP"),
        ):
            with self.subTest(case=label), TemporaryDirectory() as tmp:
                work = Path(tmp)
                for row in records:
                    row_validator.validate(row)
                indexed = sorted(records, key=lambda row: row["observedAt"])
                raw = capture if records is rows else b"".join(
                    (json.dumps(row) + "\n").encode("utf-8") for row in indexed
                )
                payload = work / "capture.jsonl"
                payload.write_bytes(raw)
                context = work / "manifest.json"
                context.write_text(json.dumps(dict(
                    manifest, captureSha256=hashlib.sha256(raw).hexdigest(),
                )), encoding="utf-8")
                summary = pipeline.run_capture(manifest_path=context, capture_path=payload)
                summary_validator.validate(summary)
                self.assertEqual(summary["scope"], "SYNTHETIC_CHECK")
                self.assertEqual(summary["observedUniqueHealth"], observed)
                self.assertEqual(summary["confirmedUniqueHealth"], confirmed)
                self.assertEqual(summary["evidence"]["statusReadback"], "NOT_CAPTURED")
                if state == "GAP":
                    post_gap, episode = summary["episodes"]
                    self.assertEqual(post_gap["state"], "GAP")
                    self.assertIsNone(post_gap["onsetSourceTimestamp"])
                    self.assertIsNone(post_gap["observedDurationSeconds"])
                else:
                    episode, = summary["episodes"]
                self.assertEqual(episode["state"], state)
                self.assertEqual(episode["onsetSourceTimestamp"], "2026-01-01T00:00:00.250Z")
                if state == "COMPLETED":
                    self.assertEqual(episode["completedSourceTimestamp"], "2026-01-01T00:00:02.350Z")
                    self.assertEqual(episode["observedDurationSeconds"], 2.1)
                else:
                    self.assertIsNone(episode["completedSourceTimestamp"])
                    self.assertIsNone(episode["observedDurationSeconds"])
                self.assertIsNone(episode["confirmedDurationSeconds"])
                self.assertIsNone(episode["clearToRecoverySeconds"])

                if records is rows:
                    output = work / "out"
                    pipeline.write_outputs(summary, output, sidecars=[("provenance", provenance, digest)])
                    metadata = read_json(output / "run-metadata.json")
                    self.assertEqual(metadata["sidecars"]["provenance"]["sha256"], digest)
                    self.assertEqual(read_json(output / "summary.json"), summary)
                    with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                        pipeline.write_outputs(
                            summary, work / "bad", sidecars=[("provenance", provenance, "0" * 64)],
                        )

        # The applied reset is observed, and status readback is unavailable.
        reset_summary = self.run_episode_capture("interrupted-and-censored")
        self.assertEqual(reset_summary["observedUniqueStatus"], 1)
        self.assertEqual(reset_summary["evidence"]["statusReadback"], "NOT_CAPTURED")
        reset_episode, = [item for item in reset_summary["episodes"]
                          if item["vehicleId"] == "vehicle-002"]
        self.assertEqual(reset_episode["state"], "RIGHT_CENSORED")
        self.assertIsNone(reset_episode["confirmedDurationSeconds"])


if __name__ == "__main__":
    unittest.main()
