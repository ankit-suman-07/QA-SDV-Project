# V2 end-to-end demo branch (2026-12-01)

**Branch `emmanuel/integration/v2-e2e-demo` is a demo/fallback branch. It is not for
merge.** It combines #76, #80, #81 and #82 with the changes below so the full V2 chain
runs locally on macOS. Changes in Ankit's and Bayan's areas are listed for them to adopt
or reject in their own PRs.

## What runs

`scripts/v2-e2e-up.sh` starts, in a fresh isolated session each time:
CARLA fleet (3 vehicles, driving, `SPECTATOR=auto`) → Ankit's `observation_publisher`
adapters → 3 KUKSA 0.7.0 brokers → TLS MQTT (#73 broker, ACL, generated credentials) →
Bayan's C5 producers → C5 ingress → isolated V2 Ditto (#73) → backend V2 API with V2
actions routed to the CARLA providers (8191–8193) → dashboard (V2 view) through a
loopback gateway that adds the action token. `scripts/v2-e2e-down.sh` stops only what it
started (PID command lines checked; only the runner container it started) and closes
CARLA only if the demo opened it (`--close-carla` forces it, `--keep-carla` keeps it).

## Live result (Town10, macOS, synthetic per-vehicle generation-1 session IDs)

- All three vehicles AVAILABLE/HEALTHY on the dashboard, each with its own session,
  live LiDAR from CARLA. With the ingress fix below, 2,621 events persisted over a
  2-minute watch with all three AVAILABLE throughout.
- **Dashboard → Inject obstruction on vehicle-001:** action SUCCEEDED ("executor
  completion recorded"); in CARLA the car approached a sign in its lane and stopped;
  dashboard showed vehicle-001 CRITICAL, `LIDAR_OBSTRUCTION`, LiDAR 4.01 m; vehicle-002
  and vehicle-003 stayed HEALTHY/AVAILABLE.
- **Dashboard → Clear obstruction:** action SUCCEEDED; LiDAR back to 50 m; recovery
  IN_PROGRESS, then HEALTHY, no faults, recovery NONE (C4).
- A driving vehicle can genuinely read WARNING when traffic comes within 10 m.

## Changes outside Emmanuel's area (for review by their owners)

| Owner | Change | Why |
|---|---|---|
| Bayan | `ditto/mqtt_subscriber.py` `run()`: Paho threaded loop (`loop_start`) instead of `loop_forever` on the caller thread; test `test_run_uses_paho_threaded_loop_so_worker_writes_are_queued` (failed before). The existing run test no longer asserts `loop_forever(retry_first_connection=True)`: in Paho 2.1.0 `loop_start` runs that same call on its thread, but no test pins it now. | Workers ack and publish receipts from their own threads. With `loop_forever`, Paho writes those packets directly and concurrently with the network loop, corrupting TLS records ("bad record mac"); the broker drops the ingress and persistence stops. Reproduced in every run before the fix. |
| Bayan | Not changed, reported: when a per-vehicle queue fills, `on_message` blocks the network thread while the worker needs it; demo sets `SDV_MQTT_QUEUE_SIZE=6000`. | Ingress froze under dashboard/backend load with the default 100. |
| Bayan/Ankit | Not changed, reported: status floods during CARLA stalls exhaust the fixed 512 status records (`C5_REPLAY_CAPACITY`). | Producers report source silence whenever CARLA briefly falls behind. |
| Ankit | Not changed, reported: `V2VehicleService` hard-codes stale/unavailable at 5 s/30 s and ignores `sdv.v1.ditto.stale-after`. | Under load CARLA can lag about 5 s, so the dashboard flickers STALE although data flows. |
| Ankit | Backend launched with settings only: V2 Ditto (`c5-backend`), `sdv.v2.actions.enabled=true`, journal, token, scenario providers and results → 8191–8193. No code change. | V2 actions are off by default. |
| Ankit | Dashboard: unchanged source; a runtime copy sets `SDV_CONFIG.V2_API_BASE_URL`; `scripts/v2_e2e_gateway.py` adds the Bearer token for `/api/v2/diagnostics/*` only (tested). | V2 actions need an authorized gateway; the browser must not hold the token. |
| Infrastructure | `integration/v2/setup-secrets.sh` run with a `realpath -m` shim on macOS. | BSD `realpath` has no `-m`. |

## Emmanuel's changes made here (port to the open PRs)

- `run-fleet.sh`: the sessions-file mount is quoted inside the expansion; a path with
  spaces (`Application Support`) broke `docker run` ("invalid reference format"). Fix for #76.
- `fleet_runner.py`: `WARMUP_TICKS` 10 → 50 and warm-up scans dropped before the UTC
  anchor, so autopilot/Traffic Manager start-up does not delay source time.
- `ScenarioWorld`: a sensor fault (`DEGRADE_START`) stops the car; recovery lets it drive
  on (test `test_a_sensor_fault_stops_the_car_and_recovery_lets_it_drive_on`).


## Tested revision and commands

- Live runs at the working tree that became `0ca8bd0` (branch `emmanuel/integration/v2-e2e-demo`),
  macOS, Docker Desktop, CARLA 0.9.15 (Wine), Town10HD_Opt.
- `bash scripts/v2-e2e-up.sh` → exit 0, about 65–78 s; dashboard driven in the in-app
  browser at http://localhost:3000; `bash scripts/v2-e2e-down.sh` → exit 0, nothing left running.
- Availability watch: `curl http://127.0.0.1:8082/api/v2/fleet` every 15 s for 2 min.
- Earlier failing runs (ingress queue freeze, TLS corruption, start-up order, V2 actions
  disabled, missing token) are described above; their logs were per-session under
  `.local-run/v2/` and are not retained.

## Limits

- **About 3 minutes per session:** each twin reaches Ditto's 100 kB Thing limit after
  ~1,900 observations at 10 Hz (413 `things:thing.toolarge`), as the initial C5 scope
  states. Re-running `v2-e2e-up.sh` starts a fresh session.
- Session IDs are local demo IDs, not authorized ones; TLS certificates are generated
  per session and kept outside Git.
- Sensor failure and source pause are not yet triggerable from the dashboard (scenario
  names pending Ankit's contract decision).

Full suite on this branch: 1155 passed, 2 skipped.
