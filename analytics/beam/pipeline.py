"""Bounded synthetic health analytics using Apache Beam's local DirectRunner."""

import argparse
import csv
from collections import Counter
from decimal import Decimal
from fractions import Fraction
import hashlib
import json
from itertools import combinations
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

import apache_beam as beam
from apache_beam.runners.direct.direct_runner import BundleBasedDirectRunner
from apache_beam.runners.runner import PipelineState
from jsonschema import Draft202012Validator, FormatChecker, ValidationError

from analytics.beam.episodes import EpisodeHistory, ordered_episodes, utc_delta, utc_instant
from ditto.c5_fingerprint import (
    _finite_float,
    _reject_nonfinite,
    _safe_integer,
    fingerprint_decoded_envelope,
    validate_status_reference,
)
from ditto.mqtt_ingress import EventError, timestamp_key


SOURCE_FILES = (Path(__file__), Path(__file__).with_name("episodes.py"))
CONTRACTS = Path(__file__).with_name("contracts")
OUTPUT_NAMES = ("summary.json", "summary.csv", "run-metadata.json", "analytics-details.json")
SESSION_IDENTITY = ("vehicleId", "sessionId", "sessionGeneration")
OBSERVATION_REFERENCE = ("eventId", "sequence", "frame", "sourceTimestamp")
RECOVERY_FIELDS = ("recoveryState", "recoveryStartedAt", "sourceSilent")


def _capture_lines(path):
    # Preserve observer delivery order independently of Beam scheduling.
    with Path(path).open("rb") as stream:
        yield from enumerate(stream, start=1)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise EventError("DUPLICATE_KEY")
        result[key] = value
    return result


def _parse_json(raw):
    # Validate the original numeric tokens before decoded-envelope fingerprinting.
    return json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=_unique_object,
        parse_int=_safe_integer,
        parse_float=_finite_float,
        parse_constant=_reject_nonfinite,
    )


def _validator(name):
    return Draft202012Validator(
        json.loads((CONTRACTS / f"{name}.schema.json").read_bytes()),
        format_checker=FormatChecker(),
    )


def _sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _rejection(category, reason, count=1):
    return ((category, count), (f"reason:{reason}", count))


class ParseCapture(beam.DoFn):
    def __init__(self, sessions, start, end, duration, receipts_captured, status_captured):
        self.sessions = sessions
        self.receipts_captured = receipts_captured
        self.status_captured = status_captured
        self.start = start
        self.end = end
        self.duration = duration

    def setup(self):
        self.validator = _validator("capture-row")

    def process(self, indexed_line):
        line_number, line = indexed_line
        try:
            row = _parse_json(line)
        except EventError as error:
            category = "parser" if error.code == "DUPLICATE_KEY" else "validation"
            for count in _rejection(category, error.code):
                yield beam.pvalue.TaggedOutput("rejects", count)
            return
        except (ValueError, RecursionError) as error:
            reason = "INVALID_UNICODE" if isinstance(error, UnicodeDecodeError) else "MALFORMED_JSON"
            for count in _rejection("parser", reason):
                yield beam.pvalue.TaggedOutput("rejects", count)
            return

        try:
            self.validator.validate(row)
            boundary = row["boundary"]
            event = row["payload"]
            vehicle, session, generation = scope = tuple(event[field] for field in SESSION_IDENTITY)
            if type(generation) is not int or (session, generation) not in self.sessions[vehicle]:
                raise EventError("UNAUTHORIZED_SESSION")
            if "observedAt" in row:
                if not self.start <= utc_instant(row["observedAt"]) < self.end:
                    raise EventError("OUTSIDE_CAPTURE_WINDOW")
            if "observerElapsedSeconds" in row:
                if not 0 <= Fraction(str(row["observerElapsedSeconds"])) < self.duration:
                    raise EventError("OUTSIDE_CAPTURE_WINDOW")

            if boundary == "healthReceipt":
                reference = event["observationRef"]
                if not self.receipts_captured:
                    raise EventError("UNDECLARED_EVIDENCE")
                if row["topic"] != f"sdv/{vehicle}/v2/health/receipt":
                    raise EventError("TOPIC_MISMATCH")
                if any(type(reference[field]) is not int for field in ("sequence", "frame")):
                    raise EventError("INVALID_TYPE")
                key = scope + tuple(reference[field] for field in OBSERVATION_REFERENCE)
                yield beam.pvalue.TaggedOutput("receipts", (key, True))
                return

            candidate = fingerprint_decoded_envelope(row["topic"], event)
            if boundary == "status":
                if not self.status_captured:
                    raise EventError("UNDECLARED_EVIDENCE")
                yield beam.pvalue.TaggedOutput(
                    "status_history", (scope, (line_number, "status", event, candidate.canonical_bytes))
                )
                return

            if event["provenance"] != "SYNTHETIC":
                raise EventError("PROVENANCE_MISMATCH")
            key = scope + tuple(event[field] for field in OBSERVATION_REFERENCE)
        except (EventError, ValidationError, ValueError, RecursionError) as error:
            reason = getattr(error, "code", "SCHEMA_VALIDATION")
            for count in _rejection("validation", reason):
                yield beam.pvalue.TaggedOutput("rejects", count)
            return

        yield key[:4], (candidate.canonical_bytes, key, line_number, event, row.get("observerElapsedSeconds"))


