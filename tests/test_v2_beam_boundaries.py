"""Synthetic boundary regressions for the bounded Beam CLI."""

from copy import deepcopy
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from ditto.c5_fingerprint import fingerprint_decoded_envelope


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/v2/beam"
OUTPUT_NAMES = ("summary.json", "summary.csv", "run-metadata.json", "analytics-details.json")
SCOPE = ("schemaVersion", "vehicleId", "sessionId", "sessionGeneration")
REF = ("eventId", "sequence", "frame", "sourceTimestamp")


def read(path):
    return json.loads(path.read_bytes())


def validator(name):
    return Draft202012Validator(
        read(ROOT / "analytics/beam/contracts" / f"{name}.schema.json"), format_checker=FormatChecker()
    )


def fixture(name):
    folder = FIXTURES / name
    manifest = read(folder / "manifest.json")
    raw = (folder / "capture.jsonl").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == manifest["captureSha256"]
    return manifest, [json.loads(line) for line in raw.splitlines() if line.startswith(b'{"boundary":"health"')]


def prepare(tmp_path, manifest, rows=()):
    raw = b"".join((json.dumps(row, separators=(",", ":")) + "\n").encode("utf-8") for row in rows)
    capture = tmp_path / "capture.jsonl"
    capture.write_bytes(raw)
    context = tmp_path / "manifest.json"
    manifest = dict(manifest, captureSha256=hashlib.sha256(raw).hexdigest())
    context.write_text(json.dumps(manifest), encoding="utf-8")
    assert manifest["scope"] == "SYNTHETIC_CHECK"
    assert hashlib.sha256(capture.read_bytes()).hexdigest() == read(context)["captureSha256"]
    for row in rows:
        validator("capture-row").validate(row)
        if row["boundary"] != "healthReceipt":
            fingerprint_decoded_envelope(row["topic"], row["payload"])
    return context, capture


def run_cli(context, capture, output):
    return subprocess.run(
        [sys.executable, "-B", "-m", "analytics.beam.pipeline",
         "--manifest", str(context), "--capture", str(capture), "--output-dir", str(output)],
        cwd=ROOT, capture_output=True, text=True, check=False, timeout=90,
    )


def snapshot(directory):
    return {path.name: path.read_bytes() for path in directory.iterdir()} if directory.exists() else {}


def load_outputs(output):
    summary = read(output / "summary.json")
    details = read(output / "analytics-details.json")
    validator("summary").validate(summary)
    validator("analytics-details").validate(details)
    assert summary["scope"] == details["scope"] == "SYNTHETIC_CHECK"
    assert details["captureSha256"] == summary["captureSha256"]
    assert details["analyticsPipelineRevision"] == read(output / "run-metadata.json")["analyticsPipelineRevision"]
    return summary, details


@pytest.mark.parametrize("captured", [False, True], ids=["evidence-unavailable", "evidence-captured-empty"])
def test_empty_capture_preserves_zero_and_null_semantics(tmp_path, captured):
    manifest, _ = fixture("three-vehicle-baseline")
    for channel in ("status", "healthReceipts"):
        manifest["evidence"][channel] = "CAPTURED" if captured else "NOT_CAPTURED"
    context, capture = prepare(tmp_path, manifest)
    validator("capture-manifest").validate(read(context))
    output = tmp_path / "out"
    first = run_cli(context, capture, output)
    assert first.returncode == 0, first.stderr
    summary, details = load_outputs(output)
    assert summary["captureDurationSeconds"] == 4
    assert summary["observedUniqueHealth"] == 0
    assert summary["observedVehicleCoverage"] == {"seen": 0, "expected": 3}
    assert summary["observedUniqueHealthPerSecond"] == 0
    assert summary["episodes"] is None
    expected = 0 if captured else None
    assert summary["confirmedUniqueHealth"] == expected
    assert set(summary["confirmedHealthByVehicle"].values()) == {expected}
    assert summary["acceptedUniqueHealthPerSecond"] == expected
    assert summary["confirmedVehicleCoverage"] == ({"seen": 0, "expected": 3} if captured else None)
    assert summary["observedUniqueStatus"] == expected
    assert details["inputAccounting"]["capturedRows"] == 0
    assert details["inputAccounting"]["ingressRejectedDeliveries"] is None
    assert details["fleetRecovery"]["eligibleCompletedSamples"] == 0
    assert details["fleetRecovery"]["observedDurationSumMs"] == 0
    assert details["fleetRecovery"]["observedDurationMeanMs"] is None

    rebuilt = {}
    with (output / "summary.csv").open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            *parents, leaf = row["field"].split(".")
            node = rebuilt
            for parent in parents:
                node = node.setdefault(parent, {})
            node[leaf] = json.loads(row["value"])
    assert rebuilt == summary
    before = snapshot(output)
    assert set(before) == set(OUTPUT_NAMES)
    second = run_cli(context, capture, output)
    assert second.returncode == 0, second.stderr
    assert snapshot(output) == before


