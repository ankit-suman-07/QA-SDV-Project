# Isolated V2 integration runtime

See the [owner handoff and session rules](../../docs/v2-integration-environment.md).
These Linux shell examples assume Docker Compose with `!override` support,
OpenSSL and Python. Use a unique project prefix and unused loopback ports.
Keep the runtime outside Git and preserve it across process restarts.

## Bring up the private boundaries

From this checkout's root:

```sh
export V2_PROJECT=qa-sdv-c5-first-run
export V2_RUNTIME="$HOME/.local/share/qa-sdv-c5-first-run"
export V2_UID="$(id -u)" V2_GID="$(id -g)"
export V2_MQTT_PORT=18884 V2_DITTO_PORT=18084
sh integration/v2/setup-secrets.sh

# Use a clean upstream Ditto 3.8.4 checkout, pinned to the revision below.
export DITTO_SOURCE=/absolute/path/to/ditto-source
git -C "$DITTO_SOURCE" rev-parse HEAD
# Expected: 5dbb05e6294e5ac0103506102baff9eab755d180
export DITTO_VERSION=3.8.4
mqtt_stack() {
  docker compose -p "$V2_PROJECT-mqtt" -f integration/v2/mqtt.compose.yaml "$@"
}
ditto_stack() {
  docker compose -p "$V2_PROJECT-ditto" \
    -f "$DITTO_SOURCE/deployment/docker/docker-compose.yml" \
    -f integration/v2/ditto.override.yaml "$@"
}
mqtt_stack config --quiet
ditto_stack config --quiet
mqtt_stack up -d
ditto_stack up -d
```

Check service readiness before provisioning. The override dedicates a Mongo
volume and publishes only Ditto nginx on loopback. It replaces sample nginx
credentials with locally generated ones. Loopback Ditto HTTP is for local use.
Run clients on the integration host or use an approved secure tunnel for any
cross-host access. The MQTT listener verifies TLS with the runtime server
certificate as the local trust anchor. Never distribute the private key.

```sh
SDV_DITTO_PASSWORD="$(cat "$V2_RUNTIME/secrets/c5-ditto")" \
  python integration/v2/prepare.py provision-ditto --port "$V2_DITTO_PORT"
```

Provisioning requires all six resources to be absent, creates with
`If-None-Match: *` and checks readback. An interrupted run can leave a partial
private deployment. Inspect and reconcile it or create a new isolated project.
The three Things must begin without V2 features. C5 initializes V2 on its
first accepted observation and writes later snapshots with properties ETags.
The separate backend identity is read-only for the individual Things. Point
backend `SDV_V1_DITTO_BASE_URL` at `http://127.0.0.1:$V2_DITTO_PORT`,
set `SDV_V1_DITTO_USERNAME=c5-backend`, and load `SDV_V1_DITTO_PASSWORD`
from the matching runtime secret file.
For a live fleet materializer, separately provision a dedicated fleet writer
and its fleet Thing, or exercise the derived fleet API using read-only Ditto
access and keep materialization outside this initial check.

## Launch the roles

1. Before CARLA launch, Ankit records approval with Bayan and Emmanuel for one
   distinct, unused generation-1 session ID per vehicle. Save the approved bare
   vehicle-keyed map as `$V2_RUNTIME/sessions.json`, using the shape in the
   [synthetic fixture](../../tests/fixtures/v2/integration/synthetic-sessions.json).
   The intended run requires the merged per-vehicle CARLA runner and consumer
   support. Transfer the approved sessions file and approval reference to Emmanuel
   and Bayan over the team's private channel. Keep staged or synthetic identities
   out of the live launch.