class DeduplicateHealth(beam.DoFn):
    def process(self, group):
        identity, candidates = group
        candidates = iter(candidates)
        first = next(candidates)
        deliveries = 1
        conflict = False
        for candidate in candidates:
            deliveries += 1
            conflict |= candidate[0] != first[0]
            if candidate[2] < first[2]:
                first = candidate
        if conflict:
            # A receipt carries no fingerprint to resolve competing payloads.
            for count in _rejection("conflicts", "EVENT_ID_CONFLICT", deliveries):
                yield beam.pvalue.TaggedOutput("counts", count)
            yield beam.pvalue.TaggedOutput("status_history", (identity[:3], (first[2], "conflict", None, None)))
            return

        yield first[1], True
        yield beam.pvalue.TaggedOutput("counts", (identity[0], 1))
        yield beam.pvalue.TaggedOutput("counts", ("duplicates", deliveries - 1))
        yield beam.pvalue.TaggedOutput("status_history", (identity[:3], (first[2], "health", first[3], first[4])))


def _count_confirmation(group):
    identity, deliveries = group
    receipt_count = len(deliveries["receipts"])
    if receipt_count:
        yield "receipt_unique", 1
        yield "receipt_duplicates", receipt_count - 1
        if deliveries["health"]:
            yield f"confirmed:{identity[0]}", 1


