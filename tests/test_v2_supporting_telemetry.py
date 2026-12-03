"""Focused synthetic producer, strict wire, Ditto and Beam regressions."""

from copy import deepcopy
from pathlib import Path
import json
import sqlite3
from unittest.mock import Mock

import pytest

from ditto.c5_fingerprint import fingerprint_envelope
from ditto.mqtt_ingress import EventError
from ditto.v2_supporting_telemetry import FIELD, SIGNALS
from scripts.v1_dev.contract import parse_timestamp
from scripts.v2_dev.observation_publisher import Publisher, synthetic_supporting_telemetry
from test_c5_ditto_store import rollover_backend, saved, store  # noqa: F401
from test_v2_ditto_writer import DittoHTTP, event_at

FIXTURES = Path(__file__).parent / "fixtures/v2"
SAMPLES = json.loads((FIXTURES / "telemetry/supporting-telemetry.json").read_bytes())["samples"]


@pytest.mark.parametrize("vehicle", list(SAMPLES))
def test_supporting_signals_follow_the_observation_through_producer_and_store(tmp_path, monkeypatch, vehicle):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "velocitas-app/app/src"))
    from scripts.v2_dev.c5_acceptance import _companion
    from v2_producer import V2Producer

    observation = json.loads((FIXTURES / f"observations/{vehicle}.json").read_bytes())
    observation.pop("fixtureLabel")
    manifest = json.loads((FIXTURES / "observations/session-manifest.json").read_bytes())
    kuksa, mqtt = Mock(), Mock()
    database = sqlite3.connect(":memory:")
    try:
        publisher = Publisher(database, vehicle, manifest, kuksa, mqtt,
                              clock=lambda: parse_timestamp(observation["sourceTimestamp"]))
        publisher.accept(json.dumps(observation))
    finally:
        database.close()
    topic, raw = mqtt.publish.call_args.args
    envelope = _companion(topic, json.loads(raw))
    expected = synthetic_supporting_telemetry(vehicle, observation["frame"])
    assert synthetic_supporting_telemetry(vehicle, 0) == SAMPLES[vehicle]
    assert envelope[FIELD] == expected
    assert envelope["sourceTimestamp"] == observation["sourceTimestamp"]
    writes, written_at = kuksa.write.call_args.args
    assert written_at == parse_timestamp(observation["sourceTimestamp"])
    for key, (path, *_) in SIGNALS.items():
        assert writes[path] == expected[key]["value"]

    session = observation["sessionId"]
    producer = V2Producer.provision(tmp_path / "outbox.sqlite3", vehicle_id=vehicle,
                                    session_id=session, session_generation=observation["sessionGeneration"])
    assert producer.queue_observation(envelope, evaluation_timestamp=envelope["sourceTimestamp"], received_at=1)
    http = DittoHTTP()
    http.twins[vehicle]["features"].pop("v2", None)
    peers = {id: deepcopy(thing) for id, thing in http.twins.items() if id != vehicle}
    writer = store(http, initial_sessions={vehicle: session})
    transport = Mock()
    assert producer.publish_pending_health(transport)
    health_topic, health_wire = transport.call_args.args
    accepted = writer.persist_health(health_topic, health_wire)
    assert accepted.envelope[FIELD] == saved(http, vehicle)[FIELD] == expected
    assert saved(http, vehicle)["sourceTimestamp"] == observation["sourceTimestamp"]
    assert writer.persist_health(health_topic, health_wire).sha256 == accepted.sha256
    assert sum(method == "PUT" for method, _, _ in http.calls) == 1
    assert all(http.twins[id] == thing for id, thing in peers.items())
    receipt = {key: accepted.envelope[key] for key in (
        "schemaVersion", "vehicleId", "sessionId", "sessionGeneration",
    )}
    receipt["observationRef"] = {key: accepted.envelope[key] for key in (
        "eventId", "sequence", "frame", "sourceTimestamp",
    )}
    assert producer.receive_receipt(health_topic + "/receipt", json.dumps(receipt).encode(), qos=1, retain=False)
    assert not producer.publish_pending_health(transport)
    changed = deepcopy(accepted.envelope)
    changed[FIELD]["batteryPercent"]["value"] = 1
    with pytest.raises(EventError, match="EVENT_ID_CONFLICT"):
        writer.persist_health(health_topic, json.dumps(changed).encode())


