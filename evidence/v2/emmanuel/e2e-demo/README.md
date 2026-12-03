# V2 end-to-end demo branch (2026-12-01)

**Branch `emmanuel/integration/v2-e2e-demo` adds a local demo layer on top of #76,
#80, #81 and #82.** Merge plan (2026-12-02): those PRs merge first, in the order
#76 → #80 → #81 → #82; this branch is then updated from main so it adds only the demo
layer. Everything it adds is labelled **demo-only**: the `v2-e2e-*` scripts, the
gateway, and the CARLA view/fault routes and dashboard buttons (hidden unless the demo
config enables them; not in any contract). Changes in Ankit's and Bayan's areas are
listed below for their review; nothing here is merged without it.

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
| Ankit | Dashboard (demo branch only): **View vehicle** button and a **CARLA demo faults** group (Inject/Clear sensor fault, Pause/Resume source) (`frontend/js/carla-view.js`, `config.js` `CARLA_DEMO_URL`, `index.html`, `fleet-dashboard.js`; test `frontend/tests/carla-view.test.js`). Hidden unless `SDV_CONFIG.CARLA_DEMO_URL` is set, which only the demo's runtime copy does. They call the demo gateway, not the backend, so they are not in Recent actions. | Lets the presenter follow a vehicle and trigger the sensor-failure and source-pause cases live. The V2 action contract has only `LIDAR_OBSTRUCTION`; `LIDAR_SENSOR_FAILURE`/`SOURCE_PAUSE` scenario names are pending Ankit. Proper fix: add them to the action contract and backend. |
| Ankit | Demo only, not a proposal: `v2-e2e-up.sh` forwards every 2nd CARLA line to the adapter (5 Hz, `DEMO_SEND_EVERY=2`), plus every line whose LiDAR is unavailable. V2-C2 nominal is 10 Hz (0.1 s); this demo is **not** C2 10 Hz evidence. | At 3 × 10 Hz the ingress fell behind within about 1.5 minutes. |
| Bayan | Demo only, not a proposal: ingress caps `SDV_V2_MAX_OBSERVATIONS=4000`, `SDV_V2_MAX_METADATA_BYTES=921600` (900 KiB). Contract candidates (PENDING): 4,096 IDs, `_ingress` ≤ 400 KiB, full Thing ≤ 768 KiB; `v2-integration-environment.md` short run: 2,400 slots / 300 KiB. | Longer demo sessions. Twins measured here reached only 177 KB; reading back a twin near 1 MiB was **not** verified. |
| Ankit (#73) | Demo only, not a proposal: runtime Ditto override (not the committed `ditto.override.yaml`): things/gateway/things-search 1.5 GiB, MongoDB/policies/connectivity 1 GiB, `LIMITS_THINGS_MAX_SIZE=1m` (equal to the 1 MiB read limit, no headroom). | At 512 MiB the JVMs sat at their limits and the 100 kB Thing limit ended a session after about 3.5 minutes. |
| Infrastructure | `integration/v2/setup-secrets.sh` run with a `realpath -m` shim on macOS. | BSD `realpath` has no `-m`. |

## Demo-only additions (do not port)

- **View vehicle:** each CARLA provider port accepts `POST /api/v1/view` (202). This
  endpoint is in no contract (the provider contract has only
  `POST /api/v1/scenarios/actions`), so it stays on this branch unless it gets a
  contract entry and Ankit's review. The runner points the window camera
  (`SPECTATOR=auto`) at that vehicle on the next tick, with no world, ground-truth or
  action-record change. Requests carrying a browser `Origin` are refused (403); the
  gateway forwards `POST /carla/view/vehicle-00N` server-side with the same-origin,
  JSON and size checks. Tests: `carla-bridge/tests/test_scenario_control.py`,
  `test_scenario_provider_http.py`, `tests/test_v2_e2e_gateway.py`,
  `frontend/tests/carla-view.test.js`. Live check 2026-12-01 about 15:27 UTC (working
  tree on `1d22579` with these changes, before the Origin check was added): the
  dashboard button showed "CARLA camera following vehicle-003", and all three providers
  answered 202 through the gateway. The CARLA window itself was **not** captured: under
  Wine it is not visible to screen capture from this session.

- **Dashboard faults:** each CARLA provider port accepts `POST /api/v1/fault` with
  `{"fault": "SENSOR_FAILURE"|"SOURCE_PAUSE", "action": "INJECT"|"CLEAR"}` (202; 400 for
  anything else; 403 with a browser `Origin`). The runner turns it into the existing
  timeline actions (`DEGRADE_START/END`, `DROPOUT_START/END`) applied before the next
  tick, recorded in ground truth with `trigger: "DASHBOARD"` only after the verified
  tick. The gateway forwards `POST /carla/fault/vehicle-00N`. Not in any contract.
  Live check 2026-12-01 15:42–15:44 UTC (uncommitted tree on `1d22579`), all from the
  dashboard in the in-app browser:
  - vehicle-001 **Inject sensor fault**: within 3 s CRITICAL, `LIDAR_SENSOR_FAILURE`,
    LiDAR unavailable; ground truth `DEGRADE_STARTED` trigger `DASHBOARD` frame 901;
    speed 0.00 m/s. **Clear**: HEALTHY with no faults within about 10 s; speed 8.4 m/s.
  - vehicle-003 **Pause source**: AVAILABLE → STALE after about 5 s of source age.
    **Resume**: AVAILABLE again within 2 s. During the pause the twin's `sourceSilent`
    stayed `false` (contract: silence > 0.5 s sets `sourceSilent=true` through a status
    revision). **Reported for Bayan, not investigated.**
  - The other two vehicles stayed AVAILABLE/HEALTHY throughout.
  - After the live check, from review: dashboard faults now queue behind steps already
    waiting (first in, first out; `queue_due`), and a repeated pause or a resume while
    not paused is recorded as `NOOP` instead of a change. Covered by tests only.

## Emmanuel's changes made here (port to the open PRs)

- `run-fleet.sh`: the sessions-file mount is quoted inside the expansion; a path with
  spaces (`Application Support`) broke `docker run` ("invalid reference format"). Fix for #76.
- `fleet_runner.py`: `WARMUP_TICKS` 10 → 50 and warm-up scans dropped before the UTC
  anchor, so autopilot/Traffic Manager start-up does not delay source time.
- `ScenarioWorld`: a sensor fault (`DEGRADE_START`) stops the car; recovery lets it drive
  on (test `test_a_sensor_fault_stops_the_car_and_recovery_lets_it_drive_on`).


## Ingress save timing (measured 2026-12-01 15:09–15:21 UTC)

Question: is the slowdown in the C5 ingress itself or in Ditto? A measurement-only
[`ingress-timing-sitecustomize.py`](ingress-timing-sitecustomize.py) (kept here; run as
`sitecustomize.py` by putting its directory first on the ingress's `PYTHONPATH` with
`DEMO_PROFILE_OUT=<file>`; no repository code changed) wrapped
`C5HealthStore.persist_health`, `record_observation` and `DittoWriter._http` in the
ingress process, which was restarted with it 25 s into the session (producer
outboxes resent anything unacknowledged). Demo settings (see the owner table above): 5 Hz per vehicle,
15 saves/s needed in total, so each vehicle's worker has a 200 ms budget per save.
Tested at `1d22579` plus the uncommitted `v2-e2e-up.sh`/`v2-e2e-down.sh` changes
(5 Hz forwarding, Ditto memory override). No dashboard user during the run. 8,085 saves were timed, with no 412 retries.

| IDs in twin | Save total (median ms) | HTTP to Ditto | Python | GET Thing | GET properties | PUT properties | Twin size |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0–199 | 51 | 48 | 2.9 | 13 | 15 | 17 | 10 KB |
| 1,000–1,199 | 59 | 48 | 11.8 | 13 | 16 | 16 | 78 KB |
| 1,800–1,999 | 110 | 96 | 12.6 | 26 | 34 | 32 | 135 KB |
| 2,400–2,599 | 164 | 141 | 21.6 | 39 | 52 | 45 | 177 KB |
| about 3,400 | 270 | 238 | — | — | — | — | — |

- **About 85% of each save is waiting on Ditto; 10–15% is Python** (ledger check, encode).
  `record_observation` itself stays near 1 ms.
- **Each save moves the whole twin three times:** a GET of the full Thing (identity
  check), a GET of the v2 properties (for the ETag and ledger), and the PUT. All three
  grow with the ID list, about 72 bytes per ID, as the contract's capacity section predicts.
- The ingress kept up at 15 saves/s until about 2,800 IDs (about 9.5 minutes); past
  that a save exceeds 200 ms and the twins fall behind. Ditto `things` CPU rose from
  about 30% to 128% over the run.
- Earlier sessions fell behind at about 4 minutes (about 1,200 IDs, where this run's
  saves took about 65 ms), while the dashboard was in use. Polling the fleet and
  vehicle-state APIs every 1.5 s for 45 s here made no clear difference. That earlier
  gap is **not explained**.
- Ideas for Bayan to judge, not tried: check the Thing identity once per process
  instead of on every save, and/or keep the last written properties and ETag (the
  ingress is the only writer) and reread only after a 412. Either would remove one or
  two of the three full-twin transfers per save. The contract requires one
  ETag-protected update per observation and a full re-check after 412. Whether a
  cached state satisfies "check ... under the same ETag before writing" needs Bayan's
  and Ankit's agreement. The growth per save stays linear either way, so session
  rollover is still needed for long runs.

## Tested revision and commands

- Live runs at the working tree that became `0ca8bd0` (branch `emmanuel/integration/v2-e2e-demo`),
  macOS, Docker Desktop, CARLA 0.9.15 (Wine), Town10HD_Opt.
- 2026-12-01 runs (session window, ingress timing, View vehicle): working tree on
  `1d22579` with the uncommitted changes that were committed next as one commit (its
  SHA is the commit that adds this line). The Origin check on the view route, the
  invalid-frame forwarding and the `DEMO_SEND_EVERY` 1–2 limit were added after the
  live runs and are covered by tests only.
- `bash scripts/v2-e2e-up.sh` → exit 0, about 65–78 s; dashboard driven in the in-app
  browser at http://localhost:3000; `bash scripts/v2-e2e-down.sh` → exit 0, nothing left running.
- Availability watch: `curl http://127.0.0.1:8082/api/v2/fleet` every 15 s for 2 min.
- Earlier failing runs (ingress queue freeze, TLS corruption, start-up order, V2 actions
  disabled, missing token) are described above; their logs were per-session under
  `.local-run/v2/` and are not retained.

## Limits

- 2026-12-01 (configuration of `0ca8bd0`, 10 Hz, default Ditto): **about 3 minutes per
  session**: each twin reached Ditto's 100 kB Thing limit after ~1,900 observations at
  10 Hz (413 `things:thing.toolarge`), as the initial C5 scope states.
- **Update 2026-12-01, usable window about 3.5 minutes per session (measured 06:03–06:12 UTC):**
  each twin stores every accepted observation ID of its session (C5 layout), so every
  Ditto write gets larger. With the demo settings (5 Hz forwarding via
  `DEMO_SEND_EVERY=2`; Ditto things/gateway/search 1.5 GiB, MongoDB/policies/connectivity
  1 GiB, 1 MB Thing limit) all three twins were AVAILABLE at about 0.3 s age from about
  1 minute to about 3.5 minutes after start. Inject and clear worked on all three
  vehicles in that window. From about 4 minutes the age grew steadily to STALE, then
  UNAVAILABLE at about 6.5 minutes, while CARLA's own output stayed at 0.1–0.5 s
  lag. The default 100 kB limit and 512 MiB JVMs gave about 1.5 minutes. More memory
  only delays the slowdown: the cost is the growing Thing, which the contract already
  lists as blocked pending session lifetime and Thing budgets. Re-running
  `v2-e2e-up.sh` starts a fresh session.
- One inject returned 503 `PROVIDER_UNAVAILABLE` (backend log, 06:01:21 UTC) and never
  reached the CARLA provider; a retry and later actions succeeded. Cause not found.
- The existing scenario-action route on the CARLA providers (#81) does not check
  Origin or Content-Type, and no provider response sends `X-SDV-Mock` (V2-C7). The ports
  are published on 127.0.0.1 only. Not changed here.
- Session IDs are local demo IDs, not authorized ones; TLS certificates are generated
  per session and kept outside Git.
- Sensor failure and source pause are triggerable only through the demo-only CARLA
  buttons (see "Dashboard faults"), not as tracked backend actions: the scenario names
  are pending Ankit's contract decision.
- The dashboard's **Restart app** button has no lifecycle executor in this demo
  (`v2-e2e-up.sh` configures only scenario providers and results), so it is expected
  to fail (reported by review, not tried live). The V1 pages linked from the dashboard
  (vehicle, diagnostics, performance) call `/api/v1/*` and were not checked here.

Full suite on this branch: 1155 passed, 2 skipped (at `0ca8bd0`). After the 2026-12-01
changes: `python -m pytest -q` (project venv, repo root) → 1161 passed, 2 skipped,
then 1162 passed, 2 skipped with the Origin test; after the dashboard faults 1171 passed, 2 skipped; after the review fixes below 1173 passed, 2 skipped; `cd frontend && npm test` → 15 passed.

## Updated from main: new dashboard pages, live check (2026-12-03)

- `43ddf51` merges main (V2 Vehicles/Diagnostics/Performance pages #84–#86, Beam #87/#89,
  rollover #88, #76 final). `7b3f3ad` recreates three demo changes lost uncommitted on a
  branch switch (Ditto search off, readiness by Thing ID, 2 s gateway read cache). The
  launcher now configures every dashboard page, not only `index.html`.
- Live, 13:41–13:43 UTC (V1 Ditto containers also running on the host):
  - Fleet: three vehicles AVAILABLE/HEALTHY; demo View vehicle and CARLA fault buttons present.
  - Vehicles: live CARLA values with provenance (speed 21.1 km/h, front LiDAR 49 m, demo session).
  - Diagnostics: inject on vehicle-001 and vehicle-003 ACCEPTED (then cleared, 202).
    **Inject on vehicle-002 failed twice**: the CARLA provider reported the action FAILED
    (`GET /actions/<id>`), so the backend answered 503 `PROVIDER_UNAVAILABLE` and the page
    showed "Diagnostic service or executor unavailable". The car was where the road
    obstruction could not be placed (it needs ≥ 12 m of straight lane ahead; that is the
    only FAILED path for a fresh inject). This likely also explains the one-off 503 of
    2026-12-01. The backend maps every provider 5xx to "unavailable", which hides the
    reason (Ankit's area; reported, not changed). Workaround while presenting: inject on a
    car on a straight road, or retry after it has moved.
  - Performance: V2 cards and Beam show "Pending" (no live summary configured); MVP/V1
    history shown.
- Tests at `43ddf51`: Python 1187 passed, 2 skipped (Beam/uprotocol modules ignored
  locally); frontend 22 passed.

## 2026-12-03: main with supporting telemetry (#95), stale backend jar

- Merged `origin/main` (`61c7947`, includes #95 supporting telemetry and #92) into this
  branch as `8295de1`. Tests: Python 3.12 venv with `requirements-test.txt` and
  `analytics/beam/requirements-test.txt`, `python -m pytest -q -m "not integration"` →
  1279 passed, 2 skipped; `npm test` in `frontend/` → 22 passed.
- **Finding:** after the merge the Vehicles page still showed Unknown for battery, coolant
  and tyre. `v2-e2e-up.sh` built the backend jar only when it was missing, so it served
  the jar from 30 Nov, built before #95. The API reply had no supporting telemetry.
- **Fix** (`scripts/v2-e2e-up.sh`): rebuild when the jar is missing or anything under
  `backend/src` or `backend/pom.xml` is newer; stop with an error if the build fails.
  Limit: file times are a heuristic (a jar built on another branch can look current);
  `rm -r backend/target` forces a rebuild.
- **Live result** after `v2-e2e-down.sh --keep-carla` and `v2-e2e-up.sh` (exit 0, backend
  rebuilt): vehicle-001 on the Vehicles page showed speed 29 km/h and front LiDAR 50 m
  (provenance CARLA), battery 66 %, coolant temperature 87 °C, front-left tyre 224 kPa
  and coolant pressure 194 kPa (provenance Synthetic). The supporting values are the
  synthetic companion from `scripts/v2_dev/observation_publisher.py`, not CARLA data.
