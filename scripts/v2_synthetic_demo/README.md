# CARLA-free V2 demonstration

From the repository root on a prepared Linux host:

```sh
export SDV_DEMO_PYTHON=/absolute/path/to/demo-venv/bin/python
bash scripts/v2-synthetic-demo.sh up
# Open http://localhost:3000/
bash scripts/v2-synthetic-demo.sh down
```

Startup builds Spring from the current checkout and provisions a fresh isolated
V2 session. It runs the scripted verification before reporting readiness, so
Diagnostics already contains the inject/clear history and Performance &
Testing has a Beam summary from this run. Fleet and Vehicles read the same
Spring API through the loopback gateway. All six telemetry fields are synthetic.
The demonstration writes to real KUKSA brokers, uses the Velocitas V2 producer's
observation companion, and persists through the real TLS MQTT and C5/Ditto path.

## Prepared runtime

- Linux with Docker and Compose supporting `!override`, Bash, `flock`,
  `realpath`, `curl`, OpenSSL, and Git. Docker must be usable by the invoking user.
- A Ditto 3.8.4 upstream checkout and Java 21. Defaults look in
  `$HOME/.local/share/qa-sdv-v1/runtime/{ditto-source,jdk21}`. Override with
  `DITTO_SOURCE` and `JAVA_HOME`. The launcher uses the repository Maven wrapper.
- Populate the demo environment from `ditto/requirements-mqtt.txt`, the existing
  `kuksa-client==0.5.1` pin, and the Beam dependencies described in
  [the Beam guide](../../analytics/beam/README.md). The rehearsal used CPython
  3.12, Apache Beam DirectRunner, and jsonschema in a host venv.
- Loopback ports 3000, 8086, 18086, 18886, 8194–8196, and 55601–55603 must be free.
  Runtime state defaults to `${XDG_STATE_HOME:-$HOME/.local/state}/qa-sdv-synthetic-demo`.
  Use `SDV_DEMO_STATE` consistently with up, mode, and down to choose a different
  absolute location outside Git.

For native reads, set either or both of these variables before `up`:

```sh
export SDV_DEMO_RPC_IMAGE=sdv-vehicle-health-rpc:840ccc3
export SDV_DEMO_SOVD_HANDOFF=/absolute/path/to/verified/extracted-handoff
```

The RPC image must already be built locally. For OpenSOVD, prepare the CDA and
ECU images with the tags in the [Compose definition](../../integration/v2/opensovd/compose.yaml),
verify the handoff archive and extract it outside Git. OpenSOVD uses loopback
ports 20001 and 20100–20105. The verifier queries vehicle-002 through both
configured native services before and during its obstruction. The Diagnostics
page exposes the same reads for each vehicle.

## Run the scenarios again

Use Diagnostics to inject and clear LiDAR obstruction on the selected vehicle.
For sensor failure or dropout, change the chosen source from a terminal:

```sh
bash scripts/v2-synthetic-demo.sh mode vehicle-002 failed
bash scripts/v2-synthetic-demo.sh mode vehicle-002 healthy
bash scripts/v2-synthetic-demo.sh mode vehicle-003 dropout
bash scripts/v2-synthetic-demo.sh mode vehicle-003 healthy
```

Wait for the intended state between commands. Check recovery in the dashboard
after fresh observations resume. During dropout, silence precedes STALE.
The provider uses independent synthetic profiles at 4 Hz and reuses the
existing standard-library scenario HTTP interface. Its source processes
require no simulator runtime.

Shutdown tracks Linux process start identity and owned Compose projects, and
retains failed-stop records for retry. It preserves the private runtime
directory and Ditto volume. Run `down` and then `up` for a fresh demo session.
The bounded C5 ledger still grows with incoming observations. This launcher
does not automate long-running session rollover. Use a fresh session before a
scheduled presentation.

Kanto requires the separate [V2 pilot prerequisites](../../velocitas-app/kanto/V2-PILOT-PREFLIGHT.md)
and an actual V2 lifecycle executor. The local synthetic profiles alone do
not satisfy the CARLA-backed Kanto acceptance criterion. Verification artifacts
and runtime limits are recorded in [the rehearsal evidence](../../evidence/v2/ankit/synthetic-demo/README.md).
