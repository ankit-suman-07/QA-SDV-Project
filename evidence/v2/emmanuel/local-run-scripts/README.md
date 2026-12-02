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