class ProjectStatus(beam.DoFn):
    """Replay status and fault history within one authorized session scope."""

    def process(self, group):
        scope, history = group
        episodes = EpisodeHistory(scope)
        observation = None
        projection = None
        watermark = 0
        applied = None
        revisions = {}
        ids = set()
        for _, boundary, event, evidence in sorted(history, key=lambda item: item[0]):
            if boundary == "conflict":
                episodes.mark_uncertain()
                continue
            if boundary == "health":
                if observation is not None and (
                    event["sequence"] <= observation["sequence"]
                    or event["frame"] <= observation["frame"]
                    or timestamp_key(event["sourceTimestamp"]) <= timestamp_key(observation["sourceTimestamp"])
                ):
                    continue
                episodes.observe(event, evidence)
                observation = event
                projection = dict(event, observationRef={key: event[key] for key in OBSERVATION_REFERENCE})
                applied = None
                continue

            canonical = evidence
            revision = event["statusRevision"]
            status_id = event["statusEventId"]
            if revisions.get(revision) == (status_id, canonical):
                yield beam.pvalue.TaggedOutput("counts", ("status_duplicates", 1))
                continue
            if revision in revisions or status_id in ids:
                for count in _rejection("conflicts", "EVENT_ID_CONFLICT"):
                    yield beam.pvalue.TaggedOutput("counts", count)
                continue
            if revision <= watermark or projection is None:
                reason = "OUT_OF_ORDER" if revision <= watermark else "REFERENCE_MISMATCH"
                for count in _rejection("validation", reason):
                    yield beam.pvalue.TaggedOutput("counts", count)
                continue
            try:
                validate_status_reference(event, projection, source_silent=projection["sourceSilent"])
            except EventError as error:
                for count in _rejection("validation", error.code):
                    yield beam.pvalue.TaggedOutput("counts", count)
                continue

            revisions[revision] = (status_id, canonical)
            ids.add(status_id)
            watermark = revision
            before = {key: projection[key] for key in RECOVERY_FIELDS}
            projection.update({key: event[key] for key in RECOVERY_FIELDS})
            episodes.interrupt_recovery()
            applied = {"statusEventId": status_id, "statusRevision": revision, "before": before}
            yield beam.pvalue.TaggedOutput("counts", ("status_unique", 1))

        episodes.finish()
        for episode in episodes.episodes:
            yield beam.pvalue.TaggedOutput("episodes", episode)
        for recovery in episodes.recovery_windows:
            yield beam.pvalue.TaggedOutput("recovery_windows", recovery)

        if applied is not None:
            yield {
                **dict(zip(SESSION_IDENTITY, scope, strict=True)),
                **applied,
                "statusWatermark": watermark,
                "observationRef": projection["observationRef"],
                "health": projection["health"],
                "faults": projection["faults"],
                **{key: projection[key] for key in RECOVERY_FIELDS},
            }


def _ordered_projections(projections):
    return sorted(projections, key=lambda projection: tuple(projection[key] for key in SESSION_IDENTITY))


def _summary(counts, manifest, duration, episodes):
    observed = {vehicle: counts.get(vehicle, 0)
                for vehicle in sorted(manifest["authorizedSessions"])}
    unique = sum(observed.values())
    limitations = [
        "SYNTHETIC_ONLY", "HEALTH_PERSISTENCE_UNAVAILABLE",
        "STATUS_UNAVAILABLE", "INGRESS_DISPOSITIONS_UNAVAILABLE",
    ]
    confirmed = dict.fromkeys(observed)
    confirmed_total = confirmed_coverage = confirmed_rate = None
    if manifest["evidence"]["healthReceipts"] == "CAPTURED":
        confirmed = {vehicle: counts.get(f"confirmed:{vehicle}", 0) for vehicle in observed}
        confirmed_total = sum(confirmed.values())
        confirmed_coverage = {"seen": sum(bool(count) for count in confirmed.values()),
                              "expected": len(confirmed)}
        confirmed_rate = float(confirmed_total / duration)
        limitations.remove("HEALTH_PERSISTENCE_UNAVAILABLE")

    status_captured = manifest["evidence"]["status"] == "CAPTURED"
    if status_captured:
        limitations.remove("STATUS_UNAVAILABLE")
        limitations.append("STATUS_PERSISTENCE_UNAVAILABLE")

    if not episodes and (counts.get("conflicts") or not unique):
        episodes = None
        limitations.append("FAULT_EPISODES_UNAVAILABLE")

    return {
        **{key: value for key, value in manifest.items() if key != "authorizedSessions"},
        "captureDurationSeconds": float(duration),
        "observedHealthByVehicle": observed,
        "confirmedHealthByVehicle": confirmed,
        "observedVehicleCoverage": {"seen": sum(bool(count) for count in observed.values()),
                                    "expected": len(observed)},
        "confirmedVehicleCoverage": confirmed_coverage,
        "observedUniqueHealth": unique,
        "confirmedUniqueHealth": confirmed_total,
        "observedUniqueHealthPerSecond": float(unique / duration),
        "acceptedUniqueHealthPerSecond": confirmed_rate,
        "observedUniqueStatus": counts.get("status_unique", 0) if status_captured else None,
        "duplicateHealthDeliveries": counts.get("duplicates", 0),
        "duplicateStatusDeliveries": counts.get("status_duplicates", 0) if status_captured else None,
        "conflictingDeliveries": counts.get("conflicts", 0),
        "analyticsParserRejectedLines": counts.get("parser", 0),
        "analyticsValidationRejectedLines": counts.get("validation", 0) + counts.get("conflicts", 0),
        "ingressRejectedDeliveries": None,
        "episodes": episodes,
        "limitations": limitations,
    }