@pytest.mark.parametrize("invalid", ["windowStart", "windowEnd", "zero-duration"])
def test_invalid_capture_window_preserves_input_and_output_bytes(tmp_path, invalid):
    manifest, _ = fixture("three-vehicle-baseline")
    if invalid == "zero-duration":
        manifest["windowEnd"] = manifest["windowStart"]
        message = "Capture window must have positive duration"
    else:
        del manifest[invalid]
        message = f"'{invalid}' is a required property"
    context, capture = prepare(tmp_path, manifest)
    inputs = {path: path.read_bytes() for path in (context, capture)}
    absent = tmp_path / "absent"
    existing = tmp_path / "existing"
    existing.mkdir()
    for name in OUTPUT_NAMES:
        (existing / name).write_bytes(f"Original {name}\n".encode("utf-8"))
    before = snapshot(existing)

    for output in (absent, existing):
        result = run_cli(context, capture, output)
        assert result.returncode != 0
        assert message in result.stderr
        assert "ZeroDivisionError" not in result.stderr
        assert all(path.read_bytes() == raw for path, raw in inputs.items())
    assert not absent.exists()
    assert snapshot(existing) == before


def evidence_row(observation, boundary, observed_at, elapsed, **fields):
    event = observation["payload"]
    suffix = "health/receipt" if boundary == "healthReceipt" else "status"
    return {
        "boundary": boundary, "topic": f"sdv/{event['vehicleId']}/v2/{suffix}",
        "observedAt": observed_at, "observerElapsedSeconds": elapsed,
        "payload": {
            **{key: event[key] for key in SCOPE},
            "observationRef": {key: event[key] for key in REF},
            **fields,
        },
    }


def test_unauthorized_generation_cannot_contribute_health_or_receipts(tmp_path):
    manifest, healthy = fixture("three-vehicle-baseline")
    manifest["evidence"]["healthReceipts"] = "CAPTURED"
    event = healthy[0]
    event["payload"].update(sessionId="session-2", sessionGeneration=2)
    receipt = evidence_row(event, "healthReceipt", "2026-01-01T00:00:00.200Z", 0.2)
    context, capture = prepare(tmp_path, manifest, [event, receipt])
    output = tmp_path / "out"
    result = run_cli(context, capture, output)
    assert result.returncode == 0, result.stderr
    summary, details = load_outputs(output)
    assert summary["observedUniqueHealth"] == summary["confirmedUniqueHealth"] == 0
    assert summary["observedUniqueHealthPerSecond"] == summary["acceptedUniqueHealthPerSecond"] == 0
    assert summary["observedVehicleCoverage"] == summary["confirmedVehicleCoverage"] == {"seen": 0, "expected": 3}
    assert summary["episodes"] is None
    assert summary["analyticsValidationRejectedLines"] == 2
    accounting = details["inputAccounting"]
    assert accounting["capturedRows"] == 2
    assert accounting["semanticRejectedRows"] == 2
    assert accounting["rejectionReasons"] == {"UNAUTHORIZED_SESSION": 2}
    assert set(accounting["eligibleByBoundary"].values()) == {0}
    assert accounting["ingressRejectedDeliveries"] is None
    assert details["fleetRecovery"]["eligibleCompletedSamples"] == 0


