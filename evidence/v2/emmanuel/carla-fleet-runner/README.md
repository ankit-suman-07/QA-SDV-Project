# CARLA fleet runner: live verification

**Owner:** Emmanuel · **Date:** 2026-11-22 (UTC) · **Provenance:** live CARLA
**Host:** macOS arm64 (MacBook Air), CARLA 0.9.15 Windows build under Wine,
client 0.9.15 in a `linux/amd64` container · **Map:** Town10HD_Opt

Code: `carla-bridge/` on `emmanuel/feature/v2-carla-fleet-runner`.

## Runs

| Run | Mode | Duration | Observations per vehicle | Missing / stale | Cleanup |
|---|---|---|---|---|---|
| live-1 | parked | 20 s | 199 / 199 / 199 | 0 / 0 | 6 owned actors, 0 errors |
| live-2 | autopilot (`DRIVE=1`) | 20 s | 199 / 199 / 199 | 0 / 0 | 6 owned actors, 0 errors |

Files for live-2: [manifest](live-2/manifest.json), [summary](live-2/summary.json),
the first 20 observations per vehicle (`vehicle-00N.sample.jsonl`) and the first
30 run-log lines. Full run output stays local (`carla-bridge/runs/`, git-ignored).

## Checks on every observation

Each vehicle's full JSONL was replayed in order through Ankit's
`scripts.v2_dev.observation_mapping.prepare_observation`, with the previous
envelope as watermark and the observation's processing time as `now`.

| Check | live-1 | live-2 |
|---|---|---|
| Accepted by `prepare_observation` | 597 / 597 | 597 / 597 |
| Simulation-time step | exactly 0.1 s | exactly 0.1 s |
| Processing − source time | −95 to −42 ms ✗ | **+13 to +36 ms** |
| Distances | all 50 m `NO_FRONT_HIT` (open road ahead) | 67–137 readings per vehicle below 50 m, nearest 14.1 m |
| Speed from velocity | 0 km/h | up to 31.1 km/h |

live-1 exposed a pacing bug: the runner slept after each tick, so simulation
time ran up to one tick ahead of the wall clock and source timestamps were
later than processing timestamps. Pacing now waits before each tick; live-2
shows the fix.

## Not covered yet

No obstruction, degradation or dropout scenario and no separate ground truth
(next task). No run longer than 20 s, no Velocitas or MQTT consumer in the
loop, and the 1.5 m mount was not checked against vehicle pitch while braking.

## Generation, streaming and clock uncertainty (2026-11-25)

