"""Offline-capable C5 producer outbox. The caller supplies transport and authorization."""

import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime
from decimal import Decimal
from math import isfinite
from pathlib import Path
from uuid import uuid4

from v2_receipt_gate import HealthReceiptGate


_REFERENCE = ("eventId", "sequence", "frame", "sourceTimestamp")
_MAX_REVISION = 2**53 - 1
_MAX_WIRE_BYTES = 65_536
_SCHEMA = """CREATE TABLE producer (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    vehicle TEXT NOT NULL, session TEXT NOT NULL, generation INTEGER NOT NULL,
    health BLOB, evaluation BLOB, receipt_matched INTEGER NOT NULL DEFAULT 0,
    revision INTEGER NOT NULL DEFAULT 0, issued BLOB,
    status_silent INTEGER NOT NULL DEFAULT 0,
    recovery_reset INTEGER NOT NULL DEFAULT 0
)"""
_EVENT_IDS_SCHEMA = "CREATE TABLE observation_ids (event_id TEXT NOT NULL PRIMARY KEY)"


def _source_order(reference):
    return _utc_order(reference["sourceTimestamp"])


def _utc_order(timestamp):
    fraction = timestamp[19:].removesuffix("Z").removesuffix("+00:00")
    return datetime.fromisoformat(timestamp).replace(microsecond=0), fraction.removeprefix(".").rstrip("0")


def _source_elapsed(later, earlier):
    end, end_fraction = _utc_order(later)
    start, start_fraction = _utc_order(earlier)
    delta = end - start
    scale = max(len(end_fraction), len(start_fraction))
    difference = int(end_fraction.ljust(scale, "0") or "0") - int(start_fraction.ljust(scale, "0") or "0")
    return Decimal(delta.days * 86_400 + delta.seconds) + Decimal(difference).scaleb(-scale)


