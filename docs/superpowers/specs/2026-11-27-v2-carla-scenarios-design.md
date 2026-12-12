# V2 CARLA controlled scenarios: design

**Owner:** Emmanuel · **Date:** 2026-11-27 · **Status:** draft for approval
**Task:** V2 "Controlled scenarios and independent ground truth"
(`docs/13-FINAL-phase-v2-tasks-and-acceptance.md`), contracts V2-C2, V2-C4, V2-C6.
**Builds on:** the fleet runner, PR #71 (`carla-bridge/`). This branch is stacked
on it until it merges.

## Intent

The demo: someone clicks **Inject obstruction** for one vehicle on the dashboard,
and the real CARLA car's front LiDAR starts seeing an obstacle a few metres ahead.
That car's twin goes CRITICAL while the other two stay healthy. **Clear** removes
the obstacle, and the twin recovers once the 2 s recovery window passes. Everything
CARLA changes is written to a ground-truth log, separate from the observations, so
the evidence shows what was done and when, independently of what the health logic
decided.

## Goals

- A live, per-vehicle scenario provider that Ankit's existing backend can dispatch
  `INJECT_SCENARIO` / `CLEAR_SCENARIO` (`LIDAR_OBSTRUCTION`) to without code changes.
- A real CARLA obstruction on the selected vehicle only.
- Scripted **dropout** and **degradation** on a timeline, because the backend has
  no action for them.
- A frame-exact ground-truth log for every injection and restoration.
- Restore and rerun without restarting the fleet.
- Recorded scenario runs saved as replay inputs for Bayan and Ankit.

## Non-goals

- No change to Ankit's backend, frontend or publisher, or to Bayan's Velocitas or
  Ditto code. Pointing the backend at this provider is startup configuration only.
- No health decision in `carla-bridge`. The provider never reports a health state.
- No `RESTART_APP`. That goes to the lifecycle executor, never to a CARLA provider
  (V2-C6). The provider rejects it.
- No live trigger for dropout or degradation. They are timeline-only.

## Anti-goals (failure even if it "works")

- An injection that changes the observation numbers directly instead of changing
  the CARLA world. The LiDAR has to see a real object.
- Reporting `SUCCEEDED` for a clear and calling that recovery. Recovery is only
  what the observations later show (V2-C6).
- One vehicle's scenario changing another vehicle's readings.
- Fabricated healthy data during a dropout. Silence stays silence.

## Constraints

- The backend's provider call (`HttpSimulatorControlAdapter`):
  - POST `{base}/api/v1/scenarios/actions` with
    `{vehicleId, action, scenario, actionId, traceId}`.
  - It needs a 2xx reply within 2 s that echoes `vehicleId`, `action`, `scenario`,
    `actionId` and `traceId`, with a boolean `active` that is `true` for inject
    and `false` for clear.
  - 4xx means rejected; 5xx means unavailable; 504 means timeout.
- The backend's result poll (`HttpActionExecution.result`):
  - GET `{resultsBase}/actions/{actionId}` returns
    `{vehicleId, actionId, traceId, status, executionStartedAt}`, where `status` is
    `EXECUTING`, `SUCCEEDED` or `FAILED`.
  - A correlation mismatch is a conflict, and an outage leaves the action
    unresolved.
  - Execution budget: 10 s for inject and clear.
- Configuration is `sdv.v2.actions.scenario-providers[vehicle-00N]` and
  `sdv.v2.actions.results[vehicle-00N]`. Both must be loopback `http` or `https`.
- CARLA 0.9.15 runs as the Windows build under Wine, with the Python API only and
  synchronous 0.1 s ticks owned by the runner.
- The thresholds (≤5 m CRITICAL, ≤10 m WARNING) are decided downstream, never here.

## Approaches considered

- **A. Provider inside the fleet runner (chosen).** The runner serves three small
  HTTP endpoints, one port per vehicle. Each request is queued and applied by the
  main loop between two ticks, so every change has an exact frame and time. The
  cost is that the runner becomes a long-lived service with a web server.
