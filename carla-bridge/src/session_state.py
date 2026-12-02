"""Persisted CARLA session generation and the one-runner-per-world guard.

V2-C2: a restart creates a new session with an increasing, persisted
generation, and UTC must not roll backwards across sessions. The claim is a
read-modify-write under one exclusive claim file per state directory
(`session-claim.lock`, created with O_EXCL like the world owner file, because flock
is not shared between containers on macOS; shared by the legacy and the per-vehicle
claim), written atomically
before the run publishes anything, so concurrent runs can never claim the same
generation and a crashed run still uses up its generation. A missing file means
no earlier session; an unreadable file is an error, never a reset to 1.

An externally approved session (for example generation 1 for the initial C5
integration) is passed as `generation`; it must still exceed any persisted one.

world_lock gives one runner ownership of a CARLA world, keyed on the episode ID
the server reports (not the host alias), for the whole run, taken before world
settings change or actors spawn. Its owner file lives in the host-level owner
directory (OWNER_DIR, see run-fleet.sh), not in a runner's state directory, so it
covers every checkout on the host; fleet_runner also refuses a world that already
has vehicles with our role names.
"""

import json
import os
import socket
import time
from contextlib import contextmanager
from datetime import datetime, timezone


def _iso(moment):
    return moment.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _read(path):
    if not os.path.exists(path):
        return None
    try:
        with open(path) as handle:
            previous = json.load(handle)
        generation = previous["sessionGeneration"]
        origin = datetime.fromisoformat(previous["utcOrigin"].replace("Z", "+00:00"))
    except (ValueError, KeyError, TypeError) as error:
        raise ValueError(f"unreadable session state {path}; fix it, do not delete it") from error
    if type(generation) is not int or generation < 1:
        raise ValueError(f"invalid session generation in {path}")
    return previous, origin


CLAIM_LOCK = "session-claim.lock"
VEHICLES_STATE = "session-state-vehicles.json"
CLAIM_TIMEOUT_SECONDS = 15.0  # a claim takes milliseconds; longer means a stale file


class ClaimBusy(RuntimeError):
    """Another session claim holds this state directory (or left its claim file)."""


@contextmanager
def _claim_lock(state_dir):
    """One claim at a time per state directory, legacy or per-vehicle, across
    processes and containers: the claim file is created with O_EXCL and removed on
    exit. A waiting claim retries until CLAIM_TIMEOUT_SECONDS, then names the file."""
    path = os.path.join(os.fspath(state_dir), CLAIM_LOCK)
    deadline = time.monotonic() + CLAIM_TIMEOUT_SECONDS
    while True:
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise ClaimBusy(f"another session claim holds {path}; delete it if no "
                                "runner is claiming a session") from None
            time.sleep(0.05)
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump({"pid": os.getpid(), "host": socket.gethostname()}, handle)
        yield
    finally:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass


def ensure_not_per_vehicle(state_dir):
    """A legacy SESSION_ID run must not reuse a directory holding per-vehicle sessions."""
    if os.path.exists(os.path.join(os.fspath(state_dir), VEHICLES_STATE)):
        raise ValueError("runner state directory holds per-vehicle sessions; a legacy "
                         "SESSION_ID run cannot reuse it (use a fresh RUNNER_STATE)")


def claim_session(path, *, session_id, utc_origin, generation=None):
    path = os.fspath(path)
    if generation is not None and (type(generation) is not int or generation < 1):
        raise ValueError("approved session generation must be an integer >= 1")
    state_dir = os.path.dirname(path) or "."
    with _claim_lock(state_dir):
        ensure_not_per_vehicle(state_dir)
        state = _read(path)
        if state is not None:
            previous, last_origin = state
            if utc_origin <= last_origin:
                raise ValueError("UTC origin must be later than the previous session's")
            if session_id == previous.get("sessionId"):
                raise ValueError("session ID was already used by the previous session")
            if generation is not None and generation <= previous["sessionGeneration"]:
                raise ValueError(f"approved generation {generation} does not exceed persisted "
                                 f"generation {previous['sessionGeneration']}")
        if generation is None:
            generation = state[0]["sessionGeneration"] + 1 if state else 1

        record = {"sessionGeneration": generation, "sessionId": session_id,
                  "utcOrigin": _iso(utc_origin)}
        temporary = f"{path}.tmp"
        with open(temporary, "w") as handle:
            json.dump(record, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        return generation


def ensure_fresh_state(state_dir):
    """Refuse a state directory that already holds any session state (per-vehicle or
    legacy session-state.json); an approved generation-1 run needs a fresh one."""
    used = sorted(p for p in os.listdir(os.fspath(state_dir))
                  if p.startswith("session-state") and p.endswith(".json"))
    if used:
        raise ValueError(f"runner state directory already used ({', '.join(used)}); "
                         "use a fresh RUNNER_STATE for an approved generation-1 run")


def claim_vehicle_sessions(state_dir, sessions, utc_origin):
    """Claim all three vehicles' authorized sessions in one atomic commit.

    `sessions` is {vehicleId: {"sessionId", "sessionGeneration"}}. The claims are
    one record in `session-state-vehicles.json`, written to a temporary file,
    fsynced and renamed into place under the state lock, so either all three are
    committed or none is; a failed write removes its temporary file. An approved
    generation-1 run needs a fresh directory, so any existing state is refused.
    """
    state_dir = os.fspath(state_dir)
    path = os.path.join(state_dir, VEHICLES_STATE)
    with _claim_lock(state_dir):
        ensure_fresh_state(state_dir)  # refuses legacy and per-vehicle state alike
        record = {vid: {"sessionGeneration": entry["sessionGeneration"],
                        "sessionId": entry["sessionId"], "utcOrigin": _iso(utc_origin)}
                  for vid, entry in sessions.items()}
        temporary = f"{path}.tmp"
        try:
            with open(temporary, "w") as handle:
                json.dump(record, handle)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        except BaseException:
            if os.path.exists(temporary):
                os.unlink(temporary)
            raise


class RunnerBusy(RuntimeError):
    """Another fleet runner already holds this CARLA world."""


class WorldLock:
    """Ownership of one CARLA world; release() is idempotent."""

    def __init__(self, path):
        self.path = path
        self._held = True

    def release(self):
        if self._held:
            self._held = False
            try:
                os.unlink(self.path)
            except FileNotFoundError:
                pass


def world_lock(state_dir, world_id):
    """Take ownership of the CARLA world whose episode ID is `world_id`.

    Keyed on the world the server reports, never on the host name used to reach
    it, so two aliases of one CARLA server compete for the same owner file.
    The file is created with O_EXCL, which is atomic on a shared bind mount
    (flock is not shared between containers on macOS). A run killed without
    cleanup leaves the file behind; the RunnerBusy message names it.
    """
    path = os.path.join(os.fspath(state_dir), f"world-{int(world_id)}.owner")
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        raise RunnerBusy(f"another fleet runner owns CARLA world {world_id} ({path}); "
                         "stop it, or delete the file if that run is gone") from None
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump({"pid": os.getpid(), "host": socket.gethostname(),
                       "since": datetime.now(timezone.utc).isoformat()}, handle)
    except BaseException:
        # An incomplete owner file would block every later runner: remove it.
        os.unlink(path)
        raise
    return WorldLock(path)