class V2Producer:
    """One authorized session and one ordered caller per vehicle.

    Use a provisioned, durable location. Neither opening an outbox nor
    publishing a message grants authority to use a session.
    """

    @classmethod
    def provision(cls, path, *, vehicle_id, session_id, session_generation):
        """Initialize a new outbox for a verified fresh session; refuse overwrite."""
        return cls(path, vehicle_id=vehicle_id, session_id=session_id,
                   session_generation=session_generation, _provision=True)

    def __init__(self, path, *, vehicle_id, session_id, session_generation, _provision=False):
        self._gate_args = dict(vehicle_id=vehicle_id, session_id=session_id,
                               session_generation=session_generation)
        self._identity = (vehicle_id, session_id, session_generation)
        self._topic = f"sdv/{vehicle_id}/v2"
        self._last_receipt = None
        file = Path(path).resolve()
        HealthReceiptGate(**self._gate_args)
        if _provision:
            # Provisioning must never reset an existing session counter.
            with file.open("xb"):
                pass
        self._db_uri = file.as_uri() + "?mode=rw"
        with closing(sqlite3.connect(self._db_uri, uri=True)) as db, db:
            if _provision:
                db.execute("BEGIN IMMEDIATE")
                db.execute(_SCHEMA)
                db.execute(_EVENT_IDS_SCHEMA)
                db.execute(
                    "INSERT INTO producer (singleton, vehicle, session, generation) VALUES (1, ?, ?, ?)",
                    self._identity,
                )
            db.row_factory = sqlite3.Row
            state = self._state(db)
            if db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='observation_ids'",
            ).fetchone() is None:
                raise ValueError("outbox lacks durable event ID membership; reconcile the session")
            if state["health"] is not None:
                _, reference = self._health(state["health"])
                if not self._has_observation_id(db, reference["eventId"]):
                    raise ValueError("outbox lacks current event ID membership; reconcile the session")

    @staticmethod
    def _has_observation_id(db, event_id):
        return db.execute(
            "SELECT 1 FROM observation_ids WHERE event_id=?", (event_id,),
        ).fetchone() is not None

    def _state(self, db):
        state = db.execute("SELECT * FROM producer WHERE singleton = 1").fetchone()
        if state is None or (state["vehicle"], state["session"], state["generation"]) != self._identity:
            raise ValueError("outbox session does not match provisioned identity")
        if (type(state["revision"]) is not int or not 0 <= state["revision"] <= _MAX_REVISION
                or state["receipt_matched"] not in (0, 1)
                or state["status_silent"] not in (0, 1)
                or state["recovery_reset"] not in (0, 1)
                or (state["health"] is None and (state["evaluation"] or state["receipt_matched"]))
                or (state["issued"] is not None and state["revision"] == 0)):
            raise ValueError("invalid persisted producer state")
        if state["issued"] is not None:
            wire = state["issued"]
            if type(wire) is not bytes or len(wire) > _MAX_WIRE_BYTES:
                raise ValueError("invalid issued status bytes")
            issued = json.loads(wire.decode("utf-8"))
            if (type(issued) is not dict or issued.get("schemaVersion") != "2.0.0"
                    or type(issued.get("sessionGeneration")) is not int
                    or type(issued.get("statusRevision")) is not int
                    or issued["statusRevision"] != state["revision"]
                    or tuple(issued.get(key) for key in ("vehicleId", "sessionId", "sessionGeneration"))
                    != self._identity):
                raise ValueError("issued status does not match persisted identity or revision")
        return state

    @contextmanager
    def _transaction(self):
        with closing(sqlite3.connect(self._db_uri, uri=True)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            yield db, self._state(db)

    def _health(self, wire):
        if type(wire) is not bytes or len(wire) > _MAX_WIRE_BYTES:
            raise ValueError("expected bounded health payload bytes")
        event = json.loads(wire.decode("utf-8"))
        if (type(event) is not dict or event.get("schemaVersion") != "2.0.0"
                or type(event.get("sessionGeneration")) is not int
                or tuple(event.get(key) for key in ("vehicleId", "sessionId", "sessionGeneration"))
                != self._identity):
            raise ValueError("health does not match provisioned identity")
        if type(event.get("sourceSilent")) is not bool or type(event.get("faults")) is not list:
            raise ValueError("invalid health projection")
        reference = {key: event.get(key) for key in _REFERENCE}
        HealthReceiptGate(**self._gate_args).set_pending_health(reference, True)
        return event, reference

    def queue_health(self, wire):
        """Persist the exact wire payload built and validated by the health producer."""
        _, reference = self._health(wire)
        with self._transaction() as (db, state):
            if wire == state["health"]:
                return
            if self._has_observation_id(db, reference["eventId"]):
                raise ValueError("health event ID is already recorded in this session")
            if state["health"] is not None:
                _, previous = self._health(state["health"])
                if (reference["sequence"] <= previous["sequence"]
                        or reference["frame"] <= previous["frame"]
                        or _source_order(reference) <= _source_order(previous)):
                    raise ValueError("health observation does not advance the producer")
            db.execute("INSERT INTO observation_ids (event_id) VALUES (?)", (reference["eventId"],))
            db.execute("UPDATE producer SET health=?, evaluation=NULL, receipt_matched=0, status_silent=0, recovery_reset=0", (wire,))

    def queue_observation(self, observation, *, evaluation_timestamp, received_at):
        """Build and persist health from a caller-validated V2 companion observation.

        The caller supplies the source envelope, current UTC and a monotonic
        receipt time. Only new accepted source observations advance recovery.
        """
        if not isfinite(received_at):
            raise ValueError("receipt time must be finite")
        reference = {key: observation[key] for key in _REFERENCE}
        validator = HealthReceiptGate(**self._gate_args)
        validator.set_pending_health(reference, True)
        validator.set_pending_health({**reference, "sourceTimestamp": evaluation_timestamp}, True)
        if (type(observation["sessionGeneration"]) is not int
                or tuple(observation[key] for key in ("vehicleId", "sessionId", "sessionGeneration"))
                != self._identity or observation["schemaVersion"] != "2.0.0"):
            raise ValueError("observation does not match provisioned identity")

        with self._transaction() as (db, state):
            if self._has_observation_id(db, reference["eventId"]):
                return False
            previous = self._health(state["health"])[0] if state["health"] is not None else None
            if previous is not None and (
                reference["sequence"] <= previous["sequence"]
                or reference["frame"] <= previous["frame"]
                or _source_order(reference) <= _source_order(previous)
            ):
                return False
            reset = state["recovery_reset"]

        age = _source_elapsed(evaluation_timestamp, reference["sourceTimestamp"])
        if age > 5 or age < -1:
            if previous is not None:
                self.queue_reset({key: previous[key] for key in _REFERENCE},
                                 evaluation_timestamp=evaluation_timestamp, source_silent=False)
            return False

        lidar = observation["lidar"]
        distance = lidar["distanceMeters"]
        recovery_start = None
        if not lidar["sensorAvailable"]:
            health, faults = "CRITICAL", ["LIDAR_SENSOR_FAILURE"]
        elif distance <= 10:
            health = "CRITICAL" if distance <= 5 else "WARNING"
            faults = ["LIDAR_OBSTRUCTION"]
        elif previous is not None and previous["health"] != "HEALTHY":
            health, faults = previous["health"], previous["faults"]
            recovery_start = reference["sourceTimestamp"]
            last = self._last_receipt
            if (not reset and last is not None and last[0] == previous["eventId"]
                    and 0 <= received_at - last[1] <= 0.5
                    and _source_elapsed(reference["sourceTimestamp"], previous["sourceTimestamp"]) <= Decimal("0.5")):
                recovery_start = previous["recoveryStartedAt"] or recovery_start
            if _source_elapsed(reference["sourceTimestamp"], recovery_start) >= 2:
                health, faults, recovery_start = "HEALTHY", [], None
        else:
            health, faults = "HEALTHY", []

        wire = json.dumps(dict(
            observation, health=health, faults=faults, sourceSilent=False,
            recoveryState="NONE" if recovery_start is None else "IN_PROGRESS",
            recoveryStartedAt=recovery_start,
        ), ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.queue_health(wire)
        self._last_receipt = (reference["eventId"], received_at)
        return True

    def evaluate_silence(self, *, evaluation_timestamp, now):
        """Queue a reset on a gap; the caller schedules the contract cadence."""
        if not isfinite(now):
            raise ValueError("monotonic time must be finite")
        with self._transaction() as (_, state):
            if state["health"] is None or state["status_silent"]:
                return False
            event, reference = self._health(state["health"])
            if event["sourceSilent"]:
                return False
            last = self._last_receipt
            # With no accepted receipt in this process the source is silent.
            # UTC source age is checked independently at observation acceptance.
            gap = last is None or last[0] != event["eventId"] or now - last[1] > 0.5
            pending_silence = state["evaluation"] and json.loads(state["evaluation"])["sourceSilent"]
            if pending_silence or not gap:
                return False
        self.queue_reset(reference, evaluation_timestamp=evaluation_timestamp, source_silent=True)
        return True

    def reject_observation(self, observation, *, evaluation_timestamp):
        """Reset active recovery for invalid input on the authorized source topic."""
        with self._transaction() as (db, state):
            if state["health"] is None or state["recovery_reset"]:
                return
            if isinstance(observation, dict):
                for key, expected in zip(("vehicleId", "sessionId", "sessionGeneration"), self._identity):
                    if key in observation:
                        value = observation[key]
                        if type(value) is not type(expected) or value != expected:
                            return
                event_id = observation.get("eventId")
                if type(event_id) is str and self._has_observation_id(db, event_id):
                    return
            event, reference = self._health(state["health"])
            if event["recoveryState"] != "IN_PROGRESS":
                return
        self.queue_reset(reference, evaluation_timestamp=evaluation_timestamp, source_silent=False)

    def queue_reset(self, observation_ref, *, evaluation_timestamp, source_silent):
        """Coalesce an unissued reset for the current reference."""
        if type(source_silent) is not bool:
            raise ValueError("source silence must be boolean")
        # The evaluation clock uses the same UTC timestamp format as source time.
        HealthReceiptGate(**self._gate_args).set_pending_health(
            {**observation_ref, "sourceTimestamp": evaluation_timestamp}, True,
        )
        with self._transaction() as (db, state):
            event, reference = self._health(state["health"])
            validator = HealthReceiptGate(**self._gate_args)
            validator.set_pending_health(observation_ref, True)
            if reference != observation_ref:
                raise ValueError("reset reference is no longer current")
            pending = state["evaluation"]
            pending_silence = pending is not None and json.loads(pending)["sourceSilent"]
            evaluation = json.dumps(dict(
                evaluationTimestamp=evaluation_timestamp,
                sourceSilent=(source_silent or pending_silence or event["sourceSilent"]
                              or bool(state["status_silent"])),
            ), allow_nan=False).encode("utf-8")
            db.execute("UPDATE producer SET evaluation=?, recovery_reset=1", (evaluation,))

    def receive_receipt(self, topic, payload, *, qos, retain):
        """Record an exact application receipt; transport PUBACK never calls this."""
        with self._transaction() as (db, state):
            if state["health"] is None or state["receipt_matched"]:
                return False
            _, reference = self._health(state["health"])
            gate = HealthReceiptGate(**self._gate_args)
            gate.set_pending_health(reference, True)
            gate.receive_receipt(topic, payload, qos=qos, retain=retain)
            if not gate.status_eligible():
                return False
            db.execute("UPDATE producer SET receipt_matched=1")
            return True

    def publish_pending_health(self, publish):
        """Attempt one unchanged QoS 1 send; caller controls reconnect and backoff."""
        with self._transaction() as (_, state):
            wire = None if state["receipt_matched"] else state["health"]
            if wire is None:
                return False
            self._health(wire)
        publish(f"{self._topic}/health", wire, qos=1, retain=False)
        return True

    def publish_pending_status(self, publish):
        """Commit a revision and exact envelope before handing it to transport."""
        with self._transaction() as (db, state):
            wire = state["issued"]
            if wire is None:
                if not state["receipt_matched"] or state["evaluation"] is None:
                    return None
                event, reference = self._health(state["health"])
                revision = state["revision"] + 1
                if revision > _MAX_REVISION:
                    raise ValueError("status revision exhausted")
                envelope = dict(
                    schemaVersion="2.0.0", vehicleId=event["vehicleId"],
                    sessionId=event["sessionId"], sessionGeneration=event["sessionGeneration"],
                    statusEventId=uuid4().hex, statusRevision=revision, observationRef=reference,
                    recoveryState="NONE", recoveryStartedAt=None,
                    health=event["health"], faults=event["faults"],
                    **json.loads(state["evaluation"]),
                )
                envelope["sourceSilent"] |= bool(state["status_silent"])
                wire = json.dumps(envelope, ensure_ascii=False, allow_nan=False).encode("utf-8")
                if len(wire) > _MAX_WIRE_BYTES:
                    raise ValueError("status payload exceeds the wire limit")
                db.execute(
                    "UPDATE producer SET issued=?, revision=?, evaluation=NULL, status_silent=?",
                    (wire, revision, envelope["sourceSilent"]),
                )
        publish(f"{self._topic}/status", wire, qos=1, retain=False)
        return wire

    def acknowledge_status_transport(self, wire):
        """Retire only the exact issued bytes after transport handling, not a Ditto receipt."""
        with self._transaction() as (db, state):
            if type(wire) is not bytes or state["issued"] != wire:
                return False
            db.execute("UPDATE producer SET issued=NULL")
            return True
