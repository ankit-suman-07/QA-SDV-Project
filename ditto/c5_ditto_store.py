"""Opt-in standalone C5 health persistence, verified with offline HTTP fakes.

Optional replay metadata budgets are caller-supplied and provisional.
Status writes check the prospective size in the observed readback format.
New status writes reject unrecognized response formats.
The properties ETag does not guard unrelated Thing fields.

Root PATCH with a Thing revision ETag is a future design candidate.
Required-null preservation, permissions and real Ditto behavior still need
validation. Deployment wiring for the injected rollover boundary remains pending.
Production throughput and 30-minute endurance remain unverified.
"""

from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
import re
from threading import Lock

from .c5_fingerprint import (
    fingerprint_decoded_envelope, fingerprint_envelope, validate_status_reference,
)
from .c5_replay_ledger import load_ledger, new_ledger, record_observation
from .mqtt_ingress import EventError, WatermarkError, decode_json, encode_json, timestamp_key
from .v1_writer import DittoError, DittoWriter

_UNCERTAIN = {"DITTO_TIMEOUT", "DITTO_UNAVAILABLE", "DITTO_REQUEST_FAILURE"}


_MAX_READ_BYTES = 1024 * 1024
_STATUS_FIELDS = {"statusHighWatermark", "statusRecords"}
_STATUS_OVERLAY = ("recoveryState", "recoveryStartedAt", "sourceSilent")
_SESSION_FIELDS = ("sessionId", "sessionGeneration")
_DECISION_FIELDS = {"vehicleId", "requestId", "authorizationId", "predecessor",
                    "successor", "issuedAt", "expiresAt", "state"}
_UUID = re.compile(r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}")


def _uuid(value):
    return type(value) is str and _UUID.fullmatch(value) is not None


def _session(value):
    return (type(value) is dict and value.keys() == set(_SESSION_FIELDS)
            and type(value["sessionId"]) is str and bool(value["sessionId"])
            and value["sessionId"].strip() == value["sessionId"]
            and type(value["sessionGeneration"]) is int
            and 1 <= value["sessionGeneration"] < 2**53)


def _successor_of(predecessor, successor):
    return (_session(predecessor) and _session(successor)
            and _uuid(successor["sessionId"])
            and predecessor["sessionId"] != successor["sessionId"]
            and successor["sessionGeneration"] == predecessor["sessionGeneration"] + 1)


def _session_of(value):
    return {key: value[key] for key in _SESSION_FIELDS}


def _verify_rollover_decision(value, vehicle, request_id):
    if (type(value) is not dict or value.keys() != _DECISION_FIELDS
            or value["vehicleId"] != vehicle or value["requestId"] != request_id
            or not _uuid(value["authorizationId"])
            or not _successor_of(value["predecessor"], value["successor"])
            or value["state"] not in ("AUTHORIZED", "CLAIMED", "ACTIVATED")):
        raise DittoError("C5_ROLLOVER_UNVERIFIED")
    try:
        if timestamp_key(value["issuedAt"]) < timestamp_key(value["expiresAt"]):
            return value
    except EventError as error:
        raise DittoError("C5_ROLLOVER_UNVERIFIED") from error
    raise DittoError("C5_ROLLOVER_UNVERIFIED")



def _load_status_history(values):
    """Validate the optional status extension to an existing observation ledger."""
    if not values:
        return {}
    if values.keys() != _STATUS_FIELDS:
        raise WatermarkError("INVALID_C5_REPLAY_STATE")
    high = values["statusHighWatermark"]
    records = values["statusRecords"]
    if type(high) is not int or not 1 <= high < 2**53 or type(records) is not dict:
        raise WatermarkError("INVALID_C5_REPLAY_STATE")

    revisions = []
    ids = set()
    for revision, record in records.items():
        if (re.fullmatch(r"[1-9][0-9]{0,15}", revision) is None
                or type(record) is not dict or record.keys() != {"idHash", "fingerprint"}
                or any(type(value) is not str or re.fullmatch(r"[0-9a-f]{64}", value) is None
                       for value in record.values())
                or record["idHash"] in ids):
            raise WatermarkError("INVALID_C5_REPLAY_STATE")
        revisions.append(int(revision))
        ids.add(record["idHash"])
    if max(revisions, default=0) != high:
        raise WatermarkError("INVALID_C5_REPLAY_STATE")
    return values