def _analytics_revision():
    source_hashes = {source.name: _sha256(source) for source in SOURCE_FILES}
    return "sha256:" + hashlib.sha256(json.dumps(source_hashes, sort_keys=True).encode("utf-8")).hexdigest()


def _companion(counts, summary, revision):
    eligible = {
        "health": summary["observedUniqueHealth"],
        "status": counts.get("status_unique", 0),
        "healthReceipt": counts.get("receipt_unique", 0),
    }
    duplicates = {
        "health": counts.get("duplicates", 0),
        "status": counts.get("status_duplicates", 0),
        "healthReceipt": counts.get("receipt_duplicates", 0),
    }
    rejected = {
        "parserRejectedRows": counts.get("parser", 0),
        "semanticRejectedRows": counts.get("validation", 0),
        "conflictingRows": counts.get("conflicts", 0),
    }
    reasons = {key.removeprefix("reason:"): value for key, value in counts.items() if key.startswith("reason:")}
    captured = counts.get("captured", 0)
    if captured != sum(eligible.values()) + sum(duplicates.values()) + sum(rejected.values()):
        raise RuntimeError("Companion row outcomes do not partition the capture")
    if sum(reasons.values()) != sum(rejected.values()):
        raise RuntimeError("Companion rejection reasons do not account for all rejected rows")

    episodes = summary["episodes"]
    onsets = 0
    samples = []
    exclusions = Counter()
    for episode in episodes or ():
        onsets += episode["onsetSourceTimestamp"] is not None
        state = episode["state"]
        duration = episode["observedDurationSeconds"]
        if (state == "COMPLETED" and duration is not None
                and episode["onsetSourceTimestamp"] is not None
                and episode["completedSourceTimestamp"] is not None):
            samples.append(Decimal(str(duration)) * 1000)
        else:
            exclusions["DURATION_UNAVAILABLE" if state == "COMPLETED" else state] += 1
    total = sum(samples)
    return {
        **{key: summary[key] for key in ("runId", "scope", "implementationSha", "captureSha256")},
        "schemaVersion": "1.0.0",
        "analyticsPipelineRevision": revision,
        "inputAccounting": {
            "capturedRows": captured,
            "eligibleByBoundary": eligible,
            "exactDuplicatesByBoundary": duplicates,
            **rejected,
            "rejectionReasons": reasons,
            "ingressRejectedDeliveries": summary["ingressRejectedDeliveries"],
        },
        "fleetRecovery": {
            "knownObservedOnsets": onsets if episodes is not None else None,
            "eligibleCompletedSamples": len(samples),
            "observedDurationSumMs": float(total),
            "observedDurationMeanMs": float(total / len(samples)) if samples else None,
            "excludedIntervals": sum(exclusions.values()) if episodes is not None else None,
            "exclusionsByReason": dict(exclusions),
        },
    }