Code at `916887d` on `emmanuel/feature/v2-carla-fleet-runner-v2` (rebased on `main`
after #66 merged). Two consecutive 20 s autopilot runs on Town10HD_Opt, same host
and CARLA build as above, with a fresh `carla-bridge/state/`.

| Run | Generation | Observations per vehicle | Missing / stale | Clock uncertainty | Max wall lag | Cleanup |
|---|---:|---|---|---:|---:|---|
| live-3 | 1 | 199 / 199 / 199 | 0 / 0 | 0.63 ms | 0.028 s | 6 owned, 0 errors |
| live-4 | 2 | 199 / 199 / 199 | 0 / 0 | 0.90 ms | 0.091 s | 6 owned, 0 errors |

- **Generation:** the runs claimed 1 and then 2 from the persisted state file.
- **Publisher:** for each vehicle, both runs went in order through
  `scripts.v2_dev.observation_publisher.Publisher` with one state database, so the
  session rolled over from generation 1 to 2. The KUKSA and MQTT clients were
  recording stubs, with the clock set to each line's processing time. Result:
  398/398 published per vehicle.
- **Streaming:** during live-4 a reader of `vehicle-001.jsonl` saw 10, 40, 71 and
  101 lines at 3 s intervals, before `summary.json` existed.
- **Clock uncertainty:** the value is the window in which the simulation origin and
  UTC anchor were read. It excludes the host clock's offset from true UTC.

Samples: [live-3](live-3/manifest.json), [live-4](live-4/manifest.json); first 5
observations per vehicle. Not covered: a real KUKSA or MQTT broker, Velocitas in
the loop, and runs longer than 20 s.

## Review fixes: atomic generation, one runner per world (2026-11-29)

Ankit's #71 review asked for atomic generation allocation, one active runner per
CARLA world, and a concurrent-start regression. Code at `608dac1` plus the
`run-fleet.sh` container-name guard.

- **Tests (CARLA-free):**
  - `test_concurrent_claims_never_share_a_generation`: 8 processes claim at
    once. Before the fix, two of them got the same generation.
  - `test_claim_waits_while_another_claim_holds_the_state_lock`.
  - `test_concurrent_runner_starts_on_one_world_admit_exactly_one`.
  - `test_explicit_approved_generation_one_on_fresh_state` and its rejections.
  - `test_fleet_runner_guard.py`: the runner refuses a world that already has
    `vehicle-00N` role names.
- **Live, Town10, parked:**
  - **First attempt** (in-container file lock only): two runs started together,
    and the second got past the lock. File locks aren't shared between containers
    on macOS bind mounts. It applied world settings, failed at spawn, and restored
    async mode in the middle of the first run, whose frames then advanced 6–7 per
    observation. This is the hazard the review describes.
  - **Fix:** `run-fleet.sh` names the container `qa-sdv-carla-runner-<host>-<port>`.
    Docker refuses a second container with that name atomically, before the runner
    touches the world.
  - **Rival started at the same moment:** `docker run` exited 125 (name
    conflict). The surviving run recorded 79 observations at frame step 1.
  - **Rival started 5 s later:** "another fleet runner … is using CARLA", exit 75.
  - **Approved session:** `SESSION_ID=approved-a SESSION_GENERATION=1` on fresh
    state recorded generation 1 with that ID. The next approved generation 2 was
    accepted; repeating generation 1 is rejected by the tests.
- **Unexplained, kept as found:** in one concurrent attempt, the surviving run's
  frames jumped 31–34 per observation (11 observations in 8 s). A repeat of the
  same attempt, and a solo run, were clean (frame step 1). The cause isn't known.

## Second review: world identity and release on failure (2026-11-29)

Ankit's second #71 review: different host aliases for one CARLA world must not
get separate ownership locks; ownership must be released on startup and cleanup
failures; runner-level regressions for both.

- **Change:** ownership is `state/world-<episode>.owner`, created with O_EXCL and
  keyed on the episode ID the CARLA server reports (`world.id`), not the host
  name. It is taken right after `get_world()`, before any world change, and
  released in a `finally` around the whole run. Cleanup steps are chained so the
  world settings are always restored even if actor destruction fails, and
  SIGTERM (`docker stop`) now runs cleanup. The per-host container name stays as
  a second guard for same-alias starts.
- **Tests (`test_fleet_runner_ownership.py`, fake CARLA client, CARLA-free):**
  - `test_a_host_alias_cannot_take_a_world_another_runner_owns`: refused, and the
    world settings were never touched. Failed before the fix (the lock was keyed
    on host:port).
  - `test_ownership_is_released_when_startup_checks_fail` (wrong map).
  - `test_ownership_is_released_and_settings_restored_when_spawn_fails`.
  - `test_ownership_is_released_and_settings_restored_when_cleanup_fails`.
  - `test_session_state.py`: concurrent starts admit exactly one; idempotent
    release; different worlds don't block each other.
  - Full suite: 684 passed, 2 skipped (`python -m pytest -q -ra -m "not integration"`).
- **Live, Town10, parked:**
  - Both aliases report the same episode: `host.docker.internal` and
    `192.168.65.254` → `11821062233501754704`.
  - **Rival via the other alias, 12 s later:** refused with `RunnerBusy … world
    11821062233501754704`, exit 1. The first run: 199 observations per vehicle,
    frame step 1, cleanup 6/6, no errors.
  - **Rival via the other alias, same moment:** one refused (exit 1); the other
    recorded 99 observations per vehicle at frame step 1, cleanup 6/6.
  - **Startup failure (`EXPECT_MAP=Town01`):** stopped with the map error; the
    owner file was gone afterwards. It was also gone after every run above.
- **Limit:** a run killed with SIGKILL (or a crashed Docker daemon) leaves the
  owner file; the next runner refuses and names the file to delete.

## Third review: incomplete owner file (2026-11-29)

If writing the owner metadata fails after the owner file is created, the file is
now removed before the error propagates, so it cannot block later runners.
`test_failed_owner_metadata_write_removes_the_file_so_another_runner_can_own`
(metadata write forced to raise `OSError`) failed before the fix and passes after;
another runner then acquires ownership. Full suite: 685 passed, 2 skipped.
