"""Runner-level ownership of a CARLA world (review of #71).

The runner is driven against a fake CARLA client: these tests check when the
world is touched and that ownership is always released, not CARLA itself.
"""

import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.modules.setdefault("carla", types.ModuleType("carla"))

import fleet_runner  # noqa: E402
from session_state import RunnerBusy, world_lock  # noqa: E402

EPISODE = 4242


class FakeBlueprint:
    def set_attribute(self, key, value):
        pass


class FakeWorld:
    def __init__(self, *, map_name="Carla/Maps/Town10HD_Opt", spawn_ok=True):
        self.id = EPISODE
        self.map_name = map_name
        self.spawn_ok = spawn_ok
        self.applied = []

    def get_map(self):
        return types.SimpleNamespace(name=self.map_name,
                                     get_spawn_points=lambda: [object()] * 5)

    def get_actors(self):
        return []

    def get_settings(self):
        return types.SimpleNamespace(synchronous_mode=False, fixed_delta_seconds=None)

    def apply_settings(self, settings):
        self.applied.append((settings.synchronous_mode, settings.fixed_delta_seconds))

    def get_blueprint_library(self):
        return types.SimpleNamespace(find=lambda name: FakeBlueprint())

    def try_spawn_actor(self, blueprint, spawn_point):
        return None if not self.spawn_ok else pytest.fail("spawn not expected")


class FakeClient:
    def __init__(self, world, *, destroy_fails=False):
        self.world = world
        self.destroy_fails = destroy_fails

    def set_timeout(self, seconds):
        pass

    def get_world(self):
        return self.world

    def apply_batch_sync(self, commands, wait):
        if self.destroy_fails:
            raise RuntimeError("CARLA connection lost during cleanup")
        return []