2. Emmanuel starts the runner on the CARLA host with CARLA/client 0.9.15 and
   Town10HD_Opt, a fresh dedicated `RUNNER_STATE`, synchronized UTC, and the
   approved file as `SESSIONS_FILE`. Arrange one runner for that world. Use
   `DURATION_SECONDS=0` and `CONTROL=1` for the live acceptance window. Leave
   `SESSION_ID` and `SESSION_GENERATION` unset. Preserve run artifacts and
   state. Send Ankit the emitted manifest and the location of the three JSONL
   streams. For separate hosts, arrange the approved tunnel first.

   ```sh
   SESSIONS_FILE="$APPROVED_SESSIONS" RUNNER_STATE="$FRESH_RUNNER_STATE" \
     CONTROL=1 DURATION_SECONDS=0 sh carla-bridge/run-fleet.sh "$CARLA_RUN"
   ```

   Ankit verifies all three emitted session IDs and generations against the
   approved file before starting publication. Generate a separate comparison
   file with the existing #73 command:

   ```sh
   python integration/v2/prepare.py manifest "$CARLA_MANIFEST" \
     "$V2_RUNTIME/sessions.observed.json" --approval-reference "$RUN_APPROVAL"
   python -c 'import json,sys; a,b=(json.load(open(p)) for p in sys.argv[1:]); sys.exit(a != b)' \
     "$V2_RUNTIME/sessions.json" "$V2_RUNTIME/sessions.observed.json"
   ```

   Stop and reconcile any mismatch with Emmanuel before publishing. The
   launcher receives the approved file.

3. Bayan sets the following in each #68 role terminal. Use the launcher
   commands in [the C5 acceptance guide](../../docs/v2-c5-acceptance.md).

   | Variable | Value |
   |---|---|
   | `PYTHONPATH` | `velocitas-app/app/src` relative to the verified integration checkout |
   | `SDV_V2_ACCEPTANCE`, `SDV_V2_APPROVAL_REFERENCE`, `SDV_V2_SESSIONS_FILE` | `1`, recorded reference, and `$V2_RUNTIME/sessions.json` |
   | `SDV_MQTT_HOST`, `SDV_MQTT_PORT`, `SDV_MQTT_TLS_CA` | `127.0.0.1`, `$V2_MQTT_PORT`, `$V2_RUNTIME/mqtt/server.crt` |
   | `SDV_MQTT_CLIENT_ID`, `SDV_MQTT_USERNAME`, `SDV_MQTT_PASSWORD` | Stable role ID, `c5-ingress` or `producer-vehicle-00N`, password loaded from the matching local file |
   | `SDV_DITTO_BASE_URL`, `SDV_DITTO_USERNAME`, `SDV_DITTO_PASSWORD` | Ingress only. `http://127.0.0.1:$V2_DITTO_PORT`, `c5-ditto`, matching local password |
   | `SDV_V2_MAX_OBSERVATIONS`, `SDV_V2_MAX_METADATA_BYTES` | Ingress only. Candidate settings `2400`, `307200` |
   | `SDV_V2_VEHICLE_ID`, `SDV_V2_OUTBOX` | Producer only. Matching ID and `$V2_RUNTIME/outboxes/vehicle-00N.sqlite3` |

4. Ankit maps an adapter copy of the CARLA manifest to three distinct real
   KUKSA `broker`/`brokerPort` endpoints. Suggested local host ports are
   55556, 55557, 55558 for vehicles 001, 002, 003 respectively. Keep the
   original CARLA identity, time anchors and observations. After all producer
   subscriptions are ready, start one adapter per vehicle at the live edge
   of its JSONL stream to avoid replaying stale startup frames.

   ```sh
   vehicle=vehicle-001
   export SDV_MQTT_PASSWORD="$(cat "$V2_RUNTIME/secrets/adapter-$vehicle")"
   tail -n 0 -f "$CARLA_RUN/$vehicle.jsonl" |
     python -m scripts.v2_dev.observation_publisher --vehicle "$vehicle" \
       --manifest "$ADAPTER_MANIFEST" --state-dir "$V2_RUNTIME/publisher-state" \
       --mqtt-host 127.0.0.1 --mqtt-port "$V2_MQTT_PORT" \
       --mqtt-ca "$V2_RUNTIME/mqtt/server.crt" --mqtt-user "adapter-$vehicle"
   ```

   For authenticated KUKSA, also set the vehicle's `SDV_KUKSA_TOKEN` and use
   `--kuksa-ca`. The adapter publishes only after confirmed KUKSA writes.
   Do not run another adapter, Velocitas publisher or ingress for these
   same identities. Load passwords without shell tracing or command-line
   password flags. The broker ACL allows ingress the existing V1 read
   subscription and grants no identity a V1 publish route.

