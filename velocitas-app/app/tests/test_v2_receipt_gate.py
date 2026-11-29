"""Offline producer gate for the proposed V2 health persistence receipt."""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


def test_transport_puback_does_not_release_status_until_matching_health_receipt():
    from v2_receipt_gate import HealthReceiptGate

    vehicle, session, generation = "vehicle-003", "session-1", 1
    reference = {
        "eventId": "vehicle-003-11",
        "sequence": 11,
        "frame": 111,
        "sourceTimestamp": "2026-01-01T00:00:01.100Z",
    }
    evaluation = object()
    gate = HealthReceiptGate(vehicle_id=vehicle, session_id=session, session_generation=generation)
    gate.set_pending_health(reference, evaluation)
    assert not gate.status_eligible()

    gate.record_transport_puback(reference["eventId"])
    assert not gate.status_eligible()
    assert gate.take_eligible_status() is None

    topic = f"sdv/{vehicle}/v2/health/receipt"
    receipt = {
        "schemaVersion": "2.0.0",
        "vehicleId": vehicle,
        "sessionId": session,
        "sessionGeneration": generation,
        "observationRef": dict(reference),
    }

    def wire(message):
        return json.dumps(message, allow_nan=False).encode("utf-8")

    wrong_reference = {**reference, "frame": reference["frame"] + 1}
    for invalid in (
        {**receipt, "observationRef": wrong_reference},
        {**receipt, "sessionGeneration": True},
    ):
        gate.receive_receipt(topic, wire(invalid), qos=1, retain=False)
        assert not gate.status_eligible()
        assert gate.take_eligible_status() is None

    matching = wire(receipt)
    gate.receive_receipt(topic, matching, qos=1, retain=False)
    assert gate.status_eligible()
    # The gate hands back an evaluation. This test has no MQTT publisher.
    assert gate.take_eligible_status() is evaluation
    assert not gate.status_eligible()
    assert gate.take_eligible_status() is None

    gate.receive_receipt(topic, matching, qos=1, retain=False)
    assert not gate.status_eligible()
    assert gate.take_eligible_status() is None


@pytest.mark.parametrize(("change", "topic_suffix", "qos", "retain"), [
    pytest.param(lambda body: {**body, "vehicleId": "vehicle-002"}, "receipt", 1, False, id="vehicle"),
    pytest.param(dict, "status", 1, False, id="topic"),
    pytest.param(lambda body: {**body, "sessionId": "other"}, "receipt", 1, False, id="session-id"),
    pytest.param(lambda body: {**body, "sessionGeneration": 2}, "receipt", 1, False, id="generation"),
    pytest.param(lambda body: {**body, "sessionGeneration": True}, "receipt", 1, False, id="boolean-generation"),
    pytest.param(lambda body: {**body, "schemaVersion": "1.0.0"}, "receipt", 1, False, id="schema-version"),
    pytest.param(lambda body: {**body, "extra": None}, "receipt", 1, False, id="extra-field"),
    pytest.param(lambda body: {k: v for k, v in body.items() if k != "sessionId"},
                 "receipt", 1, False, id="missing-field"),
    pytest.param(dict, "receipt", 1, True, id="retained"),
    pytest.param(dict, "receipt", 0, False, id="qos-zero"),
    pytest.param(dict, "receipt", 2, False, id="qos-two"),
    pytest.param(dict, "receipt", True, False, id="boolean-qos"),
])
def test_invalid_receipt_envelope_or_delivery_preserves_pending_status(change, topic_suffix, qos, retain):
    _assert_invalid_receipt_preserves_pending(
        lambda receipt: _encode_receipt(change(receipt)),
        topic=f"sdv/vehicle-003/v2/health/{topic_suffix}", qos=qos, retain=retain,
    )


@pytest.mark.parametrize("change", [
    pytest.param(lambda ref: {**ref, "eventId": "vehicle-003-other"}, id="event-id"),
    pytest.param(lambda ref: {**ref, "sequence": 2}, id="sequence"),
    pytest.param(lambda ref: {**ref, "frame": 2}, id="frame"),
    pytest.param(lambda ref: {**ref, "sourceTimestamp": "2026-01-01T00:00:01.100+00:00"},
                 id="different-wire-timestamp"),
    pytest.param(lambda ref: {**ref, "sequence": True}, id="boolean-sequence"),
    pytest.param(lambda ref: {**ref, "frame": True}, id="boolean-frame"),
    pytest.param(lambda ref: {**ref, "extra": None}, id="extra-nested-field"),
    pytest.param(lambda ref: {k: v for k, v in ref.items() if k != "frame"}, id="missing-nested-field"),
])
def test_invalid_receipt_reference_preserves_pending_status(change):
    _assert_invalid_receipt_preserves_pending(
        lambda receipt: _encode_receipt({**receipt, "observationRef": change(receipt["observationRef"])}),
    )


@pytest.mark.parametrize("change", [
    pytest.param(lambda wire: wire.replace(b'"schemaVersion": "2.0.0"',
                                           b'"schemaVersion": "2.0.0", "schemaVersion": "2.0.0"'),
                 id="duplicate-top-level-key"),
    pytest.param(lambda wire: wire.replace(b'"frame": 1', b'"frame": 1, "frame": 1'),
                 id="duplicate-nested-key"),
    pytest.param(lambda wire: wire[:-1], id="malformed-json"),
    pytest.param(lambda wire: wire + b"\xff", id="invalid-utf8"),
    pytest.param(lambda wire: wire.ljust(65_537), id="over-64-kib-valid-json"),
])
def test_invalid_receipt_wire_preserves_pending_status(change):
    _assert_invalid_receipt_preserves_pending(lambda receipt: change(_encode_receipt(receipt)))


