# CARLA controlled scenarios: live verification

**Owner:** Emmanuel · **Date:** 2026-11-28 (UTC) · **Provenance:** live CARLA ·
**Code:** `5e07080` on `emmanuel/feature/v2-carla-scenarios` (stacked on #71) ·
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