def _check_status_read_size(readback, updated):
    """Check new writes using the serialization observed on each read endpoint."""
    thing, thing_wire, current_properties, properties_wire = readback
    features = thing["features"]
    v2 = features["v2"]
    if not isinstance(v2, dict):
        raise DittoError("INVALID_PERSISTED_STATE")
    proposed = dict(thing, features=dict(features, v2=dict(v2, properties=updated)))
    _check_readback_format(thing, proposed, thing_wire)
    _check_readback_format(current_properties, updated, properties_wire)


def _check_readback_format(original, candidate, wire):
    # A byte-for-byte round trip identifies the supported format. Assume the
    # endpoint uses the same format on its next read. If several profiles
    # match, the candidate must fit under each of them.
    matched = False
    for options in ({"separators": (",", ":")}, {}, {"indent": 2}):
        for ensure_ascii in (False, True):
            if not ensure_ascii and "separators" in options:
                serialize = encode_json
            else:
                def serialize(value):
                    return json.dumps(value, ensure_ascii=ensure_ascii, allow_nan=False,
                                      **options).encode("utf-8")

            if serialize(original) == wire:
                matched = True
                if len(serialize(candidate)) > _MAX_READ_BYTES:
                    raise WatermarkError("C5_REPLAY_CAPACITY")
    if not matched:
        raise WatermarkError("C5_REPLAY_CAPACITY")


