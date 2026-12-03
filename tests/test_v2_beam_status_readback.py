"""Synthetic validation for scoped Ditto status-readback evidence."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest
from jsonschema import ValidationError

from analytics.beam.pipeline import run_capture, write_outputs
from analytics.beam.status_readback import validate_status_readback
from ditto.c5_fingerprint import fingerprint_decoded_envelope


FIXTURES = Path(__file__).parent / "fixtures" / "v2" / "beam"
CAPTURE = FIXTURES / "status-correlation"
SIDECAR = FIXTURES / "status-readback" / "readback.json"


def read(path):
    return json.loads(path.read_bytes())


def write(path, value):
    raw = (json.dumps(value) + "\n").encode()
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def validate(path, digest, *, manifest=CAPTURE / "manifest.json", capture=CAPTURE / "capture.jsonl"):
    return validate_status_readback(path, digest, manifest_path=manifest, capture_path=capture)


def test_synthetic_status_readback_matches_existing_c5_envelope():
    records = validate(SIDECAR, "219eea2fd6e69246b7faffb644693e7fa751c00e523d6346d285172275a120ff")
    record, = records
    assert record["vehicleId"] == "vehicle-002"
    assert record["statusRevision"] == 3
    assert record["observationRef"]["eventId"] == "vehicle-002-s1-0.1"


@pytest.mark.parametrize("field", tuple(read(SIDECAR)["records"][0]))
def test_status_readback_requires_every_record_field(tmp_path, field):
    sidecar = read(SIDECAR)
    del sidecar["records"][0][field]
    path = tmp_path / "readback.json"
    with pytest.raises(ValidationError, match="required property"):
        validate(path, write(path, sidecar))


@pytest.mark.parametrize(("field", "value", "message"), [
    ("vehicleId", "vehicle-003", "Missing or ambiguous"),
    ("sessionId", "other-session", "Unauthorized"),
    ("sessionGeneration", 2, "Unauthorized"),
    ("sessionGeneration", 1.0, "integer tokens"),
    ("statusRevision", 6, "Missing or ambiguous"),
    ("statusRevision", 3.0, "integer tokens"),
    ("idHash", "0" * 64, "ID hash or fingerprint"),
    ("fingerprint", "0" * 64, "ID hash or fingerprint"),
    ("readbackAt", "2026-01-01T00:00:00.959Z", "ordering or cutoff"),
    ("readbackAt", "2026-01-01T00:00:05.000Z", "ordering or cutoff"),
])
def test_status_readback_rejects_mismatched_evidence(tmp_path, field, value, message):
    sidecar = read(SIDECAR)
    sidecar["records"][0][field] = value
    path = tmp_path / "readback.json"
    with pytest.raises(ValueError, match=message):
        validate(path, write(path, sidecar))


@pytest.mark.parametrize(("field", "value"), [
    ("eventId", "uncaptured"),
    ("sequence", 3),
    ("frame", 103),
    ("sourceTimestamp", "2026-01-01T00:00:00.350+00:00"),
])
def test_status_readback_matches_complete_wire_reference(tmp_path, field, value):
    sidecar = read(SIDECAR)
    sidecar["records"][0]["observationRef"][field] = value
    path = tmp_path / "readback.json"
    with pytest.raises(ValueError, match="observation reference mismatch"):
        validate(path, write(path, sidecar))


def test_status_readback_rejects_ambiguous_generation_authorization(tmp_path):
    manifest = read(CAPTURE / "manifest.json")
    manifest["authorizedSessions"]["vehicle-002"].append({
        "sessionId": "another-session", "sessionGeneration": 1,
    })
    path = tmp_path / "manifest.json"
    write(path, manifest)
    with pytest.raises(ValueError, match="Ambiguous readback session authorization"):
        validate(SIDECAR, hashlib.sha256(SIDECAR.read_bytes()).hexdigest(), manifest=path)


def test_status_readback_checks_bytes_before_matching(tmp_path):
    with pytest.raises(ValueError, match="Status readback SHA-256 mismatch"):
        validate(SIDECAR, "0" * 64)
    capture = tmp_path / "capture.jsonl"
    capture.write_bytes((CAPTURE / "capture.jsonl").read_bytes() + b"\n")
    with pytest.raises(ValueError, match="Capture SHA-256 mismatch"):
        validate(SIDECAR, hashlib.sha256(SIDECAR.read_bytes()).hexdigest(), capture=capture)


@pytest.mark.parametrize("case", ["incomplete", "uncertain-order", "unresolved-write"])
def test_status_readback_does_not_confirm_a_recovery_history(tmp_path, case):
    fixture = FIXTURES / "confirmed-recovery"
    rows = [json.loads(line) for line in (fixture / "capture.jsonl").read_bytes().splitlines()]
    health = next(row["payload"] for row in rows
                  if row["boundary"] == "health" and row["payload"]["eventId"] == "vehicle-002-s1-2.1")
    status = {key: health[key] for key in ("schemaVersion", "vehicleId", "sessionId", "sessionGeneration",
                                           "health", "faults", "recoveryState", "recoveryStartedAt")}
    reference = {key: health[key] for key in ("eventId", "sequence", "frame", "sourceTimestamp")}
    status.update(observationRef=reference, statusEventId="after-recovery", statusRevision=1,
                  evaluationTimestamp="2026-01-01T00:00:03.000Z", sourceSilent=True)
    topic = "sdv/vehicle-002/v2/status"
    status_row = {"boundary": "status", "topic": topic, "payload": status,
                  "observedAt": "2026-01-01T00:00:03.010Z", "observerElapsedSeconds": 3.01}
    rows.append(status_row)
    if case == "uncertain-order":
        conflict = deepcopy(status_row)
        conflict["payload"]["statusEventId"] = "competing-status"
        conflict["observedAt"] = "2026-01-01T00:00:03.020Z"
        rows.append(conflict)

    capture = tmp_path / "capture.jsonl"
    raw = "".join(json.dumps(row) + "\n" for row in rows).encode()
    capture.write_bytes(raw)
    manifest = read(fixture / "manifest.json")
    manifest["captureSha256"] = hashlib.sha256(raw).hexdigest()
    manifest_path = tmp_path / "manifest.json"
    write(manifest_path, manifest)

    record = {key: status[key] for key in ("vehicleId", "sessionId", "sessionGeneration",
                                          "observationRef", "statusRevision")}
    record.update(
        idHash=hashlib.sha256(status["statusEventId"].encode()).hexdigest(),
        fingerprint=fingerprint_decoded_envelope(topic, status).sha256,
        readbackAt="2026-01-01T00:00:04.100Z",
    )
    sidecar = {key: manifest[key] for key in ("schemaVersion", "runId", "scope", "implementationSha",
                                             "captureSha256")}
    sidecar.update(evidenceCutoff="2026-01-01T00:00:05.000Z",
                   records=[] if case == "unresolved-write" else [record])
    path = tmp_path / "readback.json"
    digest = write(path, sidecar)
    if case == "uncertain-order":
        with pytest.raises(ValueError, match="Missing or ambiguous"):
            validate(path, digest, manifest=manifest_path, capture=capture)
    else:
        assert len(validate(path, digest, manifest=manifest_path, capture=capture)) == (
            0 if case == "unresolved-write" else 1
        )

    summary = run_capture(manifest_path=manifest_path, capture_path=capture)
    episode, = summary["episodes"]
    assert episode["observedDurationSeconds"] == 2.1
    assert episode["confirmedDurationSeconds"] is None
    assert summary["evidence"]["statusReadback"] == "NOT_CAPTURED"
    if case != "uncertain-order":
        output = tmp_path / "out"
        write_outputs(summary, output, sidecars=[("status-readback", path, digest)])
        assert read(output / "summary.json") == summary
        assert read(output / "run-metadata.json")["sidecars"]["status-readback"]["sha256"] == digest
