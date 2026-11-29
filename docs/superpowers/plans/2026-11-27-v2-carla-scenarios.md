# V2 CARLA Controlled Scenarios Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a live per-vehicle CARLA scenario provider (inject/clear obstruction), plus scripted dropout and degradation, with a frame-exact ground-truth log and recorded replay inputs.

**Architecture:**
- Pure, CARLA-free modules handle request validation, idempotency, results, the timeline and ground-truth records.
- Standard-library HTTP servers (one port per vehicle) queue changes for the fleet runner's main loop. The loop applies them between ticks and wakes the waiting request.
- The CARLA calls (spawn, attach, destroy, re-aim) live only in `fleet_runner.py`.

**Tech Stack:** Python 3.10 (in the container) / 3.12 (CI), standard library `http.server` and `threading`, CARLA 0.9.15 Python API, pytest.

**Spec:** `docs/superpowers/specs/2026-11-27-v2-carla-scenarios-design.md`

## Global Constraints

- No edits outside `carla-bridge/`, `evidence/v2/emmanuel/carla-scenarios/`, `tests/fixtures/v2/carla-scenarios/` and `.gitignore`. Ankit's and Bayan's code is untouched.
- **Provider POST:** `POST /api/v1/scenarios/actions` with body `{vehicleId, action, scenario, actionId, traceId}`.
  - Reply 200, echoing all five fields, plus a boolean `active` (`true` for inject, `false` for clear).
  - Error codes: 400 invalid shape, 409 wrong vehicle or a conflicting reused `actionId`, 422 unknown action or scenario or `RESTART_APP`, 504 if not applied within **1.5 s**.
- **Result GET:** `GET /actions/{actionId}` returns `{vehicleId, actionId, traceId, status, executionStartedAt}`.
  - `status` is `EXECUTING`, `SUCCEEDED` or `FAILED`; an unknown ID is 404.
  - `executionStartedAt` is wall-clock UTC at the start of the apply.
- **Ports and limits:** default ports 8191, 8192 and 8193 for vehicle-001..003; request body cap 65536 bytes; no new dependencies.
- **Obstruction:** expected distance about 3 m; tolerance ±0.5 m while driving.
- **Dropout:** frames are discarded, so no observation is produced and the run log says `NO_SENSOR_DATA`.
- **Degradation:** the same sensor is turned to pitch +90°, so its frames come out `INVALID_FRAME`.
- No health values are produced anywhere in `carla-bridge`.

## Review Focus

1. **Concurrent POSTs for different vehicles in the same tick:** each is applied once, to its own vehicle only. Test in Task 2.
2. **The runner stopping while a POST is waiting:** reply 503, never 200. Test in Task 2.
3. **A timeline step for an unknown vehicle or action:** rejected when the file is loaded, before CARLA is touched. Test in Task 3.
4. **Clear while a dropout or degradation is active on the same vehicle:** the timeline effects are untouched, and only the obstruction is cleared. Test in Task 2 (state is kept per effect).
5. **Malformed JSON, duplicate keys, non-string IDs or blank IDs:** 400 with no state change. Test in Task 2.

---

### Task 1: Live spike (throwaway): attached prop detection and sky re-aim

**Files:** Create `carla-bridge/spikes/scenario_spike.py` (throwaway; deleted in Task 5 and summarised in the evidence README).

- [ ] Spawn one car at Town10 spawn point 1 with the fleet runner's LiDAR settings. Attach `static.prop.streetbarrier` (or another prop the LiDAR hits) at sensor x + 3.0 m, z = sensor z − 1.0.
- [ ] Record the `extract_front` distance for 20 ticks, parked and then on autopilot.
- [ ] Then `set_transform` the sensor to pitch +90° and record 10 ticks.
- [ ] Expected: the distance is within ±0.5 m of the geometric value, and the pitched sensor gives `INVALID_FRAME`.
- [ ] If the attached prop isn't detected, switch Task 4 to the per-tick-moved prop (spec fallback) and write that down. If the pitched sensor still returns points, switch to the sensor-swap fallback.
- [ ] No commit beyond writing the result into the ledger.

### Task 2: Scenario control core (validation, idempotency, results, apply queue)

**Files:**
- Create: `carla-bridge/src/scenario_control.py`
- Test: `carla-bridge/tests/test_scenario_control.py`

**Interfaces:**
- Produces:
  - `class ScenarioControl(vehicle_id: str, clock=lambda: datetime.now(timezone.utc))`
  - `.handle_post(body: bytes, timeout: float = 1.5) -> tuple[int, dict]`, called from HTTP threads. It blocks until applied, timed out or stopped.
  - `.handle_result(action_id: str) -> tuple[int, dict]`
  - `.drain() -> list[Change]`, called by the main loop: it returns the pending changes and marks them `EXECUTING` with `executionStartedAt = clock()`.
  - `.complete(change: Change, ok: bool, ground_truth: dict)`, which wakes the waiter and sets `SUCCEEDED` or `FAILED`.
  - `.stop()`: any pending or future waiter gets 503.
  - `.active -> bool` (obstruction only).
  - `Change`: a dataclass with `vehicle_id, action ("INJECT_SCENARIO"|"CLEAR_SCENARIO"), action_id, trace_id, noop: bool`.
  - Inject while active, or clear while inactive, gives a `Change` with `noop=True`. It still goes through the loop so the ground truth records it.

