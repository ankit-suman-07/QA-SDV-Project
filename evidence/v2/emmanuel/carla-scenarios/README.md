# CARLA controlled scenarios: live verification

**Owner:** Emmanuel · **Date:** 2026-11-28 (UTC) · **Provenance:** live CARLA ·
**Code:** `5e07080` on `emmanuel/feature/v2-carla-scenarios` (stacked on #71) for the
runs below; later sections name their own revision ·
**Design:** [spec](../../../../docs/superpowers/specs/2026-11-27-v2-carla-scenarios-design.md)

Host, CARLA build and settings as in [the fleet runner evidence](../carla-fleet-runner/README.md).
All runs use autopilot with all three vehicles driving. Each run's full output is in
[carla-bridge/replay](../../../../carla-bridge/replay/README.md). Every check below
comes from [check_scenario_run.py](check_scenario_run.py); its output per run is
`<run>.check.json` here.

## Spike (before building)

- **Attached prop.** A `static.prop.streetbarrier` attached 3.0 m ahead of the
  sensor read 2.3925 m both parked and at 8 m/s. The geometric value is 2.39 m.
- **Sensor re-aim rejected.** Pitching the sensor +90° still returned points
  (50 m, `NO_FRONT_HIT`), so the design's re-aim was dropped.
- **Degradation uses a short-range sensor.** A temporary 1.0 m-range LiDAR at the
  same mount returned zero points (`INVALID_FRAME`) on every frame.

## Results

| Run | Check | Result |
|---|---|---|
| HTTP, vehicle-002 | 2 inject/clear cycles; replies | 200 in 3–73 ms, `active` matched; results `SUCCEEDED`, `executionStartedAt` set |
| | repeated `actionId` | original reply, no second prop |
| | wrong vehicle / `RESTART_APP` | 409 / 422 |
| | distance while injected | 202/202 frames at 2.3924 m, expected 2.393 m (tolerance ±0.5) |
| | after clear | 50 m and 29–50 m within 2 s |
| Timeline obstruction, vehicle-002 | 5–15 s | 100/100 frames within tolerance; 50 m after clear |
| Timeline dropout, vehicle-003 | 5–10 s | 0 observations; source gap 5.1 s (> 0.5 s) |
| Timeline degradation, vehicle-001 | 5–15 s | 100/100 `sensorAvailable=false`, distance null |
| Isolation | other vehicles, every run | 0 readings ≤ 5 m, 0 unavailable |
| Publisher replay | every vehicle, every run (actual `Publisher`, stub brokers) | all accepted |
| Cleanup | every run | owned actors and props destroyed, 0 errors |

The first HTTP attempt crashed on the first inject: the ground-truth arguments were
in the wrong order. The runner's cleanup still removed all 7 actors, including the
prop. A failing test reproduced the crash (`test_scenario_world.py`) before the fix.
That failed run's output is not kept.

## Not covered

- **Downstream:** Ankit's backend, the dashboard click, real KUKSA and MQTT, and
  Velocitas or Ditto were not in the loop. The provider was driven by `curl` with
  the same request and reply shapes his adapter checks.
- **Repeatability:** each scenario ran once. The seeded autopilot gave identical
  trajectories across runs.
- **Wall lag:** `maxWallLagSeconds` reached 0.93 s in the HTTP run, against
  0.03–0.09 s in earlier runs. Not investigated.

## Review fixes: same-frame reversals and finite timeline times (2026-11-29)

Ankit's #72 review asked for two things: conflicting inject and clear commands
for one vehicle must not both claim an effect on the same frame, and timelines
with non-finite times must be rejected. Code on top of `62e0a47`.

- **One change per vehicle per tick.** Any further inject or clear for that
  vehicle, and any further due timeline step, waits a tick (0.1 s, inside the
  1.5 s reply limit). If a timeline step changed a vehicle this tick, that
  vehicle's HTTP changes wait too.
  - Tests: `test_drain_hands_over_one_change_per_tick_so_reversals_get_their_own_frame`
    and `test_one_change_per_vehicle_per_tick_defers_the_rest_in_order`.
- **Timeline loading** rejects NaN, ±Infinity, overflowing numbers such as
  `1e400`, and duplicate keys (`test_nonfinite_times_and_duplicate_keys_are_rejected_on_load`).
- **Live:** an inject and a clear were sent to vehicle-002 at the same moment.
  Both got 200. The clear arrived first and was a `NOOP` on frame 20792; the inject
  landed on frame 20793, where the LiDAR read 2.392 m. Cleanup removed 7 actors,
  including the prop, with 0 errors.

## Second review: validation order and success after the tick (2026-11-29)

Ankit's second #72 review: validate the scenario timeline before modifying the
CARLA world or allocating a session; report success only after the simulation
tick completes; a regression for tick failure; incorporate the final #71.

- **#71 incorporated:** `emmanuel/feature/v2-carla-fleet-runner-v2` (world-keyed
  ownership, release on every failure path, approved session) merged in `b8ac556`;
  conflicts in `fleet_runner.py`, `run-fleet.sh` and the README resolved by hand.