def test_restart_resumes_pre_extension_pending_bytes_without_enrichment():
    vehicle = "vehicle-001"
    observation = json.loads((FIXTURES / f"observations/{vehicle}.json").read_bytes())
    observation.pop("fixtureLabel")
    wire = json.dumps(observation, indent=2)
    manifest = json.loads((FIXTURES / "observations/session-manifest.json").read_bytes())
    kuksa, mqtt = Mock(), Mock()
    database = sqlite3.connect(":memory:")
    try:
        database.execute("""CREATE TABLE publication (
            vehicle TEXT PRIMARY KEY, completed TEXT, pending TEXT, kuksa_confirmed INTEGER NOT NULL
        )""")
        database.execute("INSERT INTO publication VALUES (?, NULL, ?, 1)", (vehicle, wire))
        with database:
            database.execute("CREATE TABLE event_ids (event_id TEXT PRIMARY KEY)")
            database.execute("INSERT INTO event_ids VALUES (?)", (observation["eventId"],))
        publisher = Publisher(database, vehicle, manifest, kuksa, mqtt,
                              clock=lambda: parse_timestamp(observation["sourceTimestamp"]))
        publisher.resume()
        assert publisher.accept(wire) == "duplicate"
    finally:
        database.close()
    kuksa.write.assert_not_called()
    mqtt.publish.assert_called_once_with(f"sdv/{vehicle}/v2/observations", wire)


@pytest.mark.parametrize("bad", [False, -1, 101, "80", None])
def test_noncanonical_validity_and_value_pairs_are_rejected(bad):
    event = event_at(0)
    event[FIELD] = deepcopy(SAMPLES[event["vehicleId"]])
    event[FIELD]["batteryPercent"]["value"] = bad
    topic = f'sdv/{event["vehicleId"]}/v2/health'
    with pytest.raises(EventError, match="INVALID_TYPE"):
        fingerprint_envelope(topic, json.dumps(event).encode())
    event[FIELD]["batteryPercent"] = {"value": None, "provenance": "UNKNOWN"}
    assert fingerprint_envelope(topic, json.dumps(event).encode()).envelope == event


def test_rollover_preserves_predecessor_telemetry_until_successor_commits(rollover_backend):
    decision, backend = rollover_backend
    vehicle = decision["vehicleId"]
    topic = f"sdv/{vehicle}/v2/health"
    http = DittoHTTP()
    writer = store(http)
    first = dict(event_at(0), supportingTelemetry=SAMPLES[vehicle])
    original = json.dumps(first).encode()
    writer.persist_health(topic, original)
    writer.apply_rollover(vehicle, decision["requestId"], authorization=backend)
    assert saved(http, vehicle)[FIELD] == SAMPLES[vehicle]
    with pytest.raises(EventError, match="OUT_OF_ORDER"):
        writer.persist_health(topic, original)

    next_values = synthetic_supporting_telemetry(vehicle, 20)
    successor = event_at(1, **decision["successor"], supportingTelemetry=next_values)
    writer.persist_health(topic, json.dumps(successor).encode())
    assert saved(http, vehicle)[FIELD] == next_values


def test_beam_accepts_extended_health_rows_without_changing_accounting(tmp_path):
    import hashlib

    from analytics.beam.pipeline import run_capture

    source = FIXTURES / "beam/three-vehicle-baseline"
    manifest = json.loads((source / "manifest.json").read_bytes())
    lines = []
    for line in (source / "capture.jsonl").read_bytes().splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            lines.append(line)
            continue
        row["payload"][FIELD] = SAMPLES[row["payload"]["vehicleId"]]
        lines.append(json.dumps(row).encode())
    raw = b"\n".join(lines) + b"\n"
    path = tmp_path / "capture.jsonl"
    path.write_bytes(raw)
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(dict(manifest, captureSha256=hashlib.sha256(raw).hexdigest())))
    result = run_capture(manifest_path=manifest_path, capture_path=path)
    expected = json.loads((source / "expected-summary.json").read_bytes())
    assert result == dict(expected, captureSha256=hashlib.sha256(raw).hexdigest())
