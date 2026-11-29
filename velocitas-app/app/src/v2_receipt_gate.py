"""Transport-independent gate for the proposed V2 health persistence receipt."""

import json
import re
from datetime import datetime


_MAX_PAYLOAD_BYTES = 65_536
_MAX_SAFE_INTEGER = 2**53 - 1
_VEHICLES = ("vehicle-001", "vehicle-002", "vehicle-003")
_RECEIPT_FIELDS = {"schemaVersion", "vehicleId", "sessionId", "sessionGeneration", "observationRef"}
_REFERENCE_FIELDS = {"eventId", "sequence", "frame", "sourceTimestamp"}
_UTC_TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?(?:Z|\+00:00)")


def _identifier(value):
    return (type(value) is str and bool(value) and value.strip() == value
            and not any(0xD800 <= ord(char) <= 0xDFFF for char in value))


def _safe_integer(value, minimum):
    return type(value) is int and minimum <= value <= _MAX_SAFE_INTEGER


def _valid_reference(value):
    if type(value) is not dict or value.keys() != _REFERENCE_FIELDS:
        return False
    timestamp = value["sourceTimestamp"]
    if not (_identifier(value["eventId"]) and _safe_integer(value["sequence"], 0)
            and _safe_integer(value["frame"], 0)
            and type(timestamp) is str and _UTC_TIMESTAMP.fullmatch(timestamp)):
        return False
    try:
        datetime.fromisoformat(timestamp)
    except ValueError:
        return False
    return True


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError("non-JSON numeric constant")


class HealthReceiptGate:
    """Make a pending evaluation eligible once for its exact persisted observation."""

    def __init__(self, *, vehicle_id, session_id, session_generation):
        if (vehicle_id not in _VEHICLES or not _identifier(session_id)
                or not _safe_integer(session_generation, 1)):
            raise ValueError("invalid authorized vehicle or session")
        self._vehicle_id = vehicle_id
        self._session_id = session_id
        self._session_generation = session_generation
        self._topic = f"sdv/{vehicle_id}/v2/health/receipt"
        self._reference = None
        self._evaluation = None
        self._eligible = False

    def set_pending_health(self, reference, evaluation):
        """Replace the pending observation or coalesce its unissued evaluation."""
        if not _valid_reference(reference) or evaluation is None:
            raise ValueError("invalid pending health reference or evaluation")
        if reference == self._reference:
            if self._evaluation is not None:
                self._evaluation = evaluation
            return
        self._reference = reference.copy()
        self._evaluation = evaluation
        self._eligible = False

    def record_transport_puback(self, event_id):
        """A transport acknowledgment does not affect status eligibility."""

    def receive_receipt(self, topic, payload, *, qos, retain):
        """Ignore invalid and unmatched receipts without changing pending state."""
        if (self._evaluation is None or topic != self._topic or type(qos) is not int
                or qos != 1 or retain is not False or type(payload) is not bytes
                or len(payload) > _MAX_PAYLOAD_BYTES):
            return
        try:
            receipt = json.loads(payload.decode("utf-8"), object_pairs_hook=_unique_object,
                                 parse_constant=_reject_constant)
        except (ValueError, RecursionError):
            return
        if type(receipt) is not dict or receipt.keys() != _RECEIPT_FIELDS:
            return
        reference = receipt["observationRef"]
        generation = receipt["sessionGeneration"]
        if (receipt["schemaVersion"] == "2.0.0" and receipt["vehicleId"] == self._vehicle_id
                and receipt["sessionId"] == self._session_id and _safe_integer(generation, 1)
                and generation == self._session_generation and _valid_reference(reference)
                and reference == self._reference):
            self._eligible = True

    def status_eligible(self):
        return self._eligible

    def take_eligible_status(self):
        if not self._eligible:
            return None
        evaluation = self._evaluation
        self._evaluation = None
        self._eligible = False
        return evaluation
