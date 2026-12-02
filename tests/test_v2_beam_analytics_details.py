"""Test-first checks for the independent Beam companion report."""

import hashlib
import json
import os
from copy import deepcopy
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timedelta

import pytest
from jsonschema import Draft202012Validator, FormatChecker


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/v2/beam"
CONTRACTS = ROOT / "analytics/beam/contracts"
BOUNDARIES = ("health", "status", "healthReceipt")


def json_bytes(value):
    return json.dumps(value, separators=(",", ":")).encode("utf-8")


def document(path):
    return json.loads(path.read_bytes())


def validator(name):
    schema = document(CONTRACTS / f"{name}.schema.json")
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


def input_counts(rows, eligible, duplicates=(0, 0, 0), *, parser=0, semantic=0,
                 conflicts=0, reasons=None):
    return {
        "capturedRows": rows,
        "eligibleByBoundary": dict(zip(BOUNDARIES, eligible, strict=True)),
        "exactDuplicatesByBoundary": dict(zip(BOUNDARIES, duplicates, strict=True)),
        "parserRejectedRows": parser,
        "semanticRejectedRows": semantic,
        "conflictingRows": conflicts,
        "rejectionReasons": reasons or {},
        "ingressRejectedDeliveries": None,
    }


def fleet(onsets, samples=0, total_ms=0, **exclusions):
    return {
        "knownObservedOnsets": onsets,
        "eligibleCompletedSamples": samples,
        "observedDurationSumMs": total_ms,
        "observedDurationMeanMs": total_ms / samples if samples else None,
        "excludedIntervals": sum(exclusions.values()),
        "exclusionsByReason": exclusions,
    }


def capture_data(case):
    source_name = {
        "gap": "episode-boundaries", "numeric-and-conflicts": "three-vehicle-baseline",
        "weighted": "episode-boundaries",
    }.get(case, case)
    fixture = FIXTURES / source_name
    manifest = document(fixture / "manifest.json")
    raw = (fixture / "capture.jsonl").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == manifest["captureSha256"]
    lines = raw.splitlines()
    if case == "gap":
        lines = [line for line in lines if b'"eventId":"vehicle-002-s1-0.5"' not in line]
    elif case == "numeric-and-conflicts":
        conflicting = json.loads(lines[0])
        conflicting["payload"]["processingTimestamp"] = "2026-01-01T00:00:00.020Z"
        underflow = json.loads(lines[1])
        underflow["payload"].update(health="CRITICAL", faults=["LIDAR_OBSTRUCTION"])
        underflow["payload"]["lidar"]["distanceMeters"] = "DISTANCE_TOKEN"
        wire = json_bytes(underflow).replace(b'"DISTANCE_TOKEN"', b"1e-400")
        lines = [lines[0], json_bytes(conflicting), wire, lines[2], lines[2], b'{"boundary":', b""]
    elif case == "weighted":
        sequence = [row for row in map(json.loads, lines[:10]) if row["payload"]["vehicleId"] == "vehicle-002"]
        peer = deepcopy(sequence)
        for row in peer:
            event = row["payload"]
            event.update(vehicleId="vehicle-003", eventId=event["eventId"].replace("vehicle-002", "vehicle-003"))
            row["topic"] = "sdv/vehicle-003/v2/health"
        peer[1]["payload"].update(sourceTimestamp="2026-01-01T00:00:00.150Z",
                                  processingTimestamp="2026-01-01T00:00:00.160Z", simulationSeconds=100.15)
        peer[1].update(observedAt="2026-01-01T00:00:00.170Z", observerElapsedSeconds=0.17)

        later = deepcopy(sequence)
        for row in later:
            event = row["payload"]
            for key in ("sourceTimestamp", "processingTimestamp", "recoveryStartedAt"):
                if event[key] is not None:
                    event[key] = shift(event[key])
            event.update(eventId=event["eventId"] + "-later", sequence=event["sequence"] + 100,
                         frame=event["frame"] + 100, simulationSeconds=event["simulationSeconds"] + 3)
            row.update(observedAt=shift(row["observedAt"]),
                       observerElapsedSeconds=round(row["observerElapsedSeconds"] + 3, 3))

        manifest["windowEnd"] = "2026-01-01T00:00:07.000Z"
        manifest["evidence"]["status"] = "NOT_CAPTURED"
        lines = [json_bytes(row) for row in sorted([*sequence, *peer, *later], key=lambda row: row["observedAt"])]

    raw = b"".join(line + b"\n" for line in lines)
    return dict(manifest, runId=case, captureSha256=hashlib.sha256(raw).hexdigest()), raw


def shift(timestamp):
    return (datetime.fromisoformat(timestamp) + timedelta(seconds=3)).isoformat(
        timespec="milliseconds"
    ).replace("+00:00", "Z")