- **B. Separate provider with its own CARLA client.** The runner stays untouched,
  but two clients share one synchronous world, so changes land on whichever tick
  comes next. The ground truth would be accurate only to about a tick, and the demo
  would have one more process. Rejected for the timing and the extra process.
- **C. Reuse V1's fake distance-ladder provider.** Rejected because it never
  touches CARLA.

## Design

### Run modes

`run-fleet.sh` keeps its current behaviour.
- `DURATION_SECONDS=0` runs until Ctrl-C, which is the demo mode.
- `CONTROL=1` starts the provider endpoints.
- `SCENARIO=<file>` loads a timeline.
- Cleanup on exit also removes any obstruction props this run spawned.

### Provider endpoints (one per vehicle)

- The default ports are 8191, 8192 and 8193 for vehicle-001..003, published to host
  loopback only. Each port serves exactly one vehicle.
- `POST /api/v1/scenarios/actions`:
  - The request is validated and queued to the main loop. The HTTP thread waits
    until the loop has applied it, then replies 200 with the echo and `active`.
  - If it isn't applied within 1.5 s, the reply is 504, leaving margin inside the
    backend's 2 s.
  - Invalid shape: 400. Wrong vehicle for this port: 409 (V1 behaviour).
  - Unknown action, unknown scenario or `RESTART_APP`: 422.
  - Repeating the same `actionId` with an identical payload returns the original
    reply without applying it again. The same `actionId` with a different payload
    is 409.
  - Inject while already active, or clear while inactive, is idempotent: 200 with
    the current state, and the ground truth records a no-op.
- `GET /actions/{actionId}`:
  - Returns `{vehicleId, actionId, traceId, status, executionStartedAt}`.
  - `status` is `SUCCEEDED` once the change has been applied: the prop is spawned
    and confirmed present in the world, or destroyed and confirmed gone.
  - It is `FAILED` if the spawn or destroy failed. An unknown ID is 404.
  - `executionStartedAt` is the wall-clock UTC when the main loop started applying
    the change, not the simulation-mapped time. The backend rejects a success whose
    start is before its `requestedAt` or after its own current time. The runner and
    backend share the host clock (the Docker Desktop VM syncs to it). The ground
    truth stores both times.
  - Checked in `V2ActionTracker`: the backend polls `results[...]` for every
    action, scenario actions included, and enforces that window.
- Request bodies are capped at 64 KiB and the endpoints have no authentication.
  They are loopback mocks, like V1 (V2-C7).

### Obstruction