- **Validation order:** `SCENARIO`, `BROKER_ENDPOINTS`, `CONTROL_PORT_BASE` and the
  approved session are all parsed before CARLA is contacted.
  `test_invalid_timeline_is_rejected_before_carla_or_a_session`: CARLA is never
  connected and no session state is written. Checked that it fails when timeline
  loading is moved back after the connection.
- **Success after the tick:** `apply_and_tick` applies the due changes, ticks, and
  only then completes the HTTP actions. SUCCEEDED requires the tick to have
  completed and produced the frame the change was applied for; if the tick
  raises, each action is FAILED (HTTP 500) and the error propagates.
  `test_scenario_tick.py`: status is EXECUTING during the tick; tick failure →
  FAILED and re-raised; a tick that lands on another frame → FAILED.
- **Full suite:** 753 passed, 2 skipped (`python -m pytest -q -ra -m "not integration"`).
- **Live, Town10, `CONTROL=1`, generation 8:** inject on vehicle-002 → HTTP 200,
  `active: true`, then SUCCEEDED; clear → 200, `active: false`, SUCCEEDED. Ground
  truth recorded INJECTED and CLEARED with the action and trace IDs; runner exit 0,
  owner file released.

## Third review: ground truth only after frame verification (2026-11-29)

`apply_and_tick` now holds each applied change's ground-truth line until the tick
has completed and returned the frame the change was applied for; only then is it
written to `ground-truth.jsonl` (timeline steps and HTTP actions alike). A failed
tick or an unexpected frame records nothing as confirmed and reports the HTTP
actions FAILED. Regressions in `test_scenario_tick.py`:
`test_failed_tick_records_no_ground_truth`,
`test_unexpected_frame_records_no_ground_truth` and
`test_timeline_step_ground_truth_waits_for_the_verified_tick` failed before the
change; `test_ground_truth_is_recorded_after_a_verified_tick` covers the normal
path. Full suite: 757 passed, 2 skipped. This branch does not yet contain #71's
`745863a`; it is merged in once #71 merges.

## Obstruction ladder matching V1 (2026-11-30)

The CARLA obstruction now follows V1's ladder (`vehicle-simulator/src/lidar_trajectory.py`):
the obstacle's near face steps **35 → 20 → 8 → 3 m** ahead of the front LiDAR, one
rung per V1 publish interval (5 s), holds at 3 m, and on clear steps back out
(8 → 20 → 35 m) before removal. Previously it jumped straight to 2.39 m, so no CARLA
run produced a WARNING-band (5–10 m) reading although C4 keeps that threshold.

- Obstacle: `static.prop.trafficwarning` (2.9 m wide). The previous street barrier is
  0.38 m wide across the beam and was missed at 20–35 m. Placement uses the spawned
  prop's measured bounding box. Ground truth has one line per rung (`INJECTED`, `RUNG`,
  `CLEAR_REQUESTED`, `CLEARED`) with the geometric expected distance.
- HTTP: inject is `active: true` once the first rung is placed; clear is `active: false`
  at once while the obstacle steps out.
- Tests: `test_obstruction_ladder.py` (rung sequence, hold, step-out and removal,
  re-inject while clearing, no-ops, per-vehicle independence, measured placement);
  existing scenario tests updated. Full suite: 1112 passed, 2 skipped.
- Live, Town10, parked, synthetic per-vehicle sessions, inject at +8 s, clear 25 s later:

  | Rung | Expected | Measured (median) | C4 health |
  |---|---|---|---|
  | 1 | 35.003 m | 50 m (no front hit) | HEALTHY |
  | 2 | 20.003 m | 20.07 m | HEALTHY |
  | 3 | 8.003 m | 8.05 m | WARNING |
  | 4 (hold, 101 frames) | 3.003 m | 3.05 m | CRITICAL |
  | clear: 8, 20, 35 m | as above | 8.05, 20.07, 50 | WARNING → HEALTHY |

  vehicle-001 and vehicle-003 stayed at 50 m; cleanup 6/6, no errors.
- **Limit:** the 35 m rung is beyond reliable detection with this LiDAR configuration
  (32 channels, 100k points/s): it reads as no front hit. Both are above 10 m, so the
  health classification is the same as V1's. The checker's publisher step needs #77
  for per-vehicle manifests.

### First rung moved to 30 m (2026-11-30)

Ankit's scenario requirement: "introduce a simulated obstacle within the front LiDAR
detection range" and publish the actual measured distance. The 35 m rung read as no
front hit, so the ladder is now **30 → 20 → 8 → 3 m** (V1 starts at 35 m; every CARLA
rung is now a real detection, and the C4 health sequence is unchanged). Live, Town10,
inject only, 30 s: 30.003 → median 30.16 m, 20.003 → 20.07 m, 8.003 → 8.07 m,
3.003 → 3.05 m (110 frames). At 30 m, 11 of 50 frames still read no front hit (50 m), so detection at the far rung is partial; 20, 8 and 3 m were detected on every frame after the move.

## Road obstruction: approach, slow down and stop (2026-11-30)