def test_authorized_generations_isolate_observations_receipts_status_and_episodes(tmp_path):
    manifest, health = fixture("episode-boundaries")
    manifest["authorizedSessions"]["vehicle-002"].append({"sessionId": "session-2", "sessionGeneration": 2})
    manifest["evidence"]["healthReceipts"] = "CAPTURED"
    baseline, fault = health[1], health[3]
    assert baseline["payload"]["vehicleId"] == fault["payload"]["vehicleId"] == "vehicle-002"
    successor = deepcopy(baseline)
    successor.update(observedAt="2026-01-01T00:00:01.050Z", observerElapsedSeconds=1.05)
    successor["payload"].update(
        sessionId="session-2", sessionGeneration=2, sourceTimestamp="2026-01-01T00:00:01.000Z",
        processingTimestamp="2026-01-01T00:00:01.010Z", simulationSeconds=101,
    )
    first_receipt = evidence_row(baseline, "healthReceipt", "2026-01-01T00:00:00.100Z", 0.1)
    second_receipt = evidence_row(successor, "healthReceipt", "2026-01-01T00:00:01.100Z", 1.1)
    wrong_scope = evidence_row(fault, "healthReceipt", "2026-01-01T00:00:01.110Z", 1.11,
                               sessionId="session-2", sessionGeneration=2)

    status_fields = dict(statusEventId="reset-1", statusRevision=1,
                         recoveryState="NONE", recoveryStartedAt=None)
    first_status = evidence_row(
        fault, "status", "2026-01-01T00:00:00.860Z", 0.86,
        evaluationTimestamp="2026-01-01T00:00:00.850Z", sourceSilent=True,
        health="CRITICAL", faults=["LIDAR_OBSTRUCTION"], **status_fields,
    )
    second_status = evidence_row(
        successor, "status", "2026-01-01T00:00:01.200Z", 1.2,
        evaluationTimestamp="2026-01-01T00:00:01.190Z", sourceSilent=False,
        health="HEALTHY", faults=[], **status_fields,
    )
    rows = [baseline, first_receipt, fault, first_status, successor, second_receipt, wrong_scope, second_status]
    context, capture = prepare(tmp_path, manifest, rows)
    output = tmp_path / "out"
    result = run_cli(context, capture, output)
    assert result.returncode == 0, result.stderr
    summary, details = load_outputs(output)
    assert summary["observedUniqueHealth"] == 3
    assert summary["confirmedUniqueHealth"] == 2
    assert summary["observedUniqueStatus"] == 2
    assert summary["duplicateHealthDeliveries"] == summary["duplicateStatusDeliveries"] == 0
    assert summary["conflictingDeliveries"] == summary["analyticsValidationRejectedLines"] == 0
    assert details["inputAccounting"]["eligibleByBoundary"] == {"health": 3, "healthReceipt": 3, "status": 2}
    episode, = summary["episodes"]
    assert (episode["vehicleId"], episode["sessionId"], episode["sessionGeneration"]) == (
        "vehicle-002", "session-1", 1,
    )
    assert episode["onsetSourceTimestamp"] == "2026-01-01T00:00:00.250Z"
    assert episode["state"] == "RIGHT_CENSORED"
    assert episode["completedSourceTimestamp"] is None
    assert details["fleetRecovery"]["eligibleCompletedSamples"] == 0


def test_recovery_after_observer_gap_excludes_both_intervals_from_average(tmp_path):
    manifest, rows = fixture("episode-boundaries")
    rows = [row for row in rows if row["payload"]["vehicleId"] == "vehicle-002"][:8]
    manifest["evidence"]["status"] = "NOT_CAPTURED"
    for row in rows[2:]:
        row["observerElapsedSeconds"] = round(row["observerElapsedSeconds"] + 0.6, 2)

    context, capture = prepare(tmp_path, manifest, rows)
    output = tmp_path / "out"
    result = run_cli(context, capture, output)
    assert result.returncode == 0, result.stderr
    summary, details = load_outputs(output)
    episodes = {episode["state"]: episode for episode in summary["episodes"]}
    assert set(episodes) == {"GAP", "LEFT_CENSORED"}
    assert episodes["GAP"]["onsetSourceTimestamp"] == "2026-01-01T00:00:00.250Z"
    assert episodes["GAP"]["completedSourceTimestamp"] is None
    assert episodes["LEFT_CENSORED"]["onsetSourceTimestamp"] is None
    assert episodes["LEFT_CENSORED"]["completedSourceTimestamp"] == "2026-01-01T00:00:02.350Z"
    assert all(episode["observedDurationSeconds"] is None for episode in episodes.values())
    recovery = details["fleetRecovery"]
    assert recovery["eligibleCompletedSamples"] == 0
    assert recovery["observedDurationMeanMs"] is None
    assert recovery["exclusionsByReason"] == {"GAP": 1, "LEFT_CENSORED": 1}


def test_capture_window_preserves_sub_microsecond_boundary_precision(tmp_path):
    manifest, rows = fixture("three-vehicle-baseline")
    manifest.update(windowStart="2026-01-01T00:00:01.0000001Z",
                    windowEnd="2026-01-01T00:00:01.0000004Z")
    for row, observed, elapsed in zip(rows[:3], (1, 3, 4), (0, 0.0000002, 0.0000002), strict=True):
        row["observedAt"] = f"2026-01-01T00:00:01.000000{observed}Z"
        row["observerElapsedSeconds"] = elapsed

    at_elapsed_end = dict(rows[0], observerElapsedSeconds=0.0000003)
    before_start = dict(rows[0], observedAt="2026-01-01T00:00:01.0000000Z")
    context, capture = prepare(tmp_path, manifest, [*rows[:3], at_elapsed_end, before_start])
    output = tmp_path / "out"
    result = run_cli(context, capture, output)
    assert result.returncode == 0, result.stderr
    summary, details = load_outputs(output)
    assert summary["captureDurationSeconds"] == 0.0000003
    assert summary["observedUniqueHealth"] == 2
    assert details["inputAccounting"]["rejectionReasons"] == {"OUTSIDE_CAPTURE_WINDOW": 3}
