# Per-vehicle authorized sessions in the CARLA runner (2026-11-29)

Ankit's decision for the initial C5 run: one shared integration manifest with
distinct authorized generation-1 session IDs per vehicle, following the #73
`sessions.json` schema; dropout is the controlled source pause; scenario
providers on 8191–8193 for vehicle-001..003.

Baseline: `main` at `b0ae363`. Branch `emmanuel/feature/v2-carla-per-vehicle-sessions`.

## Change

- `SESSIONS_FILE` takes the #73 schema (`{"vehicle-00N": {"sessionId",
  "sessionGeneration": 1}}`, or wrapped under `"sessions"` like the synthetic
  fixture). Validated before CARLA is contacted, with the rules of
  `integration/v2/prepare.py` plus distinct IDs. Exclusive with `SESSION_ID`.
- Each vehicle claims its own session in `session-state-vehicle-00N.json`; all
  three are checked before any is written, so a used state directory refuses the
  run. `RUNNER_STATE` selects a fresh, dedicated state directory.
  *Superseded (second review, 2026-11-29): the three claims are one atomic record,
  `session-state-vehicles.json`; then (2026-12-02) all claims take one claim file per
  state directory. See the review sections below.*
- Each manifest vehicle row carries `sessionId` and `sessionGeneration`.
  The top-level session is written only when all vehicles share one.
  Observations, ground truth and the summary use the vehicle's own session.
- `check_scenario_run.py` gives the publisher each vehicle's view of the manifest
  (its row session at the top level).

## Consumers that need a matching change (Ankit's code, not changed here)

- `integration/v2/prepare.py` `sessions_from_carla` reads the top-level session.
- `scripts/v2_dev/observation_mapping.py` checks the event session against the
  manifest top level.

With per-vehicle sessions both fail on the missing top-level key instead of
applying one session to all three vehicles.

**Resolved 2026-11-30 by #77** (`20c238a` on `main`): `prepare.py` and
`observation_mapping.py` read each vehicle's session from its row. Replaying the live
per-vehicle run through #77's consumer with the original manifest accepted
299/299/249 with each vehicle's own session, and `prepare.py manifest` produced the
correct per-vehicle `sessions.json` (see "Review fixes" below).

## Checks

- Tests: `test_per_vehicle_sessions.py` (sessions file rules incl. the synthetic
  fixture, manifest rows, observations, per-vehicle claims and refusal on used
  state) and two runner tests in `test_fleet_runner_ownership.py` (invalid file
  and `SESSIONS_FILE` + `SESSION_ID` both refused before CARLA). Failed before the
  change. Full suite: 1090 passed, 2 skipped
  (`python -m pytest -q -ra -m "not integration"`; needs `ditto/requirements-mqtt.txt`).
- Live, Town10, parked, local test IDs `local-test-001..003` (not authorized
  IDs), fresh `RUNNER_STATE`, `SCENARIO=dropout-vehicle-003.json`, 30 s:
  - Manifest: no top-level session; rows carry `local-test-00N`, generation 1.
  - Observations: every line carries its own vehicle's session.
  - Counts: 299 / 299 / 249 observations; vehicle-003 dropped 50 frames
    (frames 2577–2627, 5.1 s gap) while vehicle-001 and 002 continued.
  - Publisher check: 299/299, 299/299, 249/249. Max wall lag 0.835 s.
  - Cleanup 6/6, no errors.
- Reuse: a second run with the same sessions on the used state directory exited 1
  ("approved generation 1 does not exceed persisted generation 1; use a fresh
  runner state directory").
  *Superseded message: the current code refuses a used directory before CARLA with
  "runner state directory already used (…); use a fresh RUNNER_STATE for an approved
  generation-1 run" (`ensure_fresh_state`).*
- First attempt failed in Docker (`apply layer error … parent snapshot does not
  exist`) right after a Docker Desktop restart; the rebuilt image ran normally.

## Review fixes (2026-11-29)

- A used runner state directory (any `session-state*.json`, including legacy
  `session-state.json`) is refused right after the sessions file is read, before
  CARLA is contacted, so before any world mutation or warmup:
  `test_used_state_directory_is_refused_before_carla` (legacy and per-vehicle).
- `check_scenario_run.py` now passes the original manifest, unmodified, to the
  publisher (`replay()`; `adapter_view` removed):
  `test_replay_passes_the_original_per_vehicle_manifest`. A per-vehicle run replays
  end to end once #77's consumer is on main.
- Full suite: 1093 passed, 2 skipped. Not re-run live.

## Second review: ownership, freshness recheck, atomic claims (2026-11-29)

- **Ownership independent of `RUNNER_STATE`:** owner files live in `OWNER_DIR`
  (`carla-bridge/owners/`, mounted at `/owners`, fixed per host).
  `test_ownership_does_not_depend_on_the_runner_state_directory`.
- **Freshness rechecked after ownership:** the state directory is checked again
  once the world is owned, before any CARLA change.
  `test_freshness_is_rechecked_after_ownership_before_carla_changes` (state
  appears while connecting; refused, world untouched, ownership released).
- **Atomic claims:** the three claims are one record in
  `session-state-vehicles.json`, written to a temporary file, fsynced and renamed
  under the state lock; a failed write removes the temporary file.
  `test_a_write_failing_partway_commits_no_claim` (partial write then `OSError`:
  no state left, a later claim succeeds).
- **Legacy summary fields:** a shared-session run's `summary.json` again carries
  top-level `sessionId` and `sessionGeneration`, alongside `sessions`.
  `test_summary_keeps_legacy_session_fields_for_a_shared_session`.
- All six new or updated regressions failed before the change. Full suite: 1097
  passed, 2 skipped.
- **Live, Town10:** runner A (per-vehicle sessions, state `sA`) ran 20 s: 199
  observations per vehicle, cleanup 6/6, one `session-state-vehicles.json`.
  Runner B started 15 s later with a different state directory (`sB`) and the
  other host alias: refused with `RunnerBusy`, exit 1, nothing written to `sB`.
  `carla-bridge/owners/` was empty after both.

## Third review: host-level ownership across checkouts (2026-11-30)

World ownership was in `carla-bridge/owners/` inside the checkout, so two clones or
worktrees on one machine each had their own directory. `run-fleet.sh` now uses one
per-user directory outside every checkout: `~/Library/Application Support/qa-sdv-carla/owners`
on macOS, `${XDG_STATE_HOME:-~/.local/state}/qa-sdv-carla/owners` elsewhere,
`CARLA_OWNER_DIR` to override.

- `test_owner_dir.py`: two copies of `run-fleet.sh` in different checkouts resolve the
  same directory outside both; the override is honoured. Failed before the change.
  Full suite: 1099 passed, 2 skipped.
- Live, Town10, at `1d5b559`: checkout A (this repo) started a run and held
  `world-15208796148622428407.owner`. Checkout B (a separate git worktree of the same
  commit), using the other host alias `192.168.65.254` so the per-alias container-name
  guard does not apply, was refused: `RunnerBusy: another fleet runner owns CARLA world
  15208796148622428407`, exit 1. A finished (cleanup 6/6); the owner directory was empty
  afterwards.
- A first attempt used a worktree of the previous commit (still the in-checkout
  directory): B then passed the owner check and was stopped only by the fleet-actor guard.
  That confirmed the original finding; the repeat above is at the fixed commit.

## Fourth review: sessions file path with spaces (2026-12-02)

- Finding: `run-fleet.sh` built the sessions mount as one unquoted string, so a
  `SESSIONS_FILE` under a path with spaces (macOS `~/Library/Application Support`) was
  split by the shell and `docker run` failed with "invalid reference format". Found in
  the local end-to-end demo run on 2026-12-01.
- Fix: the source path is kept in `SESSIONS_SRC` and passed as
  `${SESSIONS_SRC:+-v "${SESSIONS_SRC}:/sessions.json:ro"}`, one argument.
- Regression test: `carla-bridge/tests/test_run_fleet_sessions_mount.py` runs the
  script against a stub `docker` with a sessions file under `Application Support/` and
  checks the mount arrives as a single `-v` argument. It failed before the fix (the
  path was split) and passes after.
- Suite in a fresh worktree of this branch:
  `python -m pytest -q --ignore=uprotocol --ignore=tests/test_uprotocol_transport.py`
  → 1101 passed, 2 skipped (the three ignored modules need generated protobuf files that
  CI builds; unrelated to this change).

## Fifth review: one directory lock, no mixed session modes (2026-12-02)

- Finding (Ankit): the legacy `claim_session` and the per-vehicle
  `claim_vehicle_sessions` each locked their own file (`session-state.json.lock`,
  `session-state-vehicles.json.lock`), so the two could run at once in one state
  directory; and a legacy claim did not check for per-vehicle state, so one directory
  could be used in both modes.
- Fix: both claims take one directory-level lock, `session-state.lock`. A legacy claim
  refuses a directory holding `session-state-vehicles.json`; a per-vehicle claim already
  refused any existing session state (`ensure_fresh_state`), now under the same lock.
- Tests (`test_per_vehicle_sessions.py`): `test_legacy_and_per_vehicle_claims_share_one_directory_lock`
  and `test_a_legacy_claim_on_per_vehicle_state_is_refused` failed before the change;
  `test_a_per_vehicle_claim_on_legacy_state_is_refused` passed before and guards the
  other direction. `test_claim_waits_while_another_claim_holds_the_state_lock` now
  holds the directory lock.
- Suite in a fresh worktree of this branch, same command as above: 1104 passed,
  2 skipped.

## Sixth review (whole-PR): claim lock across containers, early refusal (2026-12-02)

- Finding (whole-PR review): the shared claim lock from the fifth review used
  `flock`, which this module itself notes is not shared between containers on macOS
  (the reason `world_lock` uses O_EXCL). Two runners on one host sharing a state
  directory (for example on two CARLA ports) could still claim at the same time.
- Fix: the claim lock is a claim file, `session-claim.lock`, created with O_EXCL and
  removed when the claim ends (also on refusal or error). A waiting claim retries every
  50 ms up to `CLAIM_TIMEOUT_SECONDS` = 15 s, then stops with `ClaimBusy` naming the file
  (a stale file is never deleted automatically). The new name means lock files left
  by the earlier `flock` design (`*.lock` opened for append) cannot block anything.
- A legacy `SESSION_ID` run on a directory holding per-vehicle sessions is now refused
  before CARLA is contacted (`ensure_not_per_vehicle` in `main()`), not after the fleet
  has spawned; `claim_session` still checks it under the claim file.
- Stale comments fixed: `run-fleet.sh` and `session_state.py` now name the host-level
  owner directory for world ownership.
- Tests: `test_a_held_claim_file_times_out_with_its_name`,
  `test_a_legacy_run_on_per_vehicle_state_is_refused_before_carla` and the two waiting
  tests (now holding the claim file) failed before; `test_a_refused_claim_releases_the_claim_file`
  guards cleanup. `test_used_state_directory_is_refused_before_carla` now uses the
  current file name `session-state-vehicles.json` (it named the obsolete per-vehicle file).
  The 8-process `test_concurrent_claims_never_share_a_generation` passes with the claim file.
- Tested revision: the commit that adds this section (parent `11401b3`), fresh worktree
  of this branch, macOS, project venv (Python 3.12):
  `python -m pytest -q -ra -m "not integration" --ignore=uprotocol --ignore=tests/test_uprotocol_transport.py`
  → 1107 passed, 2 skipped, 9 deselected, 481 subtests passed. The three ignored modules import protobuf code that CI
  generates; CI runs the full command once this commit is pushed. Cross-container
  behaviour was not run live; it rests on O_EXCL being atomic on the bind mount, as
  for the world owner file.
