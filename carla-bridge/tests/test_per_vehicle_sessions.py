"""Distinct authorized generation-1 sessions per vehicle (#73 sessions.json schema).

The runner reads Ankit's sessions file, writes each vehicle's session into its
manifest row and observations, and leaves no shared top-level session that a
consumer could apply to all three vehicles.
"""

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from carla_observation import build_observation  # noqa: E402
from front_lidar import FrontReading  # noqa: E402
from run_manifest import build_manifest, session_of  # noqa: E402
from sessions_file import load_sessions  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SYNTHETIC = ROOT / "tests/fixtures/v2/integration/synthetic-sessions.json"
T0 = datetime(2026, 11, 29, 12, 0, 0, tzinfo=timezone.utc)
ACTORS = [("vehicle-001", 1, 4), ("vehicle-002", 2, 5), ("vehicle-003", 3, 6)]
SESSIONS = {f"vehicle-00{n}": {"sessionId": f"approved-00{n}", "sessionGeneration": 1}
            for n in (1, 2, 3)}


def manifest(**kwargs):
    return build_manifest(utc_origin=T0, simulation_origin=10.0, actors=ACTORS,
                          run={"map": "test"}, clock_uncertainty_seconds=0.001, **kwargs)


def write(tmp_path, data):
    path = tmp_path / "sessions.json"
    path.write_text(json.dumps(data) if not isinstance(data, str) else data)
    return path


# --- loading the #73 sessions file ---

def test_loads_the_checked_in_synthetic_sessions_fixture():
    sessions = load_sessions(SYNTHETIC)
    assert sessions["vehicle-002"] == {"sessionId": "synthetic-c5-002", "sessionGeneration": 1}


def test_loads_a_bare_sessions_object(tmp_path):
    assert load_sessions(write(tmp_path, SESSIONS)) == SESSIONS


@pytest.mark.parametrize("change, message", [
    (lambda s: s.pop("vehicle-003"), "three"),
    (lambda s: s.update({"vehicle-004": {"sessionId": "x", "sessionGeneration": 1}}), "three"),
    (lambda s: s["vehicle-001"].update(sessionGeneration=2), "generation 1"),
    (lambda s: s["vehicle-001"].update(sessionGeneration=True), "generation 1"),
    (lambda s: s["vehicle-001"].update(sessionId=" padded"), "session ID"),
    (lambda s: s["vehicle-001"].update(sessionId=""), "session ID"),
    (lambda s: s["vehicle-002"].update(sessionId="approved-001"), "distinct"),
    (lambda s: s["vehicle-001"].update(extra=1), "only sessionId"),
])
def test_rejects_an_invalid_sessions_file(tmp_path, change, message):
    data = json.loads(json.dumps(SESSIONS))
    change(data)
    with pytest.raises(ValueError, match=message):
        load_sessions(write(tmp_path, data))


def test_rejects_duplicate_keys(tmp_path):
    text = ('{"vehicle-001": {"sessionId": "a", "sessionGeneration": 1}, '
            '"vehicle-001": {"sessionId": "b", "sessionGeneration": 1}}')
    with pytest.raises(ValueError, match="Duplicate"):
        load_sessions(write(tmp_path, text))


# --- manifest rows ---

def test_each_manifest_row_carries_its_own_session_and_no_shared_one():
    m = manifest(sessions=SESSIONS)
    assert "sessionId" not in m and "sessionGeneration" not in m
    assert [session_of(m, v) for v in ("vehicle-001", "vehicle-002", "vehicle-003")] == [
        ("approved-001", 1), ("approved-002", 1), ("approved-003", 1)]


def test_a_shared_session_keeps_the_top_level_fields_and_fills_every_row():
    m = manifest(session_id="carla-x", generation=4)
    assert (m["sessionId"], m["sessionGeneration"]) == ("carla-x", 4)
    assert all((r["sessionId"], r["sessionGeneration"]) == ("carla-x", 4) for r in m["vehicles"])


def test_session_of_reads_a_manifest_without_row_sessions():
    m = manifest(session_id="carla-x", generation=4)
    for row in m["vehicles"]:
        del row["sessionId"], row["sessionGeneration"]
    assert session_of(m, "vehicle-002") == ("carla-x", 4)


def test_exactly_one_session_form_is_required():
    with pytest.raises(ValueError):
        manifest(session_id="carla-x", generation=1, sessions=SESSIONS)
    with pytest.raises(ValueError):
        manifest()


# --- observations ---

def test_observations_carry_their_vehicles_session():
    m = manifest(sessions=SESSIONS)
    obs = build_observation(manifest=m, vehicle_id="vehicle-003", sequence=0, frame=7,
                            simulation_seconds=10.5, reading=FrontReading(20.0, True, None),
                            processed_at=datetime(2026, 11, 29, 12, 0, 1, tzinfo=timezone.utc))
    assert (obs["sessionId"], obs["sessionGeneration"]) == ("approved-003", 1)
    assert obs["eventId"] == "vehicle-003-s1-0"


# --- per-vehicle claims in the runner's state directory ---