> **Superseded 2026-11-30** (road obstruction, PR #81): the obstruction is a fixed
> `static.prop.trafficwarning` placed in the lane ahead, which the car approaches,
> slows for and stops before; see `evidence/v2/emmanuel/carla-scenarios/README.md`
> ("Road obstruction") and its review sections. The attached-prop design below is kept
> as the original record.

- Inject spawns a static prop as a child of the target vehicle, about 3 m beyond
  the sensor along +x, centred in y and at sensor height. The nearest in-region
  point should be about 3 m (CRITICAL).
- The prop moves with the car, so the obstruction holds while it drives.
- Clear destroys the prop.
- The expected distance is calculated from the attachment geometry and the prop's
  bounding box, not read from the LiDAR. That is the "independent" part of the
  ground truth.
- The obstruction must hold while the cars drive, as they will in the demo. The
  pass criterion for the evidence:
  - while injected, the observed distance is within ±0.5 m of the geometric
    expectation on every frame
  - after clear on open road, it's back above 10 m (50 m when nothing is ahead)
- **Risk to check first:** whether the ray-cast LiDAR detects a prop attached to
  the same parent vehicle. The first implementation step is a live check. If it
  can't, the fallback is a prop placed in the world and moved to the car's front
  transform on every tick. The same interface and ground truth apply either way.

### Timeline scenarios (dropout, degradation)

A JSON file lists steps as `{atSeconds, vehicleId, action}`, where `atSeconds` is
simulation seconds since the run origin.
- **`DROPOUT_START` / `DROPOUT_END`:** the vehicle's LiDAR callback stays attached
  but its frames are discarded. The vehicle gets no observations, so the source
  goes silent (gap over 0.5 s), as V2-C2 requires. The run log records
  `NO_SENSOR_DATA`.
- **`DEGRADE_START` / `DEGRADE_END`:** the same sensor actor is turned to point at
  the sky (`set_transform` relative to the car, pitch +90°), and turned back on
  `END`. Its scans are empty, so the extraction produces `INVALID_FRAME`, and the
  observation is `sensorAvailable=false` with a null distance (CRITICAL sensor
  failure).
  - The empty scans are real CARLA output, not fabricated, and the sensor ID never
    changes.
  - Fallback, if a re-aimed sensor still returns points: swap the sensor for one
    pointing at the sky, and record both sensor IDs in the ground truth. The
    publisher doesn't key on `sensorId`, so the swap is safe for it.
- `INJECT_OBSTRUCTION` / `CLEAR_OBSTRUCTION` may also appear in a timeline for
  repeatable recorded runs. In that case there is no `actionId`.

### Ground truth

`ground-truth.jsonl` in the run folder holds one line per applied change. It is
written by the main loop, never derived from observations, and line-flushed. Each
line has:

- `vehicleId`, `actorId`, `sensorId`, `propActorId` (when there is one)
- `scenario` and `event` (`INJECTED`, `CLEARED`, `DROPOUT_STARTED`, `DEGRADE_STARTED`, …, or `NOOP`)
- `trigger`: `ACTION` with `actionId`/`traceId`, or `TIMELINE`
- `frame`, `simulationSeconds` and `sourceTimestamp`, mapped with the manifest's
  clock mapping so it lines up with the observations
- `expected`: for example `{"distanceMeters": 3.0, "sensorAvailable": true}`, or
  `{"observations": "none"}` for a dropout. Expected source behaviour, not health.

### Replay inputs

A recorded scenario run is copied, unchanged, to
`tests/fixtures/v2/carla-scenarios/<name>/`, labelled `CARLA`. It contains the
manifest, `vehicle-00N.jsonl` and `ground-truth.jsonl`, plus a README with the exact
command, code SHA and CARLA settings. Proposed set:
- obstruction inject then clear on vehicle-002
- dropout on vehicle-003
- degradation on vehicle-001

### Demo wiring

The README gives the command lines:
- start the runner with `CONTROL=1`
- start Ankit's backend with the six configuration values pointing at
  `http://127.0.0.1:819N`
- start one publisher per vehicle following its JSONL

No repository configuration owned by others is edited.

## Testing

- Test-first and CARLA-free, as in `carla-bridge/tests`, for:
  - request validation and the exact acknowledgement shape the backend checks
  - idempotency and conflicts, and wrong-vehicle and `RESTART_APP` rejection
  - the queue and wait (applied → 200; not applied in time → 504)
  - result-status transitions
  - timeline parsing and ordering
  - ground-truth line contents and the clock mapping
  - dropout discarding frames without creating observations
  - expected-distance geometry
- A contract round trip: the acknowledgement JSON is checked against the same
  field rules as `HttpSimulatorControlAdapter`. That is done in Python by
  mirroring those rules, not by running his code.
- Live CARLA, recorded under `evidence/v2/emmanuel/carla-scenarios/`:
  - inject and clear by HTTP on vehicle-002 while all three drive, with the
    observations showing about 3 m on vehicle-002 only
  - one dropout run and one degradation run
  - each replayed through the actual `Publisher`

## Calls made in review (Emmanuel to check)

- `executionStartedAt` is the wall-clock UTC at apply time, because the backend
  checks it against its own clock.
- Degradation re-aims the same sensor. A sensor swap is used only if that fails.
- The obstruction tolerance is ±0.5 m, and it must work while the cars drive.
- This is built stacked on PR #71. If #71 changes in review, this branch is rebased.
  The provider and the timeline live in their own modules, and the runner loop only
  gains a hook that applies queued changes before each tick, to keep the coupling
  small.

## Left to the builder

The prop blueprint (any static prop around 1 m wide that the LiDAR hits), the
internal module split, the HTTP server library (standard library preferred, no new
dependencies), and the exact fixture names.
