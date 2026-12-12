# carla-bridge: CARLA fleet and front-LiDAR observations (V2)

Emmanuel's V2 source side: three CARLA vehicles with front LiDAR, extraction
per [V2-C3](../docs/v2-interface-contracts.md#v2-c3-front-lidar-extraction) and
observation envelopes per V2-C2. Health is decided downstream by Velocitas,
never here. Publication to KUKSA/MQTT is Ankit's
`scripts.v2_dev.observation_publisher`, which reads the JSONL files written here.

| File | Role | Needs CARLA |
|---|---|---|
| `src/front_lidar.py` | Raw `sensor.lidar.ray_cast` bytes → nearest front distance, availability, reason | no |
| `src/carla_observation.py` | V2-C2 envelope and compact JSON line | no |
| `src/run_manifest.py` | Session manifest: vehicle ↔ actor/sensor IDs, clock origins, settings | no |
| `src/vehicle_stream.py` | Per-vehicle sequencing, missing/stale frames, real-time pacing | no |
| `src/session_state.py` | Persisted, increasing session generation; UTC origin never rolls back | no |
| `src/line_sink.py` | Line-flushed JSONL so a publisher can follow a live run | no |
| `src/scenario_control.py` | Per-vehicle inject/clear requests, idempotency, results, apply queue | no |
| `src/scenario_provider.py` | Scenario provider HTTP endpoints (standard library) | no |
| `src/scenario_timeline.py` | Scripted dropout/degradation/obstruction timelines | no |
| `src/ground_truth.py` | Independent ground-truth records and expected distance | no |
| `src/fleet_runner.py` | CARLA layer: spawn, LiDAR, synchronous 10 Hz loop, cleanup | yes |

## Run

Prerequisites: CARLA 0.9.15 listening on port 2000 with `Town10HD_Opt` loaded
(the [V2-C3 review](../docs/findings/2026-11-18-v2-c3-extraction-review.md)
found road false-obstacles on hilly maps), and Docker. The CARLA Python client
only exists for x86_64, so it runs in a `linux/amd64` container.

```bash
DURATION_SECONDS=30 DRIVE=1 sh carla-bridge/run-fleet.sh
```

| Variable | Default | Meaning |
|---|---|---|
| `DURATION_SECONDS` | 30 | simulated seconds to record |
| `DRIVE` | 0 | 1 = Traffic Manager autopilot, 0 = parked |
| `SPAWN_POINTS` | 1,88,105 | map spawn-point indices for vehicle-001..003; the defaults each have >= 45 m of straight lane ahead (room for the road obstruction) and are >= 142 m apart (no vehicle in another's LiDAR region). Runs before 2026-11-30 used 1,2,3 |
| `SEED` | 7 | Traffic Manager seed |
| `EXPECT_MAP` | Town10HD_Opt | refuses to run on another map |
| `BROKER_ENDPOINTS` | unset (`kuksa-00N:55555`) | KUKSA `host:port` for vehicle-001,002,003, written into the manifest for the publisher, e.g. `127.0.0.1:55556,127.0.0.1:55557,127.0.0.1:55558` (acceptance runbook ports) |
| `CONTROL` | 0 | 1 = serve the scenario provider on 127.0.0.1:8191–8193 |
| `SCENARIO` | unset | timeline file in `carla-bridge/scenarios/` |
| `SESSION_ID` + `SESSION_GENERATION` | unset | an externally approved session (e.g. generation 1 for the initial C5 integration); both or neither; the generation must exceed any persisted one |
| `SESSIONS_FILE` | unset | distinct authorized generation-1 sessions per vehicle in the #73 `sessions.json` schema (`{"vehicle-00N": {"sessionId", "sessionGeneration": 1}}`, optionally under `"sessions"`); validated before CARLA is touched; exclusive with `SESSION_ID` |
| `SPECTATOR` | unset | `vehicle-00N`: CARLA's window camera follows that vehicle every tick; `auto`: it follows whichever vehicle last received an inject or clear (vehicle-001 until then), so selecting a vehicle on the dashboard and injecting shows that vehicle, so the run and injected obstructions are visible. Uses the runner's own client; do not connect other clients to watch (a second client has hung CARLA under Wine) |
| `RUNNER_STATE` | `carla-bridge/state` | runner state directory; use a fresh, dedicated one for an approved generation-1 run |

Output goes to `carla-bridge/runs/<UTC time>/` (git-ignored):
`manifest.json`, `vehicle-00N.jsonl` (publisher input), `run-log.jsonl`
(per-frame reason codes) and `summary.json` (counts, lag, cleanup).

Session state lives in `carla-bridge/state/session-state.json` (git-ignored).
With `SESSIONS_FILE`, the three per-vehicle claims are one atomic commit to
`session-state-vehicles.json` (temporary file, fsync, rename): all or none. A
state directory holding any session state is refused before CARLA is contacted,
and again after world ownership is taken, before any world change. World
ownership is host-level: `~/Library/Application Support/qa-sdv-carla/owners` on macOS,
`${XDG_STATE_HOME:-~/.local/state}/qa-sdv-carla/owners` elsewhere (`CARLA_OWNER_DIR`
overrides it). It is outside every checkout, so two clones or worktrees on one machine
compete for the same owner file, and it is not in `RUNNER_STATE`,
so runners with different state directories still exclude each other. Each manifest vehicle row carries its
`sessionId` and `sessionGeneration`; the top-level session is written only when
all vehicles share one, so a consumer reading only the top level fails instead
of applying one vehicle's session to all three.
Claims are made under an exclusive lock, so concurrent runs never share a
generation. Only one runner may use a CARLA world at a time. The runner creates
`world-<episode>.owner` in that directory exclusively (O_EXCL), keyed on the episode ID the CARLA
server reports, so two host names for one server compete for the same file. It is
taken before any world change and released on every exit path, including startup
and cleanup failures; `docker stop` (SIGTERM) also runs cleanup. A run killed with
SIGKILL leaves the file behind, and the next runner's error names it; if no runner
is active, delete that `world-<episode>.owner` from the host-level directory above. The runner
also refuses a world that already has vehicles named `vehicle-001..003`, and
`run-fleet.sh` keeps its per-host container name as a second, same-alias guard.
Session claims in a state directory take `session-claim.lock` there (created with
O_EXCL, removed when the claim ends). A run killed with SIGKILL during its claim can
leave it; the next claim waits 15 s and then stops with `ClaimBusy` naming the file.
If no runner is claiming a session, delete that file.
Each run claims the next generation there before writing anything, so a
restarted run is generation 2, 3, … as V2-C2 requires. Do not delete it to
"reset": consumers reject a generation they have already passed. If it is
unreadable the run stops instead of starting again at 1.

To publish a live run, follow each vehicle file (lines are flushed as written):

```bash
tail -n +1 -f carla-bridge/runs/<run>/vehicle-001.jsonl | python -m scripts.v2_dev.observation_publisher \
    --vehicle vehicle-001 --manifest carla-bridge/runs/<run>/manifest.json --state-dir <state-dir>
```

## Scenarios (V2 controlled scenarios)

Design: [docs/superpowers/specs/2026-11-27-v2-carla-scenarios-design.md](../docs/superpowers/specs/2026-11-27-v2-carla-scenarios-design.md).

| Scenario | Trigger | What CARLA does | Expected source behaviour |
|---|---|---|---|
| Obstruction | dashboard action or timeline | places `static.prop.trafficwarning` in the target's lane, up to 30 m ahead on straight road; the car approaches, slows and stops about 4 m before it (an untrusted reading stops it at once) | distance falls from about 30 m to about 4 m |
| Dropout | timeline | frames for that vehicle are discarded | no observations (source silent) |
| Degradation | timeline | a temporary 1 m-range LiDAR replaces the vehicle's input and the car stops; on recovery it is handed back in its own mode (cruising with `DRIVE=1`, parked otherwise), or stays with the runner if obstructed | `sensorAvailable=false`, distance null |

Every applied change is one line in `ground-truth.jsonl` (vehicle, actor, sensor and
prop IDs, trigger and action/trace IDs, first affected frame, simulation and mapped
source time, wall time, expected source values). Scenario changes (INJECTED, CLEARED,
DEGRADE_*, DROPOUT_*) are never derived from observations. The vehicle-reaction lines
(TAKEOVER, BRAKING, STOPPED, SENSOR_UNTRUSTED, SENSOR_RESTORED) record what the runner
did with the car's own LiDAR reading: `readingFrame` and `readingStatus` name that
reading, `stateFrame` the world state the gap and speed come from, and `frame` the
confirmed frame the command executed on. Whether these belong in the ground truth or a
separate vehicle-control log is an open question for Ankit. When a sensor fault gives the runner control of
an obstructed car (or an obstruction is injected on a car with a failed sensor), no
TAKEOVER line is written: DEGRADE_STARTED (`stopCommanded`) records that step. CLEARED and
DEGRADE_ENDED record `handedBackTo` (`cruise`, `parked`, or null while the car is held).

**Live demo** (inject from the dashboard):

```bash
CONTROL=1 DRIVE=1 DURATION_SECONDS=0 sh carla-bridge/run-fleet.sh
```

Then start Ankit's backend with these properties (configuration only, no code change):

```
sdv.v2.actions.scenario-providers[vehicle-001]=http://127.0.0.1:8191
sdv.v2.actions.scenario-providers[vehicle-002]=http://127.0.0.1:8192
sdv.v2.actions.scenario-providers[vehicle-003]=http://127.0.0.1:8193
sdv.v2.actions.results[vehicle-001]=http://127.0.0.1:8191
sdv.v2.actions.results[vehicle-002]=http://127.0.0.1:8192
sdv.v2.actions.results[vehicle-003]=http://127.0.0.1:8193
```

and one publisher per vehicle following its JSONL (see Run). Direct test without the backend:

```bash
curl -s -X POST http://127.0.0.1:8192/api/v1/scenarios/actions -H 'Content-Type: application/json' \
  -d '{"vehicleId":"vehicle-002","action":"INJECT_SCENARIO","scenario":"LIDAR_OBSTRUCTION","actionId":"demo-1","traceId":"demo-1"}'
curl -s http://127.0.0.1:8192/actions/demo-1
```

The provider replies only after the change is in the world (`active` reflects it),
or 504 after 1.5 s. Clear reports the injection removed; recovery is only what the
observations show afterwards. `RESTART_APP` is rejected (422).

Recorded scenario runs for replay: [replay/](replay/README.md).
Live verification: [evidence/v2/emmanuel/carla-scenarios](../evidence/v2/emmanuel/carla-scenarios/README.md).

**Timelines:** `SCENARIO=dropout-vehicle-003.json sh carla-bridge/run-fleet.sh` with a
JSON list of `{"atSeconds", "vehicleId", "action"}` in `carla-bridge/scenarios/`;
actions `INJECT_OBSTRUCTION`, `CLEAR_OBSTRUCTION`, `DROPOUT_START`, `DROPOUT_END`,
`DEGRADE_START`, `DEGRADE_END`.

## Behaviour

- Synchronous mode, 0.1 s ticks, LiDAR at 10 Hz rotation: one full scan per observation.
- Sensor at the vehicle's front centre, 1.5 m up, zero rotation; attributes are pinned in `LIDAR_ATTRIBUTES` and recorded in the manifest.
- The manifest's `clock.uncertaintySeconds` is the window in which the simulation origin and the UTC anchor were read. It does not include the host clock's own offset from true UTC.
- Pacing waits before each tick so simulation time never passes the wall clock; source time is always at or before processing time.
- A missing frame yields no observation (logged `NO_SENSOR_DATA`); a repeated or older frame is dropped (`STALE_FRAME`).
- Cleanup destroys only the six actors this run spawned and restores the world settings.

## Tests

```bash
python -m pytest -q carla-bridge/tests
```

58 tests, CARLA-free, including round trips through Ankit's `prepare_observation`.
Live verification: [evidence/v2/emmanuel/carla-fleet-runner](../evidence/v2/emmanuel/carla-fleet-runner/README.md).