Supersedes the attached ladder above. Requested behaviour: the obstacle stands on the
road some metres ahead and the car slows as it approaches, as V1 showed. Ankit's
scenario requirements: an obstacle within the front LiDAR range, the actual measured
distance published, only the selected vehicle affected, clear restores normal input,
health decided by Velocitas (C4).

- **Inject:** a `static.prop.trafficwarning` is placed on the target's own lane, on the
  straight part ahead (up to 30 m, at least 12 m so the approach crosses WARNING), not
  attached to the car. The car drives toward it (Traffic Manager path along the lane,
  30 km/h). Ground truth `INJECTED` records the placement distance, obstacle and vehicle
  pose, and the geometric sensor-to-face distance.
- **Approach:** below 20 m measured, the runner drives the car itself (`approach.py`):
  throttle/brake along a stopping curve (3 m/s²) to a stop at 4 m, inside V1's ≤ 5 m
  braking band. It uses only the car's own LiDAR reading and speed; health is still
  Velocitas's. Ground truth `TAKEOVER`, `BRAKING`, `STOPPED` with geometric and measured
  distance and speed.
- **Clear:** the obstacle is removed, brake released, autopilot resumes; `CLEARED`.
- **Fleet spawn points** are now `1,88,105` (each ≥ 45 m of straight lane ahead, ≥ 142 m
  apart). With `1,2,3` the obstacle landed around a corner and the moving car came into
  vehicle-003's view (28.6 m reading). Earlier evidence used `1,2,3`.
- **Tests:** `test_approach.py` (stopping curve, braking, straight-lane reach) and
  `test_obstruction_road.py` (placement in lane and not attached, takeover/brake/stop,
  clear and resume, only the target steered, no-ops, lane bend, too little straight lane,
  placement distance before the next tick). Full suite: 1125 passed, 2 skipped.