def run_capture(*, manifest_path, capture_path, status_projection_path=None,
                recovery_projection_path=None, details_path=None):
    """Return the summary and optionally export observed test projections."""
    manifest = _parse_json(Path(manifest_path).read_bytes())
    _validator("capture-manifest").validate(manifest)
    receipts_captured = manifest["evidence"]["healthReceipts"] == "CAPTURED"
    status_captured = manifest["evidence"]["status"] == "CAPTURED"
    if manifest["scope"] == "RECORDED_MQTT" and manifest["implementationSha"] is None:
        raise ValueError("Recorded MQTT captures require an implementation SHA.")
    if any(
        state != ("CAPTURED" if channel == "health" else "NOT_CAPTURED")
        for channel, state in manifest["evidence"].items() if channel not in {"healthReceipts", "status"}
    ):
        raise ValueError("This slice supports health, receipt and status captures.")
    sessions = {}
    for vehicle, authorized in manifest["authorizedSessions"].items():
        identifiers = {item["sessionId"] for item in authorized}
        generations = {item["sessionGeneration"] for item in authorized}
        if (len(identifiers) != len(authorized) or len(generations) != len(authorized)
                or any(type(generation) is not int for generation in generations)):
            raise ValueError(f"Ambiguous session authorization for {vehicle}")
        sessions[vehicle] = {(item["sessionId"], item["sessionGeneration"]) for item in authorized}
    start = utc_instant(manifest["windowStart"])
    end = utc_instant(manifest["windowEnd"])
    duration = utc_delta(end, start)
    if duration <= 0:
        raise ValueError("Capture window must have positive duration.")

    with TemporaryDirectory(prefix="sdv-beam-") as directory:
        source = Path(directory) / "capture.jsonl"
        result = Path(directory) / "summary.json"
        copyfile(capture_path, source)
        if _sha256(source) != manifest["captureSha256"]:
            raise ValueError("Capture SHA-256 does not match the manifest.")

        pipeline = beam.Pipeline(runner=BundleBasedDirectRunner())
        rows = pipeline | beam.Create([str(source)]) | beam.FlatMap(_capture_lines)
        parsed = (rows | beam.ParDo(ParseCapture(sessions, start, end, duration, receipts_captured, status_captured))
                  .with_outputs("rejects", "receipts", "status_history", main="health"))
        health = (parsed.health | "Group health identities" >> beam.GroupByKey()
                  | beam.ParDo(DeduplicateHealth()).with_outputs("counts", "status_history", main="eligible"))
        confirmed = (
            {"health": health.eligible, "receipts": parsed.receipts}
            | "Join exact C5 references" >> beam.CoGroupByKey()
            | beam.FlatMap(_count_confirmation)
        )
        history = (
            (health.status_history, parsed.status_history)
            | "Merge observation and status history" >> beam.Flatten()
            | "Group authorized histories" >> beam.GroupByKey()
            | beam.ParDo(ProjectStatus()).with_outputs(
                "counts", "episodes", "recovery_windows", main="projections")
        )
        episode_records = (
            history.episodes | "Collect episodes" >> beam.combiners.ToList()
            | "Order episodes" >> beam.Map(ordered_episodes)
        )
        diagnostics = []
        if status_projection_path is not None:
            diagnostics.append(("status", history.projections, _ordered_projections, status_projection_path))
        if recovery_projection_path is not None:
            diagnostics.append(("recovery", history.recovery_windows, ordered_episodes, recovery_projection_path))
        for name, records, order, _ in diagnostics:
            (
                records | f"Collect {name} diagnostics" >> beam.combiners.ToList()
                | f"Order {name} diagnostics" >> beam.Map(order)
                | f"Encode {name} diagnostics" >> beam.Map(json.dumps, sort_keys=True, allow_nan=False)
                | f"Write {name} diagnostics" >> beam.io.WriteToText(
                    str(Path(directory) / f"{name}-projection.json"), shard_name_template="")
            )
        captured = rows | "Count physical lines" >> beam.Map(lambda _: ("captured", 1))
        counts = (
            (health.counts, parsed.rejects, confirmed, history.counts, captured)
            | beam.Flatten()
            | beam.CombinePerKey(sum)
            | beam.combiners.ToDict()
        )
        summaries = counts | beam.Map(_summary, manifest, duration, beam.pvalue.AsSingleton(episode_records))
        (
            summaries | beam.Map(json.dumps, sort_keys=True, allow_nan=False)
            | beam.io.WriteToText(str(result), shard_name_template="")
        )
        if details_path is not None:
            details_result = Path(directory) / "analytics-details.json"
            (
                counts | "Build companion report" >> beam.Map(
                    _companion, beam.pvalue.AsSingleton(summaries), _analytics_revision())
                | "Encode companion report" >> beam.Map(json.dumps, indent=2, sort_keys=True, allow_nan=False)
                | "Write companion report" >> beam.io.WriteToText(str(details_result), shard_name_template="")
            )
        state = pipeline.run().wait_until_finish()
        if state != PipelineState.DONE:
            raise RuntimeError(f"Beam pipeline finished in state {state}")
        summary = json.loads(result.read_bytes())
        _validator("summary").validate(summary)
        if details_path is not None:
            _validator("analytics-details").validate(json.loads(details_result.read_bytes()))
            copyfile(details_result, details_path)
        for name, _, _, destination in diagnostics:
            copyfile(Path(directory) / f"{name}-projection.json", destination)
    return summary