def _encode_receipt(receipt):
    return json.dumps(receipt, allow_nan=False).encode("utf-8")


def _assert_invalid_receipt_preserves_pending(
    invalid_payload, *, topic="sdv/vehicle-003/v2/health/receipt", qos=1, retain=False,
):
    from v2_receipt_gate import HealthReceiptGate

    reference = {
        "eventId": "vehicle-003-1",
        "sequence": 1,
        "frame": 1,
        "sourceTimestamp": "2026-01-01T00:00:01.100Z",
    }
    receipt = {
        "schemaVersion": "2.0.0",
        "vehicleId": "vehicle-003",
        "sessionId": "session-1",
        "sessionGeneration": 1,
        "observationRef": dict(reference),
    }
    valid_wire = _encode_receipt(receipt)
    gate = HealthReceiptGate(vehicle_id="vehicle-003", session_id="session-1", session_generation=1)
    evaluation = object()
    gate.set_pending_health(reference, evaluation)
    assert not gate.status_eligible()

    bad_wire = invalid_payload(receipt)
    valid_topic = "sdv/vehicle-003/v2/health/receipt"
    assert (topic, bad_wire, qos, type(qos), retain) != (valid_topic, valid_wire, 1, int, False)
    gate.receive_receipt(topic, bad_wire, qos=qos, retain=retain)
    assert not gate.status_eligible()
    assert gate.take_eligible_status() is None
    assert reference == receipt["observationRef"]

    # Match against the original bytes without registering the observation again.
    gate.receive_receipt(valid_topic, valid_wire, qos=1, retain=False)
    assert gate.status_eligible()
    assert gate.take_eligible_status() is evaluation
    assert not gate.status_eligible()

    gate.receive_receipt(valid_topic, valid_wire, qos=1, retain=False)
    assert not gate.status_eligible()
    assert gate.take_eligible_status() is None


def test_delayed_receipt_for_superseded_health_cannot_release_status():
    from v2_receipt_gate import HealthReceiptGate

    session = {"vehicleId": "vehicle-003", "sessionId": "session-1", "sessionGeneration": 1}
    gate = HealthReceiptGate(vehicle_id="vehicle-003", session_id="session-1", session_generation=1)
    reference_a = {
        "eventId": "vehicle-003-11", "sequence": 11, "frame": 111,
        "sourceTimestamp": "2026-01-01T00:00:01.100Z",
    }
    reference_b = {
        "eventId": "vehicle-003-12", "sequence": 12, "frame": 112,
        "sourceTimestamp": "2026-01-01T00:00:01.200Z",
    }
    evaluation_a, evaluation_b = object(), object()
    receipt_a, receipt_b = (
        _encode_receipt({"schemaVersion": "2.0.0", **session, "observationRef": reference})
        for reference in (reference_a, reference_b)
    )
    topic = "sdv/vehicle-003/v2/health/receipt"

    gate.set_pending_health(reference_a, evaluation_a)
    assert not gate.status_eligible()
    assert gate.take_eligible_status() is None

    gate.set_pending_health(reference_b, evaluation_b)
    assert not gate.status_eligible()
    gate.receive_receipt(topic, receipt_a, qos=1, retain=False)
    assert not gate.status_eligible()
    assert gate.take_eligible_status() is None

    # Match B without registering it again to check that the delayed receipt left it pending.
    gate.receive_receipt(topic, receipt_b, qos=1, retain=False)
    assert gate.status_eligible()
    assert gate.take_eligible_status() is evaluation_b
    assert not gate.status_eligible()
    assert gate.take_eligible_status() is None

    for duplicate in (receipt_a, receipt_b):
        gate.receive_receipt(topic, duplicate, qos=1, retain=False)
        assert not gate.status_eligible()
        assert gate.take_eligible_status() is None


def test_same_observation_coalesces_latest_unissued_status_evaluation():
    from v2_receipt_gate import HealthReceiptGate

    vehicle, session, generation = "vehicle-003", "session-1", 1
    gate = HealthReceiptGate(vehicle_id=vehicle, session_id=session, session_generation=generation)
    reference = {
        "eventId": "vehicle-003-11",
        "sequence": 11,
        "frame": 111,
        "sourceTimestamp": "2026-01-01T00:00:01.100Z",
    }
    evaluation_a, evaluation_b = "initial evaluation A", "updated evaluation B"
    receipt = _encode_receipt({
        "schemaVersion": "2.0.0",
        "vehicleId": vehicle,
        "sessionId": session,
        "sessionGeneration": generation,
        "observationRef": dict(reference),
    })
    topic = f"sdv/{vehicle}/v2/health/receipt"

    gate.set_pending_health(reference, evaluation_a)
    assert not gate.status_eligible()
    assert gate.take_eligible_status() is None

    gate.set_pending_health(dict(reference), evaluation_b)
    assert not gate.status_eligible()
    assert gate.take_eligible_status() is None

    # The receipt uses the original reference and authorized session.
    gate.receive_receipt(topic, receipt, qos=1, retain=False)
    assert gate.status_eligible()
    assert gate.take_eligible_status() == evaluation_b
    assert not gate.status_eligible()
    assert gate.take_eligible_status() is None

    gate.receive_receipt(topic, receipt, qos=1, retain=False)
    assert not gate.status_eligible()
    assert gate.take_eligible_status() is None