- **Live, Town10, synthetic per-vehicle sessions, cars parked until inject:**

  | | Result |
  |---|---|
  | Placement | 30 m ahead; geometric 26.40 m to the near face |
  | Takeover | measured 19.11 m at 8.63 m/s |
  | Bands | WARNING 12 readings, CRITICAL 158 |
  | Stop | geometric 4.00 m, measured 3.99 m, 0 m/s |
  | Clear | readings back to 50 m; car resumes |
  | Isolation | vehicle-001 and vehicle-003: no reading ≤ 5 m |
  | Publisher (with #77) | 499/499 each |

  Two runs gave the same takeover, braking and stop values.
- **Earlier attempts, kept as found:** spawn point 2 put the obstacle around a bend
  (negative geometric distance, vehicle-003 saw vehicle-002); spawn point 2 then had only
  7 m of straight lane and the inject was refused (HTTP 500), which led to the new
  spawn points. Braking from 3.8 m without a stopping curve stopped at 0.77 m.
- **Not in scope / to confirm with Ankit:** the braking is new CARLA behaviour mirroring
  V1's simulator; no warning/braking VSS signals are published from CARLA.

## Fourth review: partial inject failures and confirmed-frame evidence (2026-12-02)

Findings (Ankit, #81): a partial obstruction inject could let a retry report success,
and braking/takeover evidence must correspond to confirmed simulator frames.

- **Partial inject rolled back.** The sign used to be recorded as active before the
  Traffic Manager steps. If one of those raised, the inject reported FAILED but the
  obstacle stayed recorded, so a retry returned NOOP and the action SUCCEEDED for a
  setup that never completed. Now any failure after the spawn destroys the sign and
  forgets it before the error is reported; a retry injects again.
  Test: `test_a_failed_inject_is_rolled_back_so_a_retry_really_injects`.
- **Unconfirmed inject is not a no-op.** If the inject's tick failed or landed on
  another frame, nothing was written to ground truth, yet a retry returned NOOP and
  SUCCEEDED. An obstacle is now marked confirmed only when its INJECTED line is
  written after a verified tick; until then a retry records INJECTED again on its
  own frame. Tests: `test_an_unconfirmed_inject_is_recorded_again_instead_of_a_noop`;
  `test_repeat_inject_and_clear_without_obstacle_are_noops` now confirms first.
- **TAKEOVER, BRAKING and STOPPED only after a verified tick.** The runner used to
  write these before `world.tick()`. They are now passed to `apply_and_tick` and
  written only if the tick produced the expected frame.
  Test: `test_vehicle_events_and_inject_confirmation_wait_for_the_verified_tick`
  (verified, other frame, tick failure).
- All five new or changed tests failed before the change.
- Suite in a fresh worktree of this branch:
  `python -m pytest -q --ignore=uprotocol --ignore=tests/test_uprotocol_transport.py`
  → 1122 passed, 2 skipped. Not re-run live in CARLA.
- Pre-push review of the above (2026-12-02) found three gaps, now fixed:
  - Reaction flags were set before the tick, so an unverified tick lost TAKEOVER /
    BRAKING / STOPPED for good. `apply_and_tick` now calls `settle_reactions(verified)`;
    on an unverified or failed tick the flags are cleared and the reactions are
    produced again on the next tick. Test:
    `test_vehicle_reactions_return_after_an_unverified_tick`.
  - A re-recorded INJECTED reused the old frame's car pose and gap. It now keeps the
    placement and measures the car and gap at its own frame. Test:
    `test_a_re_recorded_inject_measures_the_car_at_its_own_frame`.
  - CLEAR now follows the same rule: a clear whose tick was not verified is kept as
    pending, so a retry records CLEARED again instead of NOOP; only a verified CLEARED
    makes a repeat a no-op. CLEARED states `injectionConfirmed` (false when the inject
    was never confirmed). Tests: `test_an_unconfirmed_clear_is_recorded_again_instead_of_a_noop`,
    `test_clearing_an_inject_that_was_never_confirmed_says_so`; the tick test now also
    checks `settle_reactions` and `confirm(vehicle, event)`.
  - All new tests failed before the change. Suite → see the next line.
- Suite after the pre-push fixes, same command: 1126 passed, 2 skipped. Not re-run live in CARLA.

## Fifth review: untrusted readings, rollback/retry, measurement frame (2026-12-02)

Findings (Ankit, #81): handle missing, stale and invalid LiDAR readings in the
simulation; make partially failed scenario operations roll back and retry
consistently; distinguish the measurement frame from the confirmed execution frame in
the recorded evidence.

- **Untrusted readings stop an obstructed car.** The runner keeps each vehicle's last
  reading with the frame it was measured on. For an obstructed car, a reading that is
  missing (none yet, or sensor unavailable), invalid (not a finite, non-negative number)
  or older than `MAX_READING_AGE_FRAMES` = 3 frames (0.3 s) is not trusted: the runner
  takes over and brakes fully (fail-safe) and records `SENSOR_UNTRUSTED` once per spell
  with `readingStatus`. Before, a missing reading kept the previous command, so a car on
  autopilot could drive on toward the obstacle. A reading up to 3 frames old is still
  used. Consequence to note: during a source pause (dropout) of an obstructed car no new
  readings reach the runner, so that car stops after 0.3 s.
  Tests: `test_an_untrusted_reading_stops_an_obstructed_car` (missing, two invalid,
  stale), `test_a_reading_up_to_three_frames_old_is_still_trusted`.
- **Measurement frame vs execution frame.** Every reaction line (`SENSOR_UNTRUSTED`,
  `TAKEOVER`, `BRAKING`, `STOPPED`) records `expected.measurementFrame` (the frame the
  LiDAR reading came from) and `readingStatus`, while `frame` stays the confirmed frame
  the command executed on. `INJECTED` records `measurementFrame` = frame − 1: its gap and
  car pose are read from the world before the tick. Non-finite readings are recorded as
  `measuredMeters: null`. Tests:
  `test_reactions_record_the_measurement_frame_apart_from_the_execution_frame`,
  `test_injection_records_the_frame_its_geometry_was_measured_on`.
- **Consistent rollback and retry.**
  - Clear: once the sign is removed, a failure while handing the car back to the
    autopilot leaves a pending clear; the retry completes the hand-back and records
    CLEARED. Test: `test_a_clear_that_fails_after_removal_restores_the_car_on_retry`.
  - Rollback cleanup is best effort and recorded as `rollbackErrors`; it can no longer
    hide the original error. Test: `test_a_rollback_failure_does_not_hide_the_original_error`.
  - Sensor fault start: a failure after the temporary sensor is spawned destroys it.
    End: the sensor record is kept until the sensor is stopped and destroyed, so a retry
    finishes it. Tests: `test_a_degrade_that_fails_after_spawning_removes_its_sensor`,
    `test_a_degrade_end_that_fails_keeps_the_sensor_for_a_retry`.
  - Inject keeps its rollback (sign destroyed and forgotten); the car is not taken off
    the autopilot by an inject, so it needs no hand-back. The Traffic Manager path set
    for the lane ahead is not undone; it follows the lane the autopilot drives anyway.
- All 11 new tests failed before the change.
- Suite, same command: 1137 passed, 2 skipped. Not re-run live in CARLA.

## Sixth review (whole-PR): parked fleet, leaks, confirmation, frames, control (2026-12-02)

A whole-PR review against all of Ankit's findings so far found these gaps in the
fifth-review fixes; each is fixed with a test that failed first.

- **Restore the car's own mode.** `ScenarioWorld` now knows whether the fleet drives
  (`DRIVE=1`) or is parked. Clear hands the car back to that mode (autopilot cruise, or
  parked: autopilot off, brake on) instead of always starting the autopilot; a failed
  inject parks a parked car again. Tests: `test_a_failed_inject_on_a_parked_car_leaves_it_parked`,
  `test_a_clear_on_a_parked_fleet_parks_the_car_again`.
- **No leaked actors.** `destroy()` returning False (CARLA's usual failure signal) is a
  failure like an exception. A prop or sensor a rollback cannot destroy is kept in
  `orphans`, part of `owned()`, so the run's teardown still removes it; ending a sensor
  fault whose destroy returns False keeps the sensor for a retry. Tests:
  `test_an_undestroyable_prop_stays_owned_for_teardown` (raises / returns False),
  `test_a_degrade_end_whose_destroy_returns_false_keeps_the_sensor`.
- **Every state change counts only once confirmed.** DEGRADE_STARTED/ENDED and
  DROPOUT_STARTED/ENDED follow the INJECTED/CLEARED rule: a repeat before the change's
  tick was verified records it again; only after a verified tick is a repeat a NOOP.
  Test: `test_an_unconfirmed_degrade_or_dropout_is_recorded_again_instead_of_a_noop`.
- **No reaction recorded for a frame a scenario change overrode.** `control()` runs
  before the tick's changes; when a change (for example CLEAR) is applied to the same
  car on that tick, that car's reaction lines are dropped and its flags restored, so
  BRAKING and CLEARED are no longer both recorded for one frame. Reaction flags now
  restore their previous value (not just False) when a tick is not verified. Test:
  `test_reactions_of_a_vehicle_changed_on_the_same_tick_are_dropped`.
- **Two frame fields, one meaning each.** Reaction lines record `readingFrame` (the
  LiDAR reading's frame) and `stateFrame` (= frame − 1, the world state the gap and speed
  come from); INJECTED records `stateFrame`. `measurementFrame` is gone. `frame` remains
  the confirmed execution frame.
- **Control after a takeover.** Once the runner has taken over it keeps control: far
  from the obstacle it creeps on (throttle 0.3 up to 5 m/s); once stopped before the
  obstacle it stays stopped (reading noise above 4 m no longer applies throttle). After
  a fail-safe stop, the first trusted reading records `SENSOR_RESTORED` and the approach
  resumes, with BRAKING and STOPPED recorded again for the real stop. Tests:
  `test_after_a_fail_safe_stop_a_restored_reading_resumes_the_approach`,
  `test_a_car_stopped_before_the_obstacle_stays_stopped`.
- **Checker and docs.** `check_scenario_run.py` treats a start recorded again inside
  its open window as the same change (`windows_of`, test
  `test_a_change_recorded_again_after_an_unverified_tick_is_one_window`); its unused
  `TOLERANCE` is removed. `carla-bridge/README.md` describes the road obstruction and the
  reaction-line fields; the design spec and `carla-bridge/replay/README.md` mark the
  attached-prop design and recordings as superseded.
- **Tested revision:** `e0cabdc`, fresh
  worktree of this branch, macOS, project venv (Python 3.12):
  `python -m pytest -q -ra -m "not integration" --ignore=uprotocol --ignore=tests/test_uprotocol_transport.py`
  → 1147 passed, 2 skipped, 9 deselected, 468 subtests passed. The ignored modules need protobuf code CI generates. Not re-run
  live in CARLA.
- **Branch base.** This branch is stacked on #80 → #76 at `f673027` and does not yet
  contain #76's later fixes (host-level owner directory, paths with spaces, claim file).
  Per the agreed order it is updated after #76 merges; the live runs above predate them.

### Open questions for Ankit

1. Ground truth now carries the vehicle-reaction lines with the LiDAR reading they used
   (`readingFrame`, `readingStatus`, `measuredMeters`). C3 and task 13 call ground truth
   "independent". Keep them there (marked as reactions), or move them to a separate
   vehicle-control log?
2. An inject applied on a tick that is never verified keeps the obstacle in the world;
   the action reports FAILED and a retry records INJECTED on a verified frame. Should it
   instead be rolled back at once, and what should the result endpoint report meanwhile?
3. A dropout (source pause) stops the runner receiving readings, so an obstructed car
   stops after 0.3 s (fail-safe). Is dropout a publishing pause only (the car should keep
   using its sensor), or a sensor-side pause (current behaviour)?

## Seventh review: fixes to the sixth-review fixes (2026-12-02)

The re-review found three problems introduced or left by the sixth-review fixes:

- **Only inject and clear override a reaction.** Dropping every changed vehicle's
  reaction also dropped it on a tick with a degrade or dropout change, which do not
  touch the car's control: the flags were reset while the car stayed braked with the
  autopilot off, and no TAKEOVER/BRAKING was ever recorded. Now only INJECTED and CLEARED
  (which set or hand back the car's control after `control()` ran) drop that tick's
  reaction. Test with the real `ScenarioWorld` and `apply_and_tick`:
  `test_a_non_overriding_change_on_the_same_tick_keeps_the_reaction` (fails with the
  previous rule, checked by restoring it).
- **Teardown survives a sensor that cannot stop.** Teardown stopped every sensor before
  the destroy batch; one failing `stop()` (for example an orphaned sensor) skipped the
  batch and left the whole fleet in the world. `destroy_actors` records a failing stop
  and still destroys everything in one batch. Test:
  `test_teardown_destroys_everything_even_when_a_sensor_cannot_stop`.
- **A parked fleet can rerun the scenario.** Inject records the car's start pose; on a
  parked fleet, clear puts the car back there before parking it, so the next inject
  has the same straight lane ahead (task 13: rerun without rebuilding the fleet). A
  driving fleet keeps cruising from where it is. Test:
  `test_a_parked_clear_returns_the_car_to_where_the_scenario_started`.
- Noted, not changed: after a short dropout of a car already stopped before the
  obstacle, SENSOR_RESTORED resets braking/stopped, so BRAKING and STOPPED are recorded
  a second time (the checker uses the first STOPPED). On a failed inject while driving,
  the Traffic Manager path and desired speed stay set (they match the lane the
  autopilot follows).
- **Tested revision:** the commit that adds this section (parent `e0cabdc`), same
  command → 1150 passed, 2 skipped, 9 deselected, 468 subtests passed. Not re-run live in CARLA; the pose reset and teardown
  path are unit-tested against fakes only.

## Updated onto #80 / #76 (2026-12-02)

- #76's branch was merged into #80 (`b9cda77`, run-fleet.sh usage comment the only
  conflict; session mounts, host-level ownership and SPECTATOR all kept), and #80 into
  this branch (`35497d2`, no conflicts). This branch now contains #76's later fixes:
  host-level owner directory, quoted sessions mount, O_EXCL session claim file and the
  early mixed-mode refusal.
- Tests on the merged branch: carla-bridge 250 passed; suite 1170 passed, 2 skipped
  (`python -m pytest -q -ra -m "not integration" --ignore=uprotocol --ignore=tests/test_uprotocol_transport.py`).
- Still to do: one live inject/clear run in CARLA at this revision; the live results
  above predate the review fixes and this update.

## Runner parity with the end-to-end demo: warm-up, sensor fault stops the car, live runs (2026-12-02)

Branch `emmanuel/feature/v2-carla-runner-parity` from `4396e58` (#80 + #81, PR #90). Brings the
CARLA-side behaviour of the end-to-end demo into the runner itself.

- **Warm-up 5 s.** With 10 warm-up ticks the demo's first frames lagged about 5 s while
  the autopilot/Traffic Manager started. `warm_up()` ticks `WARMUP_TICKS` = 50 before the
  UTC anchor and then empties the sensor queues as a safeguard. *Correction to commit
  `0e2c184`'s message:* it says warm-up scans "were then read as live frames"; `frame_for`
  already discards frames older than the wanted one, so the drain is a safeguard, not
  the fix. Test: `test_warm_up.py`.
- **A sensor fault stops the car; recovery hands it back.** DEGRADE_START stops the car
  (autopilot off, brake) and records `stopCommanded`; DEGRADE_END hands it back in its own
  mode and records `handedBackTo` (`cruise`, `parked`, or null while an obstruction keeps
  it with the runner). While the sensor is failed, an obstruction inject, clear (and its
  retry) or a failed inject's rollback keep the car stopped instead of handing it to the
  autopilot; a fault on an obstructed car gives the runner control so the car is not left
  braked afterwards. A failed start rolls back the sensor and the car; a hand-back that
  fails after the sensor is gone is finished by the retry, which leaves a car obstructed
  since then with the runner. Tests in `test_obstruction_road.py` (sensor-fault tests,
  including `test_an_obstruction_clear_keeps_a_car_with_a_failed_sensor_stopped`,
  `test_an_inject_on_a_car_with_a_failed_sensor_does_not_drive_it`,
  `test_an_obstructed_car_is_not_stuck_after_a_short_sensor_fault`,
  `test_the_resume_retry_leaves_a_newly_obstructed_car_with_the_runner`,
  `test_a_failed_degrade_start_hands_a_driving_car_back`); the two retry tests were checked
  to fail with their code path removed.

### Live run 1: obstruction, sensor fault, source pause (code `9379152`)

Files: [live-2026-12-02-parity/](live-2026-12-02-parity/) (ground truth, summary, manifest,
checker output, the three observation streams, `phase_speeds.py` and its output).
Ground truth there uses the earlier field names `vehicleStopped`/`vehicleResumed`.

```sh
SESSIONS_FILE="$PWD/tests/fixtures/v2/integration/synthetic-sessions.json" RUNNER_STATE=<fresh dir> \
  CONTROL=1 DRIVE=1 DURATION_SECONDS=80 SPECTATOR=auto SCENARIO=live-degrade-dropout.json \
  sh carla-bridge/run-fleet.sh <out>
# about 22 s after the provider came up, then 30 s later:
curl -X POST http://127.0.0.1:8192/api/v1/scenarios/actions -H 'Content-Type: application/json' \
  -d '{"vehicleId":"vehicle-002","action":"INJECT_SCENARIO","scenario":"LIDAR_OBSTRUCTION","actionId":"live-inject-1","traceId":"live-parity-live-inject-1"}'
curl -X POST http://127.0.0.1:8192/api/v1/scenarios/actions -H 'Content-Type: application/json' \
  -d '{"vehicleId":"vehicle-002","action":"CLEAR_SCENARIO","scenario":"LIDAR_OBSTRUCTION","actionId":"live-clear-1","traceId":"live-parity-live-clear-1"}'
python evidence/v2/emmanuel/carla-scenarios/check_scenario_run.py <out>
```

macOS, CARLA 0.9.15 under Wine, Town10HD_Opt, spawn points `1,88,105`; V1 Ditto containers
were also running on the host (not used). Speeds from `phase_speeds.py` (mean of the
x/y velocity over the stated frame windows):

- vehicle-002 obstruction (inject reply `active: true`, result SUCCEEDED): placed 30 m
  ahead (geometric 26.13 m, `stateFrame` 1195, executed on 1196); TAKEOVER at 19.18 m
  measured / 8.13 m/s (`readingFrame` 1204, frame 1205); first frame at ≤ 0.1 m/s 1232;
  BRAKING and STOPPED on frame 1240 at 4.00 m measured / 3.74 m geometric; 11 WARNING and
  269 CRITICAL readings; mean 0.00 m/s over frames 1240–1497; after the clear (frame 1497)
  50 m ahead and mean 8.06 m/s over 1520–1600.
- vehicle-001 sensor fault, frames 1157–1277: 120 frames with the sensor unavailable,
  mean 0.00 m/s during, 7.34 m/s over 1300–1400 after recovery. **The car had already
  stopped on its own at frames 1153–1154** (5.13 → 0.18 → 0.00 m/s, Town10 autopilot), so
  this run does not show the fault stopping a moving car; run 2 does.
- vehicle-003 source pause, frames 1407–1467: 60 frames dropped, 6.1 s source gap; the car
  was standing in traffic before the pause (mean 0.00 m/s over 1300–1407).
- Publisher replay: 799/799, 799/799, 739/739. Max wall lag 0.143 s. Cleanup 6/6, no errors.
- Limits: every vehicle was a target at some point, so the checker's `unaffected` view is
  empty and this run does not demonstrate isolation (earlier runs above do). No
  SENSOR_UNTRUSTED occurred; that path remains unit-tested. The checker's
  `first20AfterClear` holds `[min, max]` of the first 20 frames after the clear.

### Live run 2: sensor fault on a moving car (code `3329317`)

Files: [live-2026-12-02-moving-fault/](live-2026-12-02-moving-fault/) (ground truth,
summary, manifest, vehicle-001 observations).

```sh
SESSIONS_FILE="$PWD/tests/fixtures/v2/integration/synthetic-sessions.json" RUNNER_STATE=<fresh dir> \
  DRIVE=1 DURATION_SECONDS=35 SCENARIO=live-degrade-moving.json sh carla-bridge/run-fleet.sh <out>
```

- vehicle-001 at 8.07 m/s when DEGRADE_STARTED was applied on frame 1443
  (`stopCommanded`); first frame at ≤ 0.1 m/s 1450 (0.7 s); 0.00 m/s (maximum 0.00) until
  DEGRADE_ENDED on frame 1563 (`handedBackTo: cruise`); mean 3.46 m/s over frames
  1583–1643 while driving off.
- 349 observations per vehicle, none missing; max wall lag 0.054 s; cleanup 6/6, no errors.

### Tests

Suite at `3329317`: `python -m pytest -q -ra -m "not integration" --ignore=uprotocol --ignore=tests/test_uprotocol_transport.py --ignore-glob='*test_v2_beam*'`
→ 1180 passed, 2 skipped, 9 deselected, 481 subtests passed (Beam modules from #87 need `jsonschema`, uprotocol
modules need generated protobuf code; CI installs both).

### Re-review minors (2026-12-02)

- A parked car that a clear had to hold (sensor failed) is returned to its pre-inject
  pose when the sensor recovers, so the scenario stays rerunnable. Test:
  `test_a_parked_car_held_by_a_fault_goes_home_when_the_sensor_recovers` (failed before).
- CLEARED records `handedBackTo` like DEGRADE_ENDED (null while the car is held). Test:
  `test_a_cleared_car_records_the_mode_it_was_handed_back_to` (failed before).
- `carla-bridge/README.md` notes that the runner taking an obstructed car because of a
  sensor fault writes no TAKEOVER line (DEGRADE_STARTED records it); the `apply_and_tick`
  comment now describes degrade correctly.
- Suite: same command → 1182 passed, 2 skipped, 9 deselected, 481 subtests passed. Not re-run live (unit-tested).

## Review fixes: exact-frame scans and one collection deadline per tick (2026-12-03)

Findings (Ankit, #91):

- **Future frames accepted.** `frame_for` returned the first scan with
  `frame >= wanted`, so a scan from a later tick could be published as the current one.
- **One missing scan delayed every vehicle.** Each vehicle waited its own
  `SENSOR_TIMEOUT_SECONDS` (2 s), in turn, so one missing scan held up the tick, and two
  cost 4 s, before the other vehicles were published.

Fix (`carla-bridge/src/fleet_runner.py`):

- `frame_for(frames, wanted, deadline)` returns only the scan measured on `wanted`.
  Older scans are discarded. A later scan is put back at the front of its queue for its
  own tick, and this tick records the vehicle as missing.
- `collect_frames(sources, wanted)` reads all three vehicles against **one** deadline per
  tick. After it passes, scans already queued are still read, but nothing is waited for.
  So a missing scan costs the tick at most 2 s in total and the other vehicles still
  publish if their scans arrived within that deadline; a scan still on its way after it
  is recorded as missing for that tick and discarded as old on the next. A degraded vehicle drains its original sensor and reads the replacement, as
  before.

Tests (`carla-bridge/tests/test_frame_collection.py`), run against the old logic first:

| Test | Before the fix |
|---|---|
| `test_a_later_frame_is_not_accepted_for_the_current_tick` | failed (frame 11 returned for 10) |
| `test_a_later_frame_is_kept_for_its_own_tick` | failed |
| `test_one_missing_scan_does_not_delay_the_other_vehicles` | failed (2.00 s against a 0.3 s deadline) |
| `test_two_missing_scans_still_cost_one_deadline` | failed (4.01 s against 0.2 s) |
| `test_older_frames_are_discarded_and_the_exact_frame_is_returned` | passed (guards existing behaviour) |
| `test_a_degraded_vehicle_reads_its_last_source` | passed (guards existing behaviour) |

Mutation check: without the put-back of a later scan, `test_a_later_frame_is_kept_for_its_own_tick` fails.

Suite at `c0c4de6`'s code (before the test bounds were loosened): Python 3.12 venv with `requirements-test.txt`, protobuf modules generated as in CI,
`python -m pytest -q -ra -m "not integration"` → 1198 passed, 2 skipped, 9 deselected,
481 subtests passed.

### Live rehearsal with the fix

Files: [live-2026-12-03-frame-review/](live-2026-12-03-frame-review/) (ground truth,
manifest, summary, the three observation streams and the checker output per run). macOS,
CARLA 0.9.15 under Wine, Town10HD_Opt. Tested revision: the runner image was built from
the working tree on `0b39967` plus the uncommitted fix, committed unchanged as `c0c4de6`
(`carla-bridge/src/` is identical; only the two timing bounds in the new test file were
loosened before the commit, so slow CI runners do not flake).
Synthetic generation-1 sessions, fresh `RUNNER_STATE` per run.

**Run A: obstruction injected and cleared on vehicle-002 over HTTP**

```sh
SESSIONS_FILE="$PWD/tests/fixtures/v2/integration/synthetic-sessions.json" RUNNER_STATE=<fresh dir> \
  CONTROL=1 DRIVE=1 DURATION_SECONDS=80 SPECTATOR=auto sh carla-bridge/run-fleet.sh <out>
# 22 s after the provider came up, then 30 s later:
curl -X POST http://127.0.0.1:8192/api/v1/scenarios/actions -H 'Content-Type: application/json' \
  -d '{"vehicleId":"vehicle-002","action":"INJECT_SCENARIO","scenario":"LIDAR_OBSTRUCTION","actionId":"reh-inject-1","traceId":"reh-frame-fix-inject-1"}'
curl -X POST http://127.0.0.1:8192/api/v1/scenarios/actions -H 'Content-Type: application/json' \
  -d '{"vehicleId":"vehicle-002","action":"CLEAR_SCENARIO","scenario":"LIDAR_OBSTRUCTION","actionId":"reh-clear-1","traceId":"reh-frame-fix-clear-1"}'
python evidence/v2/emmanuel/carla-scenarios/check_scenario_run.py <out>
```

- Replies: inject `active: true`, clear `active: false`.
- vehicle-002: INJECTED frame 585, TAKEOVER 593, BRAKING 635, STOPPED 636 at 3.97 m
  measured / 3.72 m geometric, CLEARED 886; 50 m ahead in the first frames after the clear.
- **Other vehicles unaffected:** vehicle-001 and vehicle-003 each 799 observations, 0
  unavailable, 0 readings at or below 5 m (minimum 16.0 m and 11.3 m).
- 799/799 observations per vehicle, 0 missing, 0 stale; publisher replay 799/799 ×3; max
  wall lag 0.579 s; cleanup 6/6, no errors.

**Run B: sensor fault on vehicle-001 from the timeline**

```sh
SESSIONS_FILE="$PWD/tests/fixtures/v2/integration/synthetic-sessions.json" RUNNER_STATE=<fresh dir> \
  DRIVE=1 DURATION_SECONDS=45 SCENARIO=degrade-vehicle-001.json sh carla-bridge/run-fleet.sh <out>
```

- vehicle-001: DEGRADE_STARTED frame 3090, DEGRADE_ENDED 3190; 100 frames with the
  sensor unavailable, then valid readings again.
- **Other vehicles unaffected:** vehicle-002 and vehicle-003 each 449 observations, 0
  unavailable, 0 readings at or below 5 m.
- 449/449 per vehicle, 0 missing; publisher replay 449/449 ×3; max wall lag 0.046 s;
  cleanup 6/6, no errors.

Limits: neither run produced a missing or late scan, so the shared deadline and the
later-frame path are shown by the unit tests, not live. Each case ran once; Velocitas,
MQTT and Ditto were not in the loop (source and publisher-replay boundary only).
