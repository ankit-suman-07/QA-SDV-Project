# Local run scripts: review fixes (2026-12-02)

Branch `emmanuel/feature/local-run-scripts` (#82). Findings (Ankit): start-up and
shutdown must manage only resources created by the current invocation, preserving
existing workloads; the spectator setting depended on #81.

## Changes

- `local-up.sh` records what it started in `.local-run/`:
  - each background process as `pid marker` (`ditto.v1 run`, the backend jar,
    `http.server 3000`, `carla-bridge/run-fleet.sh`);
  - `started-ditto` / `started-edge` only when that Compose project had no running
    containers; an already running project is left as it is (no `up`, apps not
    restarted);
  - `started-carla` only when it opened CARLA;
  - `runner-container` with the one fleet runner it started; it refuses to start a
    fleet when that runner container already exists.
- `local-down.sh` stops a pid only while its command line still contains the marker,
  stops only the recorded runner container, stops a Compose project only if it was
  recorded, closes CARLA only if it was recorded (and no longer kills `wineserver`, so
  other Wine apps survive), and removes each marker after use.
- `CARLA_SPECTATOR` is passed to the runner only when set; the default no longer
  assumes the #80/#81 runner. Documented in `docs/local-setup.md` and `.env.example`.

## Checks

- `tests/test_local_down_ownership.py` (stub docker/pgrep/pkill, script copied to a
  temporary tree): nothing recorded → nothing stopped (other runner containers, Compose
  projects, CARLA untouched); a reused pid running another command is left running;
  recorded resources are stopped, the other runner is not, `wineserver` is not killed,
  markers are removed; `--keep-carla` keeps a CARLA it started. Two of the four failed
  before the change; the other two passed before only because the old script could
  not parse the new pid-file format, so they do not prove the old behaviour wrong.
- Full suite in a fresh worktree:
  `python -m pytest -q --ignore=uprotocol --ignore=tests/test_uprotocol_transport.py`
  → 1081 passed, 2 skipped (ignored modules need generated protobuf files built in CI).
- `bash -n scripts/local-up.sh`: no syntax errors.

## Pre-push review fixes (2026-12-02)

- The runner record was written right after launching `run-fleet.sh`, so a launch
  that failed (another runner took the world, a build error) could still name a
  container this run never created. It is now written only after the scenario
  provider is up, while this launch's process is still running and the container
  exists; otherwise `local-up.sh` stops with an error.
- The runner name was hard-coded for the default world. It is now derived exactly as
  `run-fleet.sh` derives it, so `CARLA_HOST` / `CARLA_PORT` overrides are honoured.
  Test: `tests/test_local_up_runner_name.py` (default, host/port override, a host with
  a space); failed before the change.
- An empty pid file no longer stops `local-up.sh` under `set -e`.
- Markers persist until `local-down.sh` runs: a project or CARLA that an earlier
  `local-up.sh` started is still stopped by the next `local-down.sh`. Pid files in the
  old format (no marker) are removed without stopping anything.
- Suite, same command: 1084 passed, 2 skipped.

## Not checked

- `local-up.sh` was not run live after these changes (no test drives it end to end);
  its new bookkeeping is covered only by reading and by the down-script tests.

## Pre-merge review fixes (2026-12-02)

- **Leftover-owner note checks the right directory.** `local-down.sh` warned about
  files in `carla-bridge/owners/`, but with #76 world owner files live in the
  host-level directory. It now resolves the directory with the same rule as
  `run-fleet.sh` (`CARLA_OWNER_DIR`, else `~/Library/Application Support/qa-sdv-carla/owners`
  on macOS, else XDG state). Correct once #76 is merged (this PR merges after it).
  Test: `test_the_leftover_note_checks_the_host_level_owner_directory`.
- **A failed start is still recorded.** `started-ditto` / `started-edge` were written
  after `docker compose up`; if `up` failed halfway, `set -e` exited first and the
  containers that did start were never stopped by `local-down.sh`. The marker is now
  written just before `up`. Test (stub docker whose `up` fails):
  `tests/test_local_up_markers.py`. `V1_JAVA_HOME` (optional Java 21 home, like
  `V1_PYTHON`/`V1_RUNTIME`) is added and lets the test run without `java_home`.
- Both tests failed before the change.
- Tested revision: the commit that adds this section (parent `ab158e8`), fresh
  worktree, project venv: `python -m pytest -q -ra -m "not integration" --ignore=uprotocol --ignore=tests/test_uprotocol_transport.py`
  → 1086 passed, 2 skipped, 9 deselected, 481 subtests passed. Not run live.

## Updated from main (2026-12-02)

- `main` was merged into this branch (`82da050`) to resolve a `.gitignore` conflict with
  #76 (`carla-bridge/owners/` beside this PR's `.local-run/`; both kept). With #76 on
  `main`, `run-fleet.sh` reads `RUNNER_STATE`/`SESSIONS_FILE` and resolves the host-level
  owner directory that `local-down.sh` now checks.
- Suite on `82da050`: `python -m pytest -q -ra -m "not integration" --ignore=uprotocol --ignore=tests/test_uprotocol_transport.py --ignore-glob='*test_v2_beam*'`
  → 1142 passed, 2 skipped, 9 deselected (the `integration` marker). The Beam test modules from #87 need `jsonschema`, which the
  local venv lacks and CI installs. *Correction:* the merge commit message of `82da050`
  quotes "3 errors"; that run's `--ignore` flags did not exclude the Beam modules, so
  their import errors were counted. The result above is the corrected run.
  The Beam modules were therefore not run locally; the PR's CI run (Python unit tests
  job) is the check that covers them at this revision.