- [ ] **Step 1: Failing tests.** Drive applies with a helper thread that calls `drain()` then `complete()`.
  - `test_inject_ack_echoes_identity_and_active_true`: status 200, and the reply equals `{vehicleId, action, scenario: "LIDAR_OBSTRUCTION", actionId, traceId, active: True}`.
  - `test_clear_ack_has_active_false`
  - `test_wrong_vehicle_is_409_without_state_change`
  - `test_restart_app_and_unknown_scenario_are_422`
  - `test_malformed_bodies_are_400` (parametrised): non-JSON, duplicate keys, missing ID, blank or padded ID, non-string ID, a body over 65536 bytes.
  - `test_same_action_id_same_payload_returns_original_reply_without_second_apply`: `drain()` yields one change in total.
  - `test_same_action_id_different_payload_is_409`
  - `test_not_applied_within_timeout_is_504`: a timeout of 0.05 with no drainer.
  - `test_stop_while_waiting_is_503`
  - `test_result_lifecycle`: an unknown ID is 404; after `drain()` the status is `EXECUTING` with `executionStartedAt` set; after `complete(ok=True)` it is `SUCCEEDED`; with `ok=False` it is `FAILED`.
  - `test_inject_twice_second_is_noop_change`
  - `test_concurrent_posts_for_two_controls_apply_once_each` (Review Focus 1)
- [ ] **Step 2:** Run `python3 -m pytest -q carla-bridge/tests/test_scenario_control.py`. Expected: they fail on assertions (start from a name-only stub). Commit as RED.
- [ ] **Step 3:** Implement. Use `json.loads` with `object_pairs_hook` to reject duplicate keys. Use one `threading.Condition` per control.
- [ ] **Step 4:** The tests pass. Commit as GREEN: `feat(carla-bridge): scenario control core`.

### Task 3: Timeline, ground truth and expected distance

**Files:**
- Create: `carla-bridge/src/scenario_timeline.py` and `carla-bridge/src/ground_truth.py`
- Tests: `carla-bridge/tests/test_scenario_timeline.py` and `carla-bridge/tests/test_ground_truth.py`

**Interfaces:**
- Produces:
  - `load_timeline(path) -> list[Step]`. `Step` is a dataclass with `at_seconds: float, vehicle_id: str, action: str`. Allowed actions: `INJECT_OBSTRUCTION, CLEAR_OBSTRUCTION, DROPOUT_START, DROPOUT_END, DEGRADE_START, DEGRADE_END`. Steps are sorted and stable; an unknown vehicle or action, a negative time or a bad shape raises `ValueError`.
  - `due(steps, elapsed_seconds) -> list[Step]`: pops and returns the steps whose `at_seconds <= elapsed`.
  - `expected_distance(sensor_x: float, prop_x: float, prop_extent_x: float) -> float`, equal to `round(prop_x - prop_extent_x - sensor_x, 3)`, all in vehicle coordinates.
  - `ground_truth_line(*, manifest, vehicle_id, actor_id, sensor_id, prop_actor_id, scenario, event, trigger, action_id, trace_id, frame, simulation_seconds, wall_utc, expected) -> str`: one JSON line. `sourceTimestamp` is mapped exactly as `carla_observation` does, and `wallTimestamp` is ISO microseconds.

- [ ] **Step 1: Failing tests.**
  - The timeline sorts by time.
  - Rejections: unknown vehicle "vehicle-004", unknown action, negative time, non-list JSON (Review Focus 3).
  - `due` returns each step exactly once.
  - `expected_distance(2.4, 5.6, 0.2) == 3.0`.
  - A ground-truth line contains every field above.
  - Its `sourceTimestamp` equals `build_observation`'s for the same `simulation_seconds`, including a `.123456Z` origin.
  - `trigger` is `"ACTION"` with IDs, or `"TIMELINE"` with null IDs.
- [ ] **Step 2:** Run the tests and watch them fail. Commit RED.
- [ ] **Step 3:** Implement. Reuse `carla_observation`'s mapping by moving its UTC mapping into a shared function `map_source_utc(manifest, simulation_seconds) -> str` in `carla_observation.py`. Keep `build_observation`'s output unchanged: the existing tests must still pass.
- [ ] **Step 4:** All tests in `carla-bridge/tests` pass. Commit GREEN.

### Task 4: HTTP servers and runner integration

