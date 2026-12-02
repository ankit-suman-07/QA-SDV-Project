"""Validate scoped C5 status readback records without inferring history completeness."""

import hashlib
import hmac
from pathlib import Path

from analytics.beam.pipeline import _parse_json, _validator
from ditto.c5_fingerprint import fingerprint_decoded_envelope
from ditto.mqtt_ingress import timestamp_key


SCOPE_FIELDS = ("vehicleId", "sessionId", "sessionGeneration")
RUN_FIELDS = ("runId", "scope", "implementationSha", "captureSha256")
REFERENCE_FIELDS = ("eventId", "sequence", "frame", "sourceTimestamp")


def _status_key(record):
    return tuple(record[field] for field in (*SCOPE_FIELDS, "statusRevision"))


def validate_status_readback(sidecar_path, expected_sha256, *, manifest_path, capture_path):
    """Return matched records only. The caller still owns provenance and completeness."""
    raw = Path(sidecar_path).read_bytes()
    if not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), expected_sha256):
        raise ValueError("Status readback SHA-256 mismatch")
    sidecar = _parse_json(raw)
    _validator("status-readback").validate(sidecar)
    manifest = _parse_json(Path(manifest_path).read_bytes())
    _validator("capture-manifest").validate(manifest)
    if any(sidecar[field] != manifest[field] for field in RUN_FIELDS):
        raise ValueError("Status readback does not match the capture manifest")
    if manifest["scope"] == "RECORDED_MQTT" and manifest["implementationSha"] is None:
        raise ValueError("Recorded readback requires a capture implementation revision")
    if manifest["evidence"]["status"] != "CAPTURED":
        raise ValueError("Status observation channel was not captured")

    authorized = {}
    for vehicle, sessions in manifest["authorizedSessions"].items():
        identities = {(item["sessionId"], item["sessionGeneration"]) for item in sessions}
        if (len({session for session, _ in identities}) != len(sessions)
                or len({generation for _, generation in identities}) != len(sessions)
                or any(type(generation) is not int for _, generation in identities)):
            raise ValueError("Ambiguous readback session authorization")
        authorized[vehicle] = identities

    start = timestamp_key(manifest["windowStart"])
    end = timestamp_key(manifest["windowEnd"])
    cutoff = timestamp_key(sidecar["evidenceCutoff"])
    if not start < end <= cutoff:
        raise ValueError("Invalid capture window or evidence cutoff")

    raw_capture = Path(capture_path).read_bytes()
    if hashlib.sha256(raw_capture).hexdigest() != manifest["captureSha256"]:
        raise ValueError("Capture SHA-256 mismatch")
    statuses = {}
    row_validator = _validator("capture-row")
    for line in raw_capture.splitlines():
        row = _parse_json(line)
        if not isinstance(row, dict) or row.get("boundary") != "status":
            continue
        row_validator.validate(row)
        candidate = fingerprint_decoded_envelope(row["topic"], row["payload"])
        key = _status_key(candidate.envelope)
        variants = statuses.setdefault(key, {})
        variants.setdefault(candidate.sha256, None)
        if "observedAt" in row:
            observed = timestamp_key(row["observedAt"])
            if start <= observed < end:
                previous = variants.get(candidate.sha256)
                earliest = observed if previous is None else min(observed, previous[1])
                variants[candidate.sha256] = (candidate.envelope, earliest)

    seen_revisions = set()
    seen_ids = set()
    for record in sidecar["records"]:
        key = _status_key(record)
        vehicle, session, generation, revision = key
        reference = record["observationRef"]
        if any(type(value) is not int for value in
               (generation, revision, reference["sequence"], reference["frame"])):
            raise ValueError("Readback counters require integer tokens")
        if (session, generation) not in authorized[vehicle]:
            raise ValueError("Unauthorized readback session")
        scope = key[:3]
        if key in seen_revisions or (scope, record["idHash"]) in seen_ids:
            raise ValueError("Repeated readback revision or status ID")
        seen_revisions.add(key)
        seen_ids.add((scope, record["idHash"]))

        variants = statuses.get(key, {})
        if len(variants) != 1:
            raise ValueError("Missing or ambiguous captured status revision")
        fingerprint, captured = next(iter(variants.items()))
        if captured is None:
            raise ValueError("Status observation time is missing or outside the capture window")
        status, observed = captured
        if reference != status["observationRef"]:
            raise ValueError("Status observation reference mismatch")
        id_hash = hashlib.sha256(status["statusEventId"].encode("utf-8")).hexdigest()
        if record["idHash"] != id_hash or record["fingerprint"] != fingerprint:
            raise ValueError("Status ID hash or fingerprint mismatch")
        if not observed <= timestamp_key(record["readbackAt"]) < cutoff:
            raise ValueError("Status readback ordering or cutoff is unsupported")

    return tuple(sidecar["records"])