def test_each_vehicle_claims_its_own_generation_one_on_fresh_state(tmp_path):
    from session_state import claim_vehicle_sessions
    claim_vehicle_sessions(tmp_path, SESSIONS, T0)
    state = json.loads((tmp_path / "session-state-vehicles.json").read_text())
    for vid, entry in SESSIONS.items():
        assert (state[vid]["sessionId"], state[vid]["sessionGeneration"]) == (entry["sessionId"], 1)


def test_reusing_generation_one_on_used_state_is_refused_before_any_claim(tmp_path):
    from session_state import claim_vehicle_sessions
    claim_vehicle_sessions(tmp_path, SESSIONS, T0)
    fresh = {vid: {"sessionId": e["sessionId"] + "-b", "sessionGeneration": 1}
             for vid, e in SESSIONS.items()}
    before = {p.name: p.read_text() for p in tmp_path.glob("session-state-*.json")}
    with pytest.raises(ValueError):
        claim_vehicle_sessions(tmp_path, fresh, T0)
    assert {p.name: p.read_text() for p in tmp_path.glob("session-state-*.json")} == before


def test_a_write_failing_partway_commits_no_claim(tmp_path, monkeypatch):
    import session_state
    from session_state import claim_vehicle_sessions
    real_dump, calls = session_state.json.dump, []

    def dump_then_fail(obj, handle, **kwargs):
        calls.append(1)
        handle.write('{"vehicle-001": ')  # partial write, then the disk fails
        raise OSError("disk full")

    monkeypatch.setattr(session_state.json, "dump", dump_then_fail)
    with pytest.raises(OSError):
        claim_vehicle_sessions(tmp_path, SESSIONS, T0)
    monkeypatch.setattr(session_state.json, "dump", real_dump)
    assert sorted(p.name for p in tmp_path.iterdir() if not p.name.endswith(".lock")) == []
    claim_vehicle_sessions(tmp_path, SESSIONS, T0)  # the run can still claim afterwards


# --- one directory-level lock, no mixed legacy/per-vehicle use (review of #76) ---

def _blocks_while_locked(state_dir, claim):
    """True if `claim` waits while another claim holds the directory's claim file, then completes."""
    import threading
    done = threading.Event()
    lock = state_dir / "session-claim.lock"
    lock.write_text("held by another claim")
    worker = threading.Thread(target=lambda: (claim(), done.set()))
    worker.start()
    waited = not done.wait(0.3)
    lock.unlink()
    worker.join(5)
    return waited and done.is_set()


def test_legacy_and_per_vehicle_claims_share_one_directory_lock(tmp_path):
    from session_state import claim_session, claim_vehicle_sessions
    legacy_dir, vehicles_dir = tmp_path / "legacy", tmp_path / "vehicles"
    legacy_dir.mkdir(), vehicles_dir.mkdir()
    assert _blocks_while_locked(legacy_dir, lambda: claim_session(
        legacy_dir / "session-state.json", session_id="s-a", utc_origin=T0))
    assert _blocks_while_locked(vehicles_dir, lambda: claim_vehicle_sessions(vehicles_dir, SESSIONS, T0))


def test_a_legacy_claim_on_per_vehicle_state_is_refused(tmp_path):
    from session_state import claim_session, claim_vehicle_sessions
    claim_vehicle_sessions(tmp_path, SESSIONS, T0)
    with pytest.raises(ValueError, match="per-vehicle"):
        claim_session(tmp_path / "session-state.json", session_id="s-legacy",
                      utc_origin=datetime(2026, 12, 2, tzinfo=timezone.utc))
    assert not (tmp_path / "session-state.json").exists()


def test_a_per_vehicle_claim_on_legacy_state_is_refused(tmp_path):
    from session_state import claim_session, claim_vehicle_sessions
    claim_session(tmp_path / "session-state.json", session_id="s-legacy", utc_origin=T0)
    with pytest.raises(ValueError):
        claim_vehicle_sessions(tmp_path, SESSIONS, T0)
    assert not (tmp_path / "session-state-vehicles.json").exists()


def test_a_held_claim_file_times_out_with_its_name(tmp_path, monkeypatch):
    import session_state
    from session_state import claim_session
    monkeypatch.setattr(session_state, "CLAIM_TIMEOUT_SECONDS", 0.2)
    (tmp_path / "session-claim.lock").write_text("left by a crashed claim")
    with pytest.raises(session_state.ClaimBusy, match="session-claim.lock"):
        claim_session(tmp_path / "session-state.json", session_id="s", utc_origin=T0)
    assert not (tmp_path / "session-state.json").exists()


def test_a_refused_claim_releases_the_claim_file(tmp_path):
    from session_state import claim_session, claim_vehicle_sessions
    claim_vehicle_sessions(tmp_path, SESSIONS, T0)
    with pytest.raises(ValueError):
        claim_session(tmp_path / "session-state.json", session_id="s", utc_origin=T0)
    assert not (tmp_path / "session-claim.lock").exists()
    with pytest.raises(ValueError):
        claim_vehicle_sessions(tmp_path, SESSIONS, T0)
    assert not (tmp_path / "session-claim.lock").exists()