**Files:**
- Create: `carla-bridge/src/control_server.py` (test: `carla-bridge/tests/test_control_server.py`)
- Modify: `carla-bridge/src/fleet_runner.py`, `carla-bridge/run-fleet.sh` and `carla-bridge/README.md`

**Interfaces:**
- Consumes: `ScenarioControl` (Task 2); `load_timeline`, `due`, `expected_distance` and `ground_truth_line` (Task 3).
- Produces: `serve(control: ScenarioControl, port: int) -> ThreadingHTTPServer`, which is started in a daemon thread. It routes POST `/api/v1/scenarios/actions` and GET `/actions/{id}`; everything else is 404. Content type is `application/json`.

- [ ] **Step 1: Failing tests.** A real server on port 0, with urllib requests and a helper drainer thread.
  - The POST round trip gives 200 and the exact reply shape. The test also checks the reply against the same rules as `HttpSimulatorControlAdapter`: every echoed field is a string and `active` is a boolean matching inject. These rules are mirrored in the test, not imported.
  - GET of a result.
  - An unknown path is 404.
  - A Content-Length over 65536 is 400 without reading the body.
- [ ] **Step 2:** RED commit. **Step 3:** implement `control_server.py`. **Step 4:** GREEN commit.
- [ ] **Step 5: Runner wiring.** This is the CARLA layer: no unit tests, verified live in Task 5.
  - New environment variables: `DURATION_SECONDS=0` means run until SIGINT/SIGTERM. `CONTROL=1` starts `serve()` on `CONTROL_PORT_BASE` (8190) + N. `SCENARIO=/scenarios/<file>` loads a timeline.
  - Before each `world.tick()`:
    - apply `due()` timeline steps and `control.drain()` changes
    - inject: spawn the prop attached at the spec offset and confirm it exists. Clear: destroy it and confirm it's gone.
    - a dropout sets a per-vehicle flag that makes the loop call `on_missing` instead of `on_frame`
    - degradation calls `sensor.set_transform` (pitch +90 / back to 0)
    - write a `ground_truth_line` to `ground-truth.jsonl` through `LineSink`, then `complete()`
  - Effects are kept separately per vehicle (Review Focus 4).
  - On exit: `control.stop()` for each control, then cleanup also destroys any live props, which are counted in `summary.cleanup`.
  - `run-fleet.sh`: when `CONTROL=1`, add `-p 127.0.0.1:819N:819N` for N = 1, 2, 3, and mount `carla-bridge/scenarios` read-only at `/scenarios`. Pass through `CONTROL`, `SCENARIO` and `DURATION_SECONDS`.
  - Add `carla-bridge/scenarios/{obstruction-vehicle-002,dropout-vehicle-003,degrade-vehicle-001}.json`.
  - README: the demo wiring (the backend properties `sdv.v2.actions.scenario-providers[vehicle-00N]=http://127.0.0.1:819N` and `sdv.v2.actions.results[vehicle-00N]=http://127.0.0.1:819N`, one publisher per vehicle), the timeline format and the ground-truth fields.
- [ ] **Step 6:** Full suite green (CI's command). Commit `feat(carla-bridge): live scenario provider and timeline in the fleet runner`.

### Task 5: Live verification, evidence and replay fixtures

**Files:** `evidence/v2/emmanuel/carla-scenarios/README.md` plus samples; `tests/fixtures/v2/carla-scenarios/<name>/` (manifest, `vehicle-00N.jsonl`, `ground-truth.jsonl`, README); delete `carla-bridge/spikes/`.

- [ ] **Live HTTP run:** `CONTROL=1 DRIVE=1 DURATION_SECONDS=0` on Town10.
  - `curl` inject for vehicle-002, wait 10 s, clear, wait 10 s, then inject and clear once more to show rerun without a restart, then Ctrl-C.
  - Check: vehicle-002's observations are within ±0.5 m of the ground-truth `expected` on every frame between INJECTED and CLEARED.
  - After that frame they're above 10 m whenever the run log shows `NO_FRONT_HIT` or open road.
  - vehicle-001 and -003 show no reading at or below 5 m attributable to a prop. Their ground truth has no events.
  - Both POSTs returned 200 in under 1.5 s, and GET shows `SUCCEEDED` with `executionStartedAt` between the request and the reply.
- [ ] **Timeline runs:** run each of the three scenario files for 30 s.
  - Dropout: no observations for vehicle-003 between START and END, with a gap above 0.5 s.
  - Degradation: vehicle-001 has `sensorAvailable=false` between START and END.
  - The other vehicles are unaffected.
- [ ] Replay every run, per vehicle, through the actual `Publisher` (stub brokers): all accepted.
- [ ] Copy the three timeline runs and the HTTP run unchanged into the fixtures, labelled `CARLA`. Write the evidence README with the SHA, commands, pass/fail per check, and the limits (stub brokers, a single run each, no Velocitas in the loop).
- [ ] Commit `test(carla-bridge): live scenario evidence and CARLA replay fixtures`.
