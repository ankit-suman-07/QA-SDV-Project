"""Persisted CARLA session generation and the one-runner-per-world guard.

V2-C2: a restart creates a new session with an increasing, persisted
generation, and UTC must not roll backwards across sessions. The claim is a
read-modify-write under an exclusive lock (`<state>.lock`), written atomically
before the run publishes anything, so concurrent runs can never claim the same
generation and a crashed run still uses up its generation. A missing file means
no earlier session; an unreadable file is an error, never a reset to 1.

An externally approved session (for example generation 1 for the initial C5
integration) is passed as `generation`; it must still exceed any persisted one.

runner_lock holds a non-blocking exclusive lock per CARLA host:port for the
whole run, taken before world settings change or actors spawn. It covers runners
sharing this state directory; fleet_runner also refuses a world that already has
vehicles with our role names.
"""

import fcntl
import json
import os
import re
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


def claim_session(path, *, session_id, utc_origin, generation=None):
    path = os.fspath(path)
    if generation is not None and (type(generation) is not int or generation < 1):
        raise ValueError("approved session generation must be an integer >= 1")
    with open(f"{path}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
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


class RunnerBusy(RuntimeError):
    """Another fleet runner already holds this CARLA world."""


def runner_lock(state_dir, carla_host, carla_port):
    """Hold the world lock for the run; close the returned handle to release it."""
    name = re.sub(r"[^A-Za-z0-9.-]", "_", f"{carla_host}-{carla_port}")
    handle = open(os.path.join(os.fspath(state_dir), f"runner-{name}.lock"), "a")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        raise RunnerBusy(f"another fleet runner is using CARLA at {carla_host}:{carla_port}") from None
    return handle
