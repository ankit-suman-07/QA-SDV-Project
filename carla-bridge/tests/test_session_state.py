"""Persisted, strictly increasing session generation per V2-C2 restarts."""

import json
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from session_state import claim_session  # noqa: E402

T0 = datetime(2026, 11, 25, 12, 0, 0, 500000, tzinfo=timezone.utc)


def test_first_session_is_generation_one(tmp_path):
    assert claim_session(tmp_path / "state.json", session_id="a", utc_origin=T0) == 1


def test_each_later_session_gets_the_next_generation(tmp_path):
    path = tmp_path / "state.json"
    claim_session(path, session_id="a", utc_origin=T0)
    claim_session(path, session_id="b", utc_origin=T0 + timedelta(seconds=60))
    assert claim_session(path, session_id="c", utc_origin=T0 + timedelta(seconds=120)) == 3


def test_claim_is_persisted_before_returning(tmp_path):
    path = tmp_path / "state.json"
    claim_session(path, session_id="a", utc_origin=T0)
    assert json.loads(path.read_text()) == {
        "sessionGeneration": 1, "sessionId": "a", "utcOrigin": "2026-11-25T12:00:00.500000Z"}


def test_utc_origin_must_not_roll_backwards(tmp_path):
    path = tmp_path / "state.json"
    claim_session(path, session_id="a", utc_origin=T0)
    with pytest.raises(ValueError, match="UTC"):
        claim_session(path, session_id="b", utc_origin=T0)
    assert json.loads(path.read_text())["sessionGeneration"] == 1


def test_reused_session_id_is_rejected(tmp_path):
    path = tmp_path / "state.json"
    claim_session(path, session_id="a", utc_origin=T0)
    with pytest.raises(ValueError, match="session"):
        claim_session(path, session_id="a", utc_origin=T0 + timedelta(seconds=1))


def test_corrupt_state_is_not_reset_to_one(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{not json")
    with pytest.raises(ValueError):
        claim_session(path, session_id="a", utc_origin=T0)


import fcntl  # noqa: E402
import multiprocessing  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402

from session_state import RunnerBusy, world_lock  # noqa: E402


def test_claim_waits_while_another_claim_holds_the_state_lock(tmp_path):
    path = tmp_path / "state.json"
    with open(tmp_path / "session-state.lock", "a") as held:  # the directory-level lock
        fcntl.flock(held, fcntl.LOCK_EX)
        result = {}
        worker = threading.Thread(target=lambda: result.update(
            g=claim_session(path, session_id="a", utc_origin=T0)))
        worker.start()
        time.sleep(0.2)
        blocked = worker.is_alive() and not path.exists()
        fcntl.flock(held, fcntl.LOCK_UN)
    worker.join(2)
    assert blocked and result == {"g": 1}


def _claim(path, index, results):
    try:
        results.put(claim_session(path, session_id=f"s{index}",
                                  utc_origin=T0 + timedelta(seconds=index)))
    except ValueError:
        results.put("rejected")


def test_concurrent_claims_never_share_a_generation(tmp_path):
    path = str(tmp_path / "state.json")
    results = multiprocessing.Queue()
    workers = [multiprocessing.Process(target=_claim, args=(path, i, results)) for i in range(8)]
    for w in workers:
        w.start()
    for w in workers:
        w.join(10)
    outcomes = [results.get(timeout=1) for _ in workers]
    generations = sorted(g for g in outcomes if g != "rejected")
    assert generations == list(range(1, len(generations) + 1))
    assert json.loads((tmp_path / "state.json").read_text())["sessionGeneration"] == len(generations)


def _start(state_dir, results, barrier):
    barrier.wait()
    try:
        lock = world_lock(state_dir, 4242)
        results.put("started")
        time.sleep(0.5)
        lock.release()
    except RunnerBusy:
        results.put("busy")


def test_concurrent_runner_starts_on_one_world_admit_exactly_one(tmp_path):
    results, barrier = multiprocessing.Queue(), multiprocessing.Barrier(2)
    workers = [multiprocessing.Process(target=_start, args=(str(tmp_path), results, barrier))
               for _ in range(2)]
    for w in workers:
        w.start()
    for w in workers:
        w.join(10)
    assert sorted(results.get(timeout=1) for _ in workers) == ["busy", "started"]


def test_world_lock_is_released_and_release_is_idempotent(tmp_path):
    lock = world_lock(tmp_path, 4242)
    lock.release()
    lock.release()
    world_lock(tmp_path, 4242).release()


def test_different_worlds_do_not_block_each_other(tmp_path):
    a, b = world_lock(tmp_path, 4242), world_lock(tmp_path, 4243)
    a.release()
    b.release()


def test_busy_message_names_the_owner_file(tmp_path):
    held = world_lock(tmp_path, 4242)
    try:
        world_lock(tmp_path, 4242)
    except RunnerBusy as busy:
        assert "world-4242.owner" in str(busy)
    finally:
        held.release()


def test_explicit_approved_generation_one_on_fresh_state(tmp_path):
    path = tmp_path / "state.json"
    assert claim_session(path, session_id="approved-1", utc_origin=T0, generation=1) == 1
    assert json.loads(path.read_text())["sessionId"] == "approved-1"


def test_explicit_generation_must_exceed_the_persisted_one(tmp_path):
    path = tmp_path / "state.json"
    claim_session(path, session_id="a", utc_origin=T0, generation=1)
    with pytest.raises(ValueError, match="generation"):
        claim_session(path, session_id="b", utc_origin=T0 + timedelta(seconds=5), generation=1)


@pytest.mark.parametrize("bad", [0, -1, True, 1.0])
def test_explicit_generation_must_be_a_positive_integer(tmp_path, bad):
    with pytest.raises(ValueError, match="generation"):
        claim_session(tmp_path / "s.json", session_id="a", utc_origin=T0, generation=bad)


def test_failed_owner_metadata_write_removes_the_file_so_another_runner_can_own(tmp_path, monkeypatch):
    import session_state

    def broken_dump(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(session_state.json, "dump", broken_dump)
    with pytest.raises(OSError):
        world_lock(tmp_path, 4242)
    monkeypatch.undo()
    assert not (tmp_path / "world-4242.owner").exists()
    world_lock(tmp_path, 4242).release()  # another runner acquires it afterwards