@pytest.mark.parametrize(("case", "accounting", "recovery"), [
    ("three-vehicle-baseline", input_counts(5, (3, 0, 0), (1, 0, 0),
                                          parser=1, reasons={"MALFORMED_JSON": 1}), fleet(0)),
    ("episode-boundaries", input_counts(14, (13, 1, 0)), fleet(2, 1, 2100, RIGHT_CENSORED=1)),
    ("interrupted-and-censored", input_counts(7, (6, 1, 0)), fleet(2, BOTH_CENSORED=1, RIGHT_CENSORED=2)),
    ("gap", input_counts(13, (12, 1, 0)), fleet(2, GAP=2, RIGHT_CENSORED=1)),
    ("numeric-and-conflicts", input_counts(
        7, (1, 0, 0), (1, 0, 0), parser=2, semantic=1, conflicts=2,
        reasons={"MALFORMED_JSON": 2, "NUMERIC_UNDERFLOW": 1, "EVENT_ID_CONFLICT": 2}),
     dict(fleet(None), excludedIntervals=None)),
    ("receipt-correlation", input_counts(9, (3, 0, 3), (1, 0, 1),
                                        semantic=1, reasons={"UNAUTHORIZED_SESSION": 1}), fleet(0)),
    ("status-correlation", input_counts(
        11, (3, 2, 2), (0, 1, 0), semantic=3,
        reasons={"OUT_OF_ORDER": 1, "REFERENCE_MISMATCH": 1, "UNAUTHORIZED_SESSION": 1}),
     fleet(0, BOTH_CENSORED=1)),
    ("weighted", input_counts(24, (24, 0, 0)), fleet(3, 3, 6400)),
])
def test_cli_exports_versioned_companion_report(tmp_path, case, accounting, recovery):
    manifest, raw = capture_data(case)
    validator("capture-manifest").validate(manifest)
    report_validator = validator("analytics-details")
    capture = tmp_path / "capture.jsonl"
    capture.write_bytes(raw)
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_bytes(json_bytes(manifest))
    output = tmp_path / "out"
    command = [
        sys.executable, "-B", "-m", "analytics.beam.pipeline",
        "--manifest", str(manifest_path), "--capture", str(capture), "--output-dir", str(output),
    ]
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, (str(ROOT), os.environ.get("PYTHONPATH")))))
    first = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=90, check=False)
    assert first.returncode == 0, first.stderr
    summary = document(output / "summary.json")
    validator("summary").validate(summary)
    if case == "three-vehicle-baseline":
        assert summary == document(FIXTURES / case / "expected-summary.json")
        durable = ROOT / "analytics/beam/examples/three-vehicle-baseline/summary.csv"
        assert (output / "summary.csv").read_bytes() == durable.read_bytes()
    assert summary["analyticsParserRejectedLines"] == accounting["parserRejectedRows"]
    assert summary["analyticsValidationRejectedLines"] == accounting["semanticRejectedRows"] + accounting["conflictingRows"]
    assert summary["ingressRejectedDeliveries"] is None

    report_path = output / "analytics-details.json"
    assert report_path.is_file(), "DirectRunner completed, but the CLI did not export analytics-details.json"
    report = document(report_path)
    report_validator.validate(report)
    metadata = document(output / "run-metadata.json")
    assert report["schemaVersion"] == "1.0.0"
    for field in ("runId", "scope", "implementationSha", "captureSha256"):
        assert report[field] == summary[field]
    assert report["analyticsPipelineRevision"] == metadata["analyticsPipelineRevision"]
    actual = report["inputAccounting"]
    assert actual == accounting
    assert actual["capturedRows"] == (
        sum(actual["eligibleByBoundary"].values()) + sum(actual["exactDuplicatesByBoundary"].values())
        + actual["parserRejectedRows"] + actual["semanticRejectedRows"] + actual["conflictingRows"]
    )
    observed = dict(report["fleetRecovery"])
    mean = observed.pop("observedDurationMeanMs")
    expected = dict(recovery)
    expected_mean = expected.pop("observedDurationMeanMs")
    assert observed == expected
    if expected_mean is None:
        assert mean is None
    else:
        assert mean == pytest.approx(expected_mean)

    if case == "three-vehicle-baseline":
        original = {path.name: path.read_bytes() for path in output.iterdir()}
        assert original["analytics-details.json"] == (
            json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
        ).encode("utf-8")
        second = subprocess.run(command, cwd=ROOT, env=env, capture_output=True,
                                text=True, timeout=90, check=False)
        assert second.returncode == 0, second.stderr
        assert {path.name: path.read_bytes() for path in output.iterdir()} == original