## Endpoint and credential handoff

| Vehicle | KUKSA endpoint on integration host | Backend POST and result base |
|---|---|---|
| vehicle-001 | `127.0.0.1:55556` | `http://127.0.0.1:8191` |
| vehicle-002 | `127.0.0.1:55557` | `http://127.0.0.1:8192` |
| vehicle-003 | `127.0.0.1:55558` | `http://127.0.0.1:8193` |

Confirm these ports are available. Use the same scenario base for
`sdv.v2.actions.scenario-providers[vehicle-00N]` and
`sdv.v2.actions.results[vehicle-00N]`. Supply an external Spring configuration
file through `SPRING_CONFIG_ADDITIONAL_LOCATION` and configure the V2 action
journal and token through the backend's local configuration. On separate
hosts, forward the three scenario ports over the approved tunnel, keeping the
listeners on loopback. These are scenario endpoints. Managed restart uses
its lifecycle executor.

Ankit runs the existing `setup-secrets.sh` on the integration host after the
runtime path and ports are agreed. Use loopback MQTT at `127.0.0.1:18884` with
`$V2_RUNTIME/mqtt/server.crt` as the trust anchor, and Ditto at
`127.0.0.1:18084`. Give Bayan the MQTT trust certificate, the three
`producer-vehicle-00N` credentials, and the `c5-ingress` and `c5-ditto`
credentials through the approved secret channel. Keep the adapter and backend
credentials with Ankit. Where KUKSA requires authentication, confirm the
per-vehicle tokens and trust anchor before launch. Emmanuel needs the sessions
map, approval reference, output path, and port/tunnel agreement. Keep all
private keys and credentials in the runtime outside Git.

Bayan provisions a fresh outbox for each approved vehicle, starts ingress and
the three producer roles with their own identities, and confirms subscriptions
before Ankit starts the adapters. Preserve the outboxes across process
restarts. Confirm fresh Ditto Things, available endpoints, recorded approval,
both compatible revisions, and owner availability before starting the run.

## Three-minute window

Measure actual cadence, queue lag, ledger and full Thing bytes. Inject and
clear a targeted obstruction, observe retained fault then two seconds of
continuous valid recovery, and pause a source to exercise the independent
status revision. Compare each source event, saved fingerprint, receipt, ACK
timing, Ditto snapshots and backend readback. Include one controlled
producer/ingress restart with unchanged retry bytes. Separate source truth
from downstream observations and confirm isolation on both unaffected twins.
Check the current #68/#71/#72 review findings before attempting acceptance.

Stop the producers, adapter followers and CARLA runner you started. Use
`mqtt_stack down` and `ditto_stack down` only with this project's prefix.
Keep the named volume and runtime state. Evidence may contain sanitized
commands, timestamps, image versions, IDs, statuses and measurements.
Keep credentials, certificates' private keys and runtime outboxes local.

For component verification before starting the application clients, run
`python integration/v2/verify.py mqtt "$V2_RUNTIME" --port "$V2_MQTT_PORT"`
with Paho 2.x and
`python integration/v2/verify.py ditto "$V2_RUNTIME" --port "$V2_DITTO_PORT"`
after provisioning. The Ditto probe uses a disposable feature and requires
the three fresh Things. See the
[recorded component results](../../evidence/v2/ankit/integration-environment/README.md).