class C5HealthStore:
    """Conditionally commit one health projection and its replay state.

    Initial sessions come from trusted provisioning, independently of the
    message. Successors require a trusted injected authorization client.
    Legacy metadata migration is out of scope.
    The conditional write protects v2 properties, not the rest of the Thing.
    """

    def __init__(
        self, config, *, initial_sessions, max_observations,
        max_membership_bytes=None, max_metadata_bytes=None, attempts=2, request=None,
    ):
        if type(attempts) is not int or not 1 <= attempts <= 10:
            raise ValueError("C5 conditional attempts must be between 1 and 10")
        if max_metadata_bytes is not None and (
            type(max_metadata_bytes) is not int or max_metadata_bytes < 1
        ):
            raise ValueError("C5 metadata byte budget must be a positive integer")
        self._max_metadata_bytes = max_metadata_bytes
        self._activation_lock = Lock()
        # Each entry holds the highest published generation and its verified identity.
        # Retain the generation when invalidating so publication cannot move backward.
        self._activated = {}
        self._initial = {
            vehicle: new_ledger(vehicle, session, 1)
            for vehicle, session in initial_sessions.items()
        }
        self._limits = {
            "max_observations": max_observations,
            "max_membership_bytes": max_membership_bytes,
        }
        self._attempts = attempts
        # Never resend a PUT beneath the reconciliation loop.
        self._http = DittoWriter(replace(config, attempts=1), request=request)

    def _load(self, vehicle, feature_path):
        thing_response = self._http._http("GET", f"things/sdv:{vehicle}")
        try:
            thing = decode_json(thing_response.content, max_bytes=_MAX_READ_BYTES)
        except EventError as error:
            raise DittoError("INVALID_DITTO_JSON") from error
        if not isinstance(thing, dict):
            raise DittoError("INVALID_DITTO_JSON")
        attributes = thing.get("attributes")
        if (thing.get("thingId") != f"sdv:{vehicle}" or not isinstance(attributes, dict)
                or attributes.get("vehicleId") != vehicle):
            raise DittoError("TWIN_IDENTITY")
        features = thing.get("features", {})
        if not isinstance(features, dict):
            raise DittoError("INVALID_PERSISTED_STATE")
        if "v2" not in features:
            return self._initial[vehicle], None, None, {}, None

        result = self._http._http("GET", feature_path + "/properties")
        etag = result.headers.get("ETag")
        if not isinstance(etag, str) or not etag.strip():
            raise DittoError("DITTO_ETAG_MISSING")
        try:
            properties = decode_json(result.content, max_bytes=_MAX_READ_BYTES)
            if not isinstance(properties, dict):
                raise DittoError("INVALID_PERSISTED_STATE")
            if "_ingress" not in properties:
                raise DittoError("C5_LEGACY_STATE")
            current_properties = properties.copy()
            metadata = properties.pop("_ingress")
            history = {}
            if isinstance(metadata, dict):
                history = _load_status_history({key: metadata[key] for key in _STATUS_FIELDS
                                                if key in metadata})
                metadata = {key: value for key, value in metadata.items() if key not in history}
            binding = metadata.pop("rollover", None) if isinstance(metadata, dict) else None
            ledger = load_ledger(metadata)
            if ledger["vehicleId"] != vehicle:
                raise DittoError("TWIN_IDENTITY")
            self._verify_persisted_session(vehicle, ledger, binding, history)
            if "eventId" in properties or "lastEventId" not in properties:
                raise DittoError("INVALID_PERSISTED_STATE")
            properties["eventId"] = properties.pop("lastEventId")
            projection = fingerprint_decoded_envelope(f"sdv/{vehicle}/v2/health", properties).envelope
            latest = ledger["latest"]
            if latest is None or any(projection[key] != value for key, value in latest.items()
                                     if key != "fingerprint"):
                raise DittoError("INVALID_PERSISTED_STATE")
        except EventError as error:
            raise DittoError("INVALID_PERSISTED_STATE") from error
        readback = (thing, thing_response.content, current_properties, result.content)
        return ledger, etag, projection, history, readback

    def _verify_persisted_session(self, vehicle, ledger, binding, history):
        initial = _session_of(self._initial[vehicle])
        if ledger["sessionGeneration"] == 1:
            if binding is None and _session_of(ledger) == initial:
                return
        elif (type(binding) is dict and binding.keys() == {"requestId", "predecessor"}
              and _uuid(binding["requestId"]) and _uuid(ledger["transitionId"])
              and _successor_of(binding["predecessor"], _session_of(ledger))):
            predecessor = binding["predecessor"]
            if (predecessor["sessionGeneration"] != 1 or predecessor == initial) and (
                not ledger["pendingSuccessor"] or (
                    _session_of(ledger["latest"]) == predecessor and not history
                )
            ):
                return
        raise DittoError("C5_SESSION_UNVERIFIED")

    @staticmethod
    def _activation_identity(ledger, readback):
        return (ledger["transitionId"], _session_of(ledger), readback[2]["_ingress"]["rollover"])

    def _require_activation(self, vehicle, ledger, readback):
        if ledger["sessionGeneration"] > 1:
            with self._activation_lock:
                _, cached = self._activated.get(vehicle, (0, None))
                if cached != self._activation_identity(ledger, readback):
                    raise DittoError("C5_ROLLOVER_ACTIVATION_PENDING")

    def _publish_activation(self, vehicle, path, candidate, fence, snapshot):
        transition_id, successor, binding = candidate
        generation = successor["sessionGeneration"]
        may_publish = True
        for _ in range(self._attempts + 1):
            with self._activation_lock:
                current = self._activated.get(vehicle)
                if current is snapshot:
                    highest, cached = current or (0, None)
                    if fence == candidate and generation >= highest:
                        if cached == candidate:
                            return
                        if may_publish:
                            self._activated[vehicle] = (generation, candidate)
                            return
                        # A concurrent operation invalidated or replaced the cache.
                        raise DittoError("C5_ROLLOVER_UNRESOLVED")
                    historical_retry = (
                        fence is not None and cached == fence
                        and highest > generation
                        and fence[0] != transition_id
                        and fence[2]["requestId"] != binding["requestId"]
                    )
                    if not historical_retry:
                        self._activated[vehicle] = (highest, None)
                    code = ("C5_ROLLOVER_UNVERIFIED" if fence is not None and fence[0] == transition_id
                            else "C5_ROLLOVER_PREDECESSOR_MISMATCH")
                    raise DittoError(code)
                snapshot = current
                may_publish = False
            # Another call changed the cache while our snapshot was in use.
            ledger, _, _, _, readback = self._load(vehicle, path)
            fence = self._activation_identity(ledger, readback) if ledger["sessionGeneration"] > 1 else None
        raise DittoError("C5_ROLLOVER_UNRESOLVED")

    def apply_rollover(self, vehicle, request_id, *, authorization):
        """Fence an authorized predecessor, then attest authoritative Ditto readback.

        The injected client implements authenticated get, claim and confirm.
        Backend claim enforces expiry on the issuer's clock. Reconcile through
        this method after restart before accepting successor traffic.
        """
        if type(vehicle) is not str or vehicle not in self._initial or not _uuid(request_id):
            raise DittoError("C5_ROLLOVER_UNVERIFIED")
        path = f"things/sdv:{vehicle}/features/v2"
        decision = _verify_rollover_decision(authorization.get(vehicle, request_id), vehicle, request_id)
        original = deepcopy({key: decision[key] for key in _DECISION_FIELDS - {"state"}})
        transition_id = original["authorizationId"]
        predecessor = original["predecessor"]
        successor = original["successor"]
        binding = {"requestId": request_id, "predecessor": predecessor}

        def verify_reply(value, allowed):
            reply = _verify_rollover_decision(value, vehicle, request_id)
            if reply["state"] not in allowed or any(reply[key] != val for key, val in original.items()):
                raise DittoError("C5_ROLLOVER_UNVERIFIED")
            return reply

        for attempt in range(self._attempts + 1):
            with self._activation_lock:
                snapshot = self._activated.get(vehicle)
            ledger, etag, _, _, readback = self._load(vehicle, path)
            candidate = (transition_id, successor, binding)
            fence = self._activation_identity(ledger, readback) if ledger["sessionGeneration"] > 1 else None
            if decision["state"] == "ACTIVATED":
                self._publish_activation(vehicle, path, candidate, fence, snapshot)
                return decision
            if etag is None:
                raise DittoError("C5_ROLLOVER_PREDECESSOR_MISMATCH")
            current = readback[2]
            if ledger["transitionId"] == transition_id:
                if fence != candidate or decision["state"] != "CLAIMED":
                    raise DittoError("C5_ROLLOVER_UNVERIFIED")
                decision = verify_reply(
                    authorization.confirm(vehicle, request_id, transition_id, successor.copy()), ("ACTIVATED",),
                )
                # Ditto can advance during confirmation without changing this instance's cache.
                ledger, _, _, _, readback = self._load(vehicle, path)
                fence = self._activation_identity(ledger, readback) if ledger["sessionGeneration"] > 1 else None
                self._publish_activation(vehicle, path, candidate, fence, snapshot)
                return decision
            if _session_of(ledger) != predecessor or ledger["pendingSuccessor"]:
                raise DittoError("C5_ROLLOVER_PREDECESSOR_MISMATCH")
            if attempt == self._attempts:
                break
            # Missing status history is the store's representation of watermark zero.
            fence = load_ledger(dict(
                ledger, **successor, transitionId=transition_id, pendingSuccessor=True,
                observationCount=0, observationIds={},
            ))
            metadata = dict(fence, rollover=binding)
            if self._max_metadata_bytes is not None and len(encode_json(metadata)) > self._max_metadata_bytes:
                raise WatermarkError("C5_REPLAY_CAPACITY")
            updated = dict(current, _ingress=metadata)
            _check_status_read_size(readback, updated)
            if decision["state"] == "AUTHORIZED":
                decision = verify_reply(
                    authorization.claim(vehicle, request_id, transition_id), ("CLAIMED", "ACTIVATED"),
                )
                if decision["state"] == "ACTIVATED":
                    # Another ingress completed the transition. Verify a fresh fence before accepting it.
                    continue
            try:
                self._http._http("PUT", path + "/properties", match_etag=etag, value=updated)
            except DittoError as error:
                if error.status != 412 and error.code not in _UNCERTAIN:
                    raise
            # Every outcome, including success, requires an authoritative readback.
        raise DittoError("C5_ROLLOVER_UNRESOLVED")

    def persist_health(self, topic, raw):
        """Return the original fingerprint after confirmed commit or exact retry."""
        if not isinstance(topic, str) or not topic.endswith("/v2/health"):
            raise EventError("TOPIC_MISMATCH")
        candidate = fingerprint_envelope(topic, raw)
        vehicle = candidate.envelope["vehicleId"]
        if vehicle not in self._initial:
            raise EventError("UNREGISTERED_SESSION")
        feature_path = f"things/sdv:{vehicle}/features/v2"
        for attempt in range(self._attempts + 1):
            ledger, etag, _, history, readback = self._load(vehicle, feature_path)
            updated = record_observation(ledger, candidate, **self._limits)
            self._require_activation(vehicle, ledger, readback)
            if updated is None:
                return candidate
            if attempt == self._attempts:
                break
            updated.update(history)
            if ledger["sessionGeneration"] > 1:
                updated["rollover"] = readback[2]["_ingress"]["rollover"]
            if (self._max_metadata_bytes is not None
                    and len(encode_json(updated)) > self._max_metadata_bytes):
                raise WatermarkError("C5_REPLAY_CAPACITY")
            projection = dict(candidate.envelope, _ingress=updated)
            projection["lastEventId"] = projection.pop("eventId")
            try:
                if etag is None:
                    result = self._http._http("PUT", feature_path, create_only=True,
                                              value={"properties": projection})
                else:
                    result = self._http._http("PUT", feature_path + "/properties",
                                              match_etag=etag, value=projection)
            except DittoError as error:
                if error.status == 412:
                    continue
                if error.code not in _UNCERTAIN:
                    raise
                return self._reconcile_uncertain(vehicle, feature_path, candidate)
            if result is None:
                continue  # Conditional creation received HTTP 412.
            if result.status_code in (201, 204):
                return candidate
            return self._reconcile_uncertain(vehicle, feature_path, candidate)
        raise DittoError("DITTO_CONCURRENT_UPDATE", 412)

    def persist_status(self, topic, raw):
        """Commit a reset and its status record under the current properties ETag."""
        if not isinstance(topic, str) or not topic.endswith("/v2/status"):
            raise EventError("TOPIC_MISMATCH")
        candidate = fingerprint_envelope(topic, raw)
        event = candidate.envelope
        vehicle = event["vehicleId"]
        if vehicle not in self._initial:
            raise EventError("UNREGISTERED_SESSION")
        feature_path = f"things/sdv:{vehicle}/features/v2"
        revision = event["statusRevision"]
        key = str(revision)
        record = {"idHash": sha256(event["statusEventId"].encode("utf-8")).hexdigest(),
                  "fingerprint": candidate.sha256}
        uncertain = False

        for attempt in range(self._attempts + 1):
            ledger, etag, projection, history, readback = self._load(vehicle, feature_path)
            if (ledger["pendingSuccessor"] or event["sessionId"] != ledger["sessionId"]
                    or event["sessionGeneration"] != ledger["sessionGeneration"]):
                raise EventError("UNREGISTERED_SESSION")
            self._require_activation(vehicle, ledger, readback)
            records = history.get("statusRecords", {})
            if records.get(key) == record:
                return candidate
            if uncertain:
                raise DittoError("C5_WRITE_UNRESOLVED")
            if key in records or any(entry["idHash"] == record["idHash"] for entry in records.values()):
                raise EventError("EVENT_ID_CONFLICT")
            if revision <= history.get("statusHighWatermark", 0):
                raise EventError("OUT_OF_ORDER")
            if projection is None:
                raise EventError("REFERENCE_MISMATCH")

            context = {field: projection[field] for field in (
                "vehicleId", "sessionId", "sessionGeneration", "health", "faults",
            )}
            context["observationRef"] = {
                field: ledger["latest"][field]
                for field in ("eventId", "sequence", "frame", "sourceTimestamp")
            }
            validate_status_reference(event, context, source_silent=projection["sourceSilent"])
            if attempt == self._attempts:
                break

            metadata = dict(ledger, statusHighWatermark=revision,
                            statusRecords={**records, key: record})
            if ledger["sessionGeneration"] > 1:
                metadata["rollover"] = readback[2]["_ingress"]["rollover"]
            if (self._max_metadata_bytes is not None
                    and len(encode_json(metadata)) > self._max_metadata_bytes):
                raise WatermarkError("C5_REPLAY_CAPACITY")
            updated = dict(projection, _ingress=metadata)
            updated.update({field: event[field] for field in _STATUS_OVERLAY})
            updated["lastEventId"] = updated.pop("eventId")
            _check_status_read_size(readback, updated)
            try:
                result = self._http._http("PUT", feature_path + "/properties",
                                          match_etag=etag, value=updated)
            except DittoError as error:
                if error.status == 412:
                    continue
                if error.code not in _UNCERTAIN:
                    raise
                uncertain = True
            else:
                if result.status_code in (201, 204):
                    return candidate
                uncertain = True
        raise DittoError("DITTO_CONCURRENT_UPDATE", 412)


    def _reconcile_uncertain(self, vehicle, path, candidate):
        try:
            ledger, _, _, _, readback = self._load(vehicle, path)
            if record_observation(ledger, candidate, **self._limits) is None:
                self._require_activation(vehicle, ledger, readback)
                return candidate
        except (WatermarkError, EventError) as error:
            raise DittoError("C5_WRITE_UNRESOLVED") from error
        raise DittoError("C5_WRITE_UNRESOLVED")
