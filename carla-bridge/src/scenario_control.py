"""Per-vehicle scenario control for the CARLA scenario provider.

HTTP threads call handle_post/handle_result. The fleet runner's main loop calls
drain() before each tick, applies each Change to the CARLA world, then
complete(). handle_post blocks until its change is applied, so the reply's
`active` flag describes the world, not an intention. The acknowledgement shape
is what Ankit's HttpSimulatorControlAdapter checks; results follow his
HttpActionExecution.result poll. No health is decided here.
"""

import json
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone

MAX_BODY = 65536
SCENARIO = "LIDAR_OBSTRUCTION"
ACTIONS = ("INJECT_SCENARIO", "CLEAR_SCENARIO")
FIELDS = ("vehicleId", "action", "scenario", "actionId", "traceId")
# Demo only (no backend contract yet): dashboard fault buttons -> timeline actions.
DEMO_FAULTS = {
    ("SENSOR_FAILURE", "INJECT"): "DEGRADE_START", ("SENSOR_FAILURE", "CLEAR"): "DEGRADE_END",
    ("SOURCE_PAUSE", "INJECT"): "DROPOUT_START", ("SOURCE_PAUSE", "CLEAR"): "DROPOUT_END",
}


@dataclass
class Change:
    vehicle_id: str
    action: str
    action_id: str
    trace_id: str
    noop: bool


class _Invalid(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def _no_duplicates(pairs):
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise _Invalid(400, "duplicate key")
    return dict(pairs)


def _iso(moment):
    return moment.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


class ScenarioControl:
    def __init__(self, vehicle_id, clock=lambda: datetime.now(timezone.utc)):
        self.vehicle_id = vehicle_id
        self._clock = clock
        self._lock = threading.Condition()
        self._pending = []
        self._records = {}   # actionId -> {"request", "reply", "status", "started", "done"}
        self._active = False
        self._stopped = False
        self._view = False   # demo: CARLA window camera should follow this vehicle
        self._faults = []    # demo: timeline actions requested from the dashboard

    @property
    def active(self):
        with self._lock:
            return self._active

    def _parse(self, body):
        if len(body) > MAX_BODY:
            raise _Invalid(400, "body too large")
        try:
            data = json.loads(body, object_pairs_hook=_no_duplicates)
        except (ValueError, UnicodeDecodeError) as error:
            if isinstance(error, _Invalid):
                raise
            raise _Invalid(400, "malformed JSON") from error
        if not isinstance(data, dict):
            raise _Invalid(400, "expected an object")
        for key in FIELDS:
            value = data.get(key)
            if not isinstance(value, str) or not value.strip() or value != value.strip():
                raise _Invalid(400, f"invalid {key}")
        if data["vehicleId"] != self.vehicle_id:
            raise _Invalid(409, f"provider serves {self.vehicle_id}, not {data['vehicleId']}")
        if data["action"] not in ACTIONS or data["scenario"] != SCENARIO:
            raise _Invalid(422, "unsupported action or scenario")
        return {key: data[key] for key in FIELDS}

    def handle_post(self, body, timeout=1.5):
        try:
            request = self._parse(body)
        except _Invalid as error:
            return error.status, {"error": error.message}
        deadline = time.monotonic() + timeout
        with self._lock:
            if self._stopped:
                return 503, {"error": "provider stopping"}
            record = self._records.get(request["actionId"])
            if record is not None:
                if record["request"] != request:
                    return 409, {"error": "actionId reused with a different payload"}
            else:
                inject = request["action"] == "INJECT_SCENARIO"
                change = Change(self.vehicle_id, request["action"], request["actionId"],
                                request["traceId"], noop=(inject == self._active))
                record = {"request": request, "reply": None, "status": "ACCEPTED",
                          "started": None, "change": change}
                self._records[request["actionId"]] = record
                self._pending.append(change)
            while record["reply"] is None and not self._stopped:
                left = deadline - time.monotonic()
                if left <= 0:
                    return 504, {"error": "not applied in time"}
                self._lock.wait(left)
            if record["reply"] is None:
                return 503, {"error": "provider stopping"}
            return record["reply"]

    def handle_result(self, action_id):
        with self._lock:
            record = self._records.get(action_id)
            if record is None or record["status"] == "ACCEPTED":
                return 404, {"error": "unknown action"}
            request = record["request"]
            return 200, {"vehicleId": request["vehicleId"], "actionId": request["actionId"],
                         "traceId": request["traceId"], "status": record["status"],
                         "executionStartedAt": _iso(record["started"])}

    def drain(self):
        """Hand the runner at most one change per tick, oldest first.

        Later changes wait for the next tick, so an inject and a clear sent
        together each get their own frame and a real effect in the world.
        """
        with self._lock:
            changes, self._pending = self._pending[:1], self._pending[1:]
            for change in changes:
                record = self._records[change.action_id]
                record["status"], record["started"] = "EXECUTING", self._clock()
            return changes

    def complete(self, change, ok, ground_truth, world_active=None):
        """world_active: whether the obstruction is in the world after the apply.

        The runner passes it because timeline steps can change the world between
        HTTP calls; without it, the requested action is assumed to have taken effect.
        """
        with self._lock:
            record = self._records[change.action_id]
            if world_active is not None:
                self._active = world_active
            elif ok:
                self._active = change.action == "INJECT_SCENARIO"
            record["status"] = "SUCCEEDED" if ok else "FAILED"
            record["groundTruth"] = ground_truth
            status = 200 if ok else 500
            reply = {**record["request"], "active": self._active} if ok else {"error": "apply failed"}
            record["reply"] = (status, reply)
            self._lock.notify_all()

    def request_view(self):
        """Ask the runner to point CARLA's window camera at this vehicle (no world change)."""
        with self._lock:
            self._view = True

    def take_view(self):
        """Runner: True once per view request."""
        with self._lock:
            wanted, self._view = self._view, False
            return wanted

    def request_fault(self, fault, action):
        """Queue a demo fault ("SENSOR_FAILURE"/"SOURCE_PAUSE", "INJECT"/"CLEAR")."""
        try:
            timeline_action = DEMO_FAULTS[(fault, action)]
        except (KeyError, TypeError):
            raise ValueError(f"unknown demo fault {fault!r} {action!r}") from None
        with self._lock:
            self._faults.append(timeline_action)

    def take_faults(self):
        """Runner: the queued timeline actions, oldest first, each returned once."""
        with self._lock:
            faults, self._faults = self._faults, []
            return faults

    def stop(self):
        with self._lock:
            self._stopped = True
            self._lock.notify_all()