def _csv_fields(value, prefix=""):
    if isinstance(value, dict):
        for key, child in sorted(value.items()):
            yield from _csv_fields(child, f"{prefix}.{key}" if prefix else key)
    else:
        yield prefix, json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _output_paths(output_dir):
    return {name: Path(output_dir) / name for name in OUTPUT_NAMES}


def _preflight_output_paths(output_dir, protected_inputs):
    # Preserve case distinctions in path strings. For existing files, defer
    # case aliases and hard links to the filesystem's own identity check.
    outputs = tuple(_output_paths(output_dir).values())
    pairs = [(output, Path(source)) for output in outputs for source in protected_inputs]
    pairs.extend(combinations(outputs, 2))
    resolved = {str(path): str(path.resolve()) for pair in pairs for path in pair}
    for output, other in pairs:
        aliases = resolved[str(output)] == resolved[str(other)]
        if not aliases:
            try:
                aliases = output.samefile(other)
            except FileNotFoundError:
                continue
        if aliases:
            raise ValueError(f"Output path collision: '{output}' aliases '{other}'. Choose a separate output directory.")


def write_outputs(summary, output_dir, *, sidecars=(), details_path=None):
    """Export version 1.0.0 and a separate run metadata record."""
    references = {}
    for name, path, expected in sidecars:
        if name in references or _sha256(path) != expected:
            raise ValueError(f"Duplicate sidecar or SHA-256 mismatch: {name}")
        references[name] = {"path": str(path), "sha256": expected}

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    outputs = _output_paths(output_dir)
    metadata = {
        "runId": summary["runId"],
        "captureSha256": summary["captureSha256"],
        "analyticsPipelineRevision": _analytics_revision(),
        "sidecars": references,
    }
    for name, value in (("summary.json", summary), ("run-metadata.json", metadata)):
        outputs[name].write_text(
            json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n",
            encoding="utf-8", newline="\n",
        )
    with outputs["summary.csv"].open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("field", "value"))
        writer.writerows(_csv_fields(summary))
    if details_path is not None:
        copyfile(details_path, outputs["analytics-details.json"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--capture", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--sidecar", nargs=3, action="append", default=[],
                        metavar=("NAME", "PATH", "SHA256"))
    args = parser.parse_args()
    protected_inputs = (
        args.manifest, args.capture,
        *(path for _, path, _ in args.sidecar),
        *SOURCE_FILES,
        *(CONTRACTS / f"{name}.schema.json" for name in ("capture-manifest", "capture-row", "summary", "analytics-details")),
    )
    try:
        _preflight_output_paths(args.output_dir, protected_inputs)
    except (OSError, RuntimeError, ValueError) as error:
        parser.error(str(error))
    with TemporaryDirectory(prefix="sdv-beam-cli-") as directory:
        details_path = Path(directory) / "analytics-details.json"
        summary = run_capture(manifest_path=args.manifest, capture_path=args.capture, details_path=details_path)
        write_outputs(summary, args.output_dir, sidecars=args.sidecar, details_path=details_path)


if __name__ == "__main__":
    main()