@pytest.fixture
def runner_env(tmp_path, monkeypatch):
    monkeypatch.setenv("OUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("SESSION_STATE", str(tmp_path / "state" / "session-state.json"))
    (tmp_path / "state").mkdir()
    # World ownership lives in its own fixed directory, not in RUNNER_STATE.
    monkeypatch.setenv("OWNER_DIR", str(tmp_path / "owners"))
    (tmp_path / "owners").mkdir()
    monkeypatch.setattr(fleet_runner, "carla", types.SimpleNamespace(
        command=types.SimpleNamespace(DestroyActor=lambda actor_id: actor_id)), raising=False)
    return tmp_path / "state"


def test_ownership_is_keyed_on_the_world_not_the_host_name(tmp_path):
    held = world_lock(tmp_path, EPISODE)
    try:
        with pytest.raises(RunnerBusy):
            world_lock(tmp_path, EPISODE)
    finally:
        held.release()
    world_lock(tmp_path, EPISODE).release()


def test_a_host_alias_cannot_take_a_world_another_runner_owns(runner_env, monkeypatch):
    world = FakeWorld()
    held = world_lock(runner_env.parent / "owners", EPISODE)  # first runner, connected as host.docker.internal
    try:
        monkeypatch.setenv("CARLA_HOST", "192.168.1.20")  # same CARLA, another name
        with pytest.raises(RunnerBusy):
            fleet_runner.main(connect=lambda host, port: FakeClient(world))
        assert world.applied == []  # refused before the world settings changed
    finally:
        held.release()


def test_ownership_is_released_when_startup_checks_fail(runner_env):
    world = FakeWorld(map_name="Carla/Maps/Town01")
    with pytest.raises(SystemExit):
        fleet_runner.main(connect=lambda host, port: FakeClient(world))
    world_lock(runner_env.parent / "owners", EPISODE).release()  # free again


def test_ownership_is_released_and_settings_restored_when_spawn_fails(runner_env):
    world = FakeWorld(spawn_ok=False)
    with pytest.raises(RuntimeError, match="spawn point blocked"):
        fleet_runner.main(connect=lambda host, port: FakeClient(world))
    assert world.applied[-1] == (False, None)  # original settings restored
    world_lock(runner_env.parent / "owners", EPISODE).release()


def test_ownership_is_released_and_settings_restored_when_cleanup_fails(runner_env):
    world = FakeWorld(spawn_ok=False)
    with pytest.raises(RuntimeError):
        fleet_runner.main(connect=lambda host, port: FakeClient(world, destroy_fails=True))
    assert world.applied[-1] == (False, None)
    world_lock(runner_env.parent / "owners", EPISODE).release()


def test_invalid_timeline_is_rejected_before_carla_or_a_session(runner_env, tmp_path, monkeypatch):
    bad = tmp_path / "bad.json"
    bad.write_text('{"steps": [{"at": NaN, "vehicleId": "vehicle-002", "action": "INJECT"}]}')
    monkeypatch.setenv("SCENARIO", str(bad))
    connected = []
    with pytest.raises(ValueError):
        fleet_runner.main(connect=lambda host, port: connected.append(host) or FakeClient(FakeWorld()))
    assert connected == []  # CARLA never contacted, so no world change
    assert not (runner_env / "session-state.json").exists()  # no session claimed


def test_invalid_sessions_file_is_rejected_before_carla(runner_env, tmp_path, monkeypatch):
    bad = tmp_path / "sessions.json"
    bad.write_text('{"vehicle-001": {"sessionId": "a", "sessionGeneration": 2}}')
    monkeypatch.setenv("SESSIONS_FILE", str(bad))
    connected = []
    with pytest.raises(ValueError):
        fleet_runner.main(connect=lambda host, port: connected.append(host) or FakeClient(FakeWorld()))
    assert connected == []


def test_sessions_file_and_a_single_approved_session_are_exclusive(runner_env, monkeypatch):
    synthetic = os.path.join(os.path.dirname(__file__), "..", "..",
                             "tests/fixtures/v2/integration/synthetic-sessions.json")
    monkeypatch.setenv("SESSIONS_FILE", synthetic)
    monkeypatch.setenv("SESSION_ID", "approved-a")
    monkeypatch.setenv("SESSION_GENERATION", "1")
    connected = []
    with pytest.raises(SystemExit):
        fleet_runner.main(connect=lambda host, port: connected.append(host) or FakeClient(FakeWorld()))
    assert connected == []


@pytest.mark.parametrize("used", ["session-state.json", "session-state-vehicles.json"])
def test_used_state_directory_is_refused_before_carla(runner_env, monkeypatch, used):
    (runner_env / used).write_text('{"sessionGeneration": 1, "sessionId": "old", '
                                   '"utcOrigin": "2026-11-28T00:00:00.000000Z"}')
    synthetic = os.path.join(os.path.dirname(__file__), "..", "..",
                             "tests/fixtures/v2/integration/synthetic-sessions.json")
    monkeypatch.setenv("SESSIONS_FILE", synthetic)
    connected = []
    with pytest.raises(ValueError, match="already used"):
        fleet_runner.main(connect=lambda host, port: connected.append(host) or FakeClient(FakeWorld()))
    assert connected == []  # no world mutation or warmup


def test_a_legacy_run_on_per_vehicle_state_is_refused_before_carla(runner_env, monkeypatch):
    (runner_env / "session-state-vehicles.json").write_text("{}")
    connected = []
    with pytest.raises(ValueError, match="per-vehicle"):
        fleet_runner.main(connect=lambda host, port: connected.append(host) or FakeClient(FakeWorld()))
    assert connected == []  # refused before any world mutation


def test_ownership_does_not_depend_on_the_runner_state_directory(runner_env, tmp_path, monkeypatch):
    held = world_lock(runner_env.parent / "owners", EPISODE)  # a runner using another state dir
    try:
        other = tmp_path / "other-state"
        other.mkdir()
        monkeypatch.setenv("SESSION_STATE", str(other / "session-state.json"))
        world = FakeWorld()
        with pytest.raises(RunnerBusy):
            fleet_runner.main(connect=lambda host, port: FakeClient(world))
        assert world.applied == []
    finally:
        held.release()


def test_freshness_is_rechecked_after_ownership_before_carla_changes(runner_env, monkeypatch):
    synthetic = os.path.join(os.path.dirname(__file__), "..", "..",
                             "tests/fixtures/v2/integration/synthetic-sessions.json")
    monkeypatch.setenv("SESSIONS_FILE", synthetic)
    world = FakeWorld()

    def connect(host, port):  # another runner uses the directory while we connect
        (runner_env / "session-state.json").write_text("{}")
        return FakeClient(world)

    with pytest.raises(ValueError, match="already used"):
        fleet_runner.main(connect=connect)
    assert world.applied == []
    world_lock(runner_env.parent / "owners", EPISODE).release()  # ownership released


def test_summary_keeps_legacy_session_fields_for_a_shared_session():
    from run_manifest import build_manifest
    from datetime import datetime, timezone
    shared = build_manifest(session_id="carla-x", generation=3,
                            utc_origin=datetime(2026, 11, 29, tzinfo=timezone.utc),
                            simulation_origin=1.0, run={}, clock_uncertainty_seconds=0.0,
                            actors=[("vehicle-001", 1, 4), ("vehicle-002", 2, 5), ("vehicle-003", 3, 6)])
    summary = fleet_runner.session_summary(shared)
    assert (summary["sessionId"], summary["sessionGeneration"]) == ("carla-x", 3)
    assert summary["sessions"]["vehicle-002"] == {"sessionId": "carla-x", "sessionGeneration": 3}
    for row in shared["vehicles"]:
        row["sessionId"] += "-" + row["vehicleId"]
    del shared["sessionId"], shared["sessionGeneration"]
    per_vehicle = fleet_runner.session_summary(shared)
    assert "sessionId" not in per_vehicle and len(per_vehicle["sessions"]) == 3
