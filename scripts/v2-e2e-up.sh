#!/usr/bin/env bash
# DEMO ONLY: start the full V2 chain locally on macOS for a demo (not an acceptance run)
#   CARLA -> adapter -> KUKSA x3 -> MQTT (TLS) -> Velocitas producers -> C5 ingress
#   -> isolated V2 Ditto -> backend (V2 API + actions routed to CARLA) -> dashboard
#
#   scripts/v2-e2e-up.sh      fresh demo session (~3 minutes of data, see below)
#   scripts/v2-e2e-down.sh    stop it (add --keep-carla to leave CARLA open)
#
# Every start is a NEW isolated session: new generated credentials, a new isolated
# Ditto volume (project qa-sdv-v2-e2e only), new generation-1 session IDs and outboxes.
# Each twin keeps every accepted observation ID of the session, so it grows until the
# ingress cap (SDV_V2_MAX_OBSERVATIONS=4000 here) or Ditto's Thing size limit is hit;
# then writes stop until session rollover exists (contract: a session is bounded).
# DEMO_SEND_EVERY=2 (default) forwards every 2nd CARLA frame (5 Hz, 0.2 s gap, inside
# the 0.5 s silence limit) plus every frame whose LiDAR is unavailable, so explicit
# invalid input is never dropped. Demo only: not V2-C2 10 Hz evidence. 1 = every frame.
# Capacity 4,000 observations is about 13 minutes at 5 Hz, but measured (evidence
# v2/emmanuel/e2e-demo): twins stay current about 3.5 minutes with the dashboard in
# use; without it the ingress falls behind at about 9.5 minutes. Saves grow with the
# twin, so a session ends STALE/UNAVAILABLE before capacity. Re-run for a new session.
# Nothing here touches the V1 deployment, its Ditto volume or its credentials.
set -euo pipefail
set +x

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
BASE="$HOME/Library/Application Support/qa-sdv-v2-e2e"
RUN_DIR="$ROOT/.local-run/v2"
PY="${V1_PYTHON:-$HOME/Library/Application Support/qa-sdv-v1/runtime/venv-3.12/bin/python}"
DITTO_SOURCE="${DITTO_SOURCE:-$HOME/Library/Application Support/qa-sdv-v1/runtime/ditto-source}"
CARLA_APP="${CARLA_APP:-$HOME/Applications/Sikarugir/Carla.app}"
export V2_PROJECT=qa-sdv-v2-e2e V2_MQTT_PORT=18884 V2_DITTO_PORT=18084 DITTO_VERSION=3.8.4
export V2_UID="$(id -u)" V2_GID="$(id -g)"

say() { printf '%s\n' "$*"; }
fail() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
wait_until() {
    local limit=$1 what=$2; shift 2
    for _ in $(seq 1 "$limit"); do "$@" >/dev/null 2>&1 && { say "[ready] $what"; return 0; }; sleep 1; done
    fail "$what not ready after ${limit}s (logs: .local-run/v2/)"
}
start_bg() {  # start_bg <name> <marker> <command...>: pid file holds "pid marker"
    local name=$1 marker=$2; shift 2
    nohup "$@" > "$RUN_DIR/$name.log" 2>&1 &
    echo "$! $marker" > "$RUN_DIR/$name.pid"
    say "[started] $name"
}
mqtt_stack() { docker compose -p "$V2_PROJECT-mqtt" -f integration/v2/mqtt.compose.yaml "$@"; }
ditto_stack() {
    docker compose -p "$V2_PROJECT-ditto" -f "$DITTO_SOURCE/deployment/docker/docker-compose.yml" \
        -f integration/v2/ditto.override.yaml -f "$RUN_DIR/ditto-demo.override.yaml" "$@"
}
write_ditto_override() {
    # DEMO ONLY (runtime file, the committed #73 override is unchanged): at 512 MiB the
    # Ditto things/gateway JVMs sit at their limit and each write is slow, so the
    # ingress falls ~1 minute behind; and the 100 kB Thing limit ends a session after
    # about 3.5 minutes. More memory and a 1 MB limit keep the demo current and longer.
    # MongoDB (256m), policies (512m) and connectivity (768m) also sat at their limits
    # once the twins grew, so writes slowed further after a few minutes.
    cat > "$RUN_DIR/ditto-demo.override.yaml" <<'YAML'
services:
  things:
    deploy: {resources: {limits: {memory: 1536m}}}
    environment: [LIMITS_THINGS_MAX_SIZE=1m]
  gateway:
    deploy: {resources: {limits: {memory: 1536m}}}
    environment: [LIMITS_THINGS_MAX_SIZE=1m]
  things-search:
    # Not started: nothing in this project calls Ditto's search API, and indexing every
    # growing twin on each write competed with the writes for CPU (up to ~165%).
    profiles: [search-disabled]
  mongodb:
    deploy: {resources: {limits: {memory: 1g}}}
  policies:
    deploy: {resources: {limits: {memory: 1g}}}
  connectivity:
    deploy: {resources: {limits: {memory: 1g}}}
YAML
}
secret() { cat "$V2_RUNTIME/secrets/$1"; }
ditto_ok() {  # authenticated read of one Thing by ID: 200, or 404 before provisioning
    # (not GET /api/2/things, which is a search query and search is off in the demo)
    local code
    code=$(printf 'user = "c5-ditto:%s"\n' "$(secret c5-ditto)" |
        curl -s -o /dev/null -w '%{http_code}' --max-time 3 --config - \
            "http://127.0.0.1:$V2_DITTO_PORT/api/2/things/sdv:vehicle-001")
    [ "$code" = 200 ] || [ "$code" = 404 ]
}
carla_world_ok() {
    docker run --rm --platform linux/amd64 --add-host host.docker.internal:host-gateway \
        --entrypoint python3 qa-sdv-carla-client:0.9.15 -c "
import carla; c = carla.Client('host.docker.internal', 2000); c.set_timeout(20)
print(c.get_world().get_map().name)" 2>/dev/null | grep -q Town
}

# --- checks -------------------------------------------------------------------------
[ -x "$PY" ] || fail "missing $PY (docs/local-setup.md section 3)"
[ -f "$DITTO_SOURCE/deployment/docker/docker-compose.yml" ] || fail "missing Ditto source at $DITTO_SOURCE"
[ -d "$CARLA_APP" ] || fail "CARLA not found at $CARLA_APP"
/usr/libexec/java_home -v 21 >/dev/null 2>&1 || fail "Java 21 not found"
export JAVA_HOME="$(/usr/libexec/java_home -v 21)"
"$PY" -c "import rfc8785, paho.mqtt, kuksa_client" 2>/dev/null ||
    fail "install once: uv pip install --python \"$PY\" -r ditto/requirements-mqtt.txt"
if ! docker info >/dev/null 2>&1; then
    say "[starting] Docker Desktop"; open -a Docker; wait_until 120 "Docker" docker info
fi

# --- fresh session ------------------------------------------------------------------
bash "$ROOT/scripts/v2-e2e-down.sh" --keep-carla --quiet || true
mkdir -p "$RUN_DIR" "$BASE"
export V2_RUNTIME="$BASE/runtime-$(date -u +%Y%m%dT%H%M%SZ)"
echo "$V2_RUNTIME" > "$RUN_DIR/runtime"
SHIM="$RUN_DIR/shim"; mkdir -p "$SHIM"   # macOS has no GNU "realpath -m"
printf '#!/bin/sh\n[ "$1" = "-m" ] && shift\npython3 -c "import os,sys; print(os.path.realpath(sys.argv[1]))" "$1"\n' > "$SHIM/realpath"
chmod +x "$SHIM/realpath"
PATH="$SHIM:$PATH" sh integration/v2/setup-secrets.sh >/dev/null 2>&1 || fail "setup-secrets.sh failed"
say "[created] isolated runtime $(basename "$V2_RUNTIME")"

mqtt_stack up -d >/dev/null 2>&1
wait_until 30 "MQTT broker (TLS) on $V2_MQTT_PORT" nc -z 127.0.0.1 "$V2_MQTT_PORT"
write_ditto_override
ditto_stack down -v >/dev/null 2>&1 || true   # isolated demo volume only
ditto_stack up -d >/dev/null 2>&1
wait_until 240 "isolated V2 Ditto on $V2_DITTO_PORT" ditto_ok
SDV_DITTO_PASSWORD="$(secret c5-ditto)" "$PY" integration/v2/prepare.py provision-ditto \
    --port "$V2_DITTO_PORT" >/dev/null || fail "Ditto provisioning failed"
say "[ready] three V2 Things provisioned"

for n in 1 2 3; do
    docker rm -f "$V2_PROJECT-kuksa-00$n" >/dev/null 2>&1 || true
    docker run -d --name "$V2_PROJECT-kuksa-00$n" -p "127.0.0.1:5555$((5 + n)):55555" \
        -v "$ROOT/vehicle-simulator/config/vss-with-autonomous-sensors.json:/config/vss.json:ro" \
        ghcr.io/eclipse-kuksa/kuksa-databroker:0.7.0 --insecure --vss /config/vss.json >/dev/null
done
for p in 55556 55557 55558; do wait_until 30 "KUKSA $p" nc -z 127.0.0.1 "$p"; done

TS=$(date -u +%Y%m%dT%H%M%SZ)
(umask 077; printf '{"vehicle-001": {"sessionId": "e2e-%s-001", "sessionGeneration": 1}, "vehicle-002": {"sessionId": "e2e-%s-002", "sessionGeneration": 1}, "vehicle-003": {"sessionId": "e2e-%s-003", "sessionGeneration": 1}}\n' \
    "$TS" "$TS" "$TS" > "$V2_RUNTIME/sessions.json")
say "[created] generation-1 sessions e2e-$TS-00N"

# --- C5 roles (Bayan's launcher) ----------------------------------------------------
# The ingress queue (default 100 per vehicle) is raised for the demo: when it fills, the
# MQTT network thread blocks on put() while the worker waits on that thread to publish
# its receipt, and the ingress stops (seen with dashboard polling). Reported to Bayan.
export PYTHONPATH=velocitas-app/app/src SDV_V2_ACCEPTANCE=1 SDV_V2_APPROVAL_REFERENCE=local-e2e-demo
export SDV_V2_SESSIONS_FILE="$V2_RUNTIME/sessions.json"
export SDV_MQTT_HOST=127.0.0.1 SDV_MQTT_PORT=$V2_MQTT_PORT SDV_MQTT_TLS_CA="$V2_RUNTIME/mqtt/server.crt"
SDV_MQTT_CLIENT_ID=c5-ingress SDV_MQTT_USERNAME=c5-ingress SDV_MQTT_PASSWORD="$(secret c5-ingress)" \
    SDV_DITTO_BASE_URL="http://127.0.0.1:$V2_DITTO_PORT" SDV_DITTO_USERNAME=c5-ditto \
    SDV_DITTO_PASSWORD="$(secret c5-ditto)" SDV_V2_MAX_OBSERVATIONS=4000 SDV_V2_MAX_METADATA_BYTES=921600 \
    SDV_MQTT_QUEUE_SIZE=6000 \
    start_bg ingress "c5_acceptance ingress" "$PY" -B -m scripts.v2_dev.c5_acceptance ingress
wait_until 30 "C5 ingress subscribed" grep -q "v2/status" "$RUN_DIR/ingress.log"
for n in 1 2 3; do
    v=vehicle-00$n
    export SDV_MQTT_CLIENT_ID=producer-$v SDV_MQTT_USERNAME=producer-$v
    export SDV_MQTT_PASSWORD="$(secret producer-$v)" SDV_V2_VEHICLE_ID=$v
    export SDV_V2_OUTBOX="$V2_RUNTIME/outboxes/$v.sqlite3"
    "$PY" -B -m scripts.v2_dev.c5_acceptance provision >/dev/null 2>&1 || fail "producer provision failed for $v"
    start_bg "producer-$v" "c5_acceptance producer" "$PY" -B -m scripts.v2_dev.c5_acceptance producer
done
unset SDV_MQTT_PASSWORD SDV_V2_VEHICLE_ID SDV_V2_OUTBOX
sleep 3

# --- backend (Ankit) and dashboard ----------------------------------------------------
# Started BEFORE data flows: a JVM start-up burst while CARLA streams stalls the
# simulator, the producers report source silence, and the status flood exhausts the
# ingress's fixed status-record capacity (C5_REPLAY_CAPACITY).
# Rebuild when the jar is missing or any backend source is newer, so a merged backend
# change is never served from a stale jar. File times are a heuristic (a jar built on
# another branch can look current); `rm -r backend/target` forces a rebuild.
JAR=backend/target/backend-0.0.1-SNAPSHOT.jar
if [ ! -f "$JAR" ] || [ -n "$(find backend/src backend/pom.xml -newer "$JAR" -print -quit)" ]; then
    say "[building] backend"
    (cd backend && bash ./mvnw -q --batch-mode --no-transfer-progress clean package -DskipTests) ||
        fail "backend build failed"
fi
(umask 077; openssl rand -hex 24 > "$V2_RUNTIME/secrets/actions-token")
args=("--sdv.v2.actions.enabled=true" "--sdv.v2.actions.journal=$V2_RUNTIME/actions-journal.jsonl")
for n in 1 2 3; do
    args+=("--sdv.v2.actions.scenario-providers[vehicle-00$n]=http://127.0.0.1:819$n"
           "--sdv.v2.actions.results[vehicle-00$n]=http://127.0.0.1:819$n")
done
SERVER_ADDRESS=127.0.0.1 SERVER_PORT=8082 SDV_VEHICLE_IDS=vehicle-001,vehicle-002,vehicle-003 \
    SDV_V1_DITTO_MODE=live SDV_V1_DITTO_BASE_URL="http://127.0.0.1:$V2_DITTO_PORT" \
    SDV_V1_STALE_AFTER=15s SDV_V1_UNAVAILABLE_AFTER=45s \
    SDV_V1_DITTO_USERNAME=c5-backend SDV_V1_DITTO_PASSWORD="$(secret c5-backend)" \
    SDV_V2_ACTIONS_TOKEN="$(secret actions-token)" \
    start_bg backend "backend-0.0.1-SNAPSHOT.jar" "$JAVA_HOME/bin/java" -jar backend/target/backend-0.0.1-SNAPSHOT.jar "${args[@]}"
wait_until 120 "backend V2 API" curl -sf http://127.0.0.1:8082/actuator/health

# The committed dashboard switches to its V2 view when SDV_CONFIG.V2_API_BASE_URL is set
# before its modules load; serve a runtime copy with that setting (no source change).
rm -rf "$RUN_DIR/frontend"; cp -R frontend "$RUN_DIR/frontend"
"$PY" - "$RUN_DIR/frontend" <<'PYEOF'
import glob, os, sys
config = ('<script>globalThis.SDV_CONFIG = { V2_API_BASE_URL: "http://localhost:3000", '
          'CARLA_DEMO_URL: "http://localhost:3000" };</script>\n')
pages = sorted(glob.glob(os.path.join(sys.argv[1], "*.html")))
assert pages, "no dashboard pages found"
for page in pages:  # Fleet, Vehicles, Diagnostics, Performance: all read the V2 API
    s = open(page).read()
    i = s.find("<script")
    assert i >= 0, f"no script in {page}"
    open(page, "w").write(s[:i] + config + s[i:])
PYEOF
# Loopback gateway: serves the dashboard and forwards /api to the backend, adding the
# action token only to V2 diagnostics requests (the browser never holds it).
start_bg dashboard "v2_e2e_gateway.py" "$PY" scripts/v2_e2e_gateway.py "$RUN_DIR/frontend" \
    "$V2_RUNTIME/secrets/actions-token" --port 3000
wait_until 20 "dashboard" curl -sf http://127.0.0.1:3000/

# --- CARLA fleet (Emmanuel) and adapters: data flows only from here, on a quiet machine ---
if ! nc -z -w2 127.0.0.1 2000 >/dev/null 2>&1; then
    say "[starting] CARLA"; open "$CARLA_APP"
    touch "$RUN_DIR/carla-started-by-demo"   # only then may v2-e2e-down.sh close it
fi
wait_until 360 "CARLA port 2000" nc -z 127.0.0.1 2000
wait_until 300 "CARLA world (map loaded)" carla_world_ok
OUT="$V2_RUNTIME/carla-run"; STATE="$V2_RUNTIME/carla-state"; mkdir -p "$STATE"
start_bg carla-fleet "run-fleet.sh" env SESSIONS_FILE="$V2_RUNTIME/sessions.json" \
    BROKER_ENDPOINTS=127.0.0.1:55556,127.0.0.1:55557,127.0.0.1:55558 RUNNER_STATE="$STATE" \
    CONTROL=1 SPECTATOR=auto DRIVE=1 DURATION_SECONDS=0 sh carla-bridge/run-fleet.sh "$OUT"
echo "qa-sdv-carla-runner-host.docker.internal-2000" > "$RUN_DIR/runner-container"
wait_until 240 "CARLA fleet and scenario provider (8191-8193)" nc -z 127.0.0.1 8191
wait_until 30 "CARLA observations" test -s "$OUT/vehicle-001.jsonl"

# --- adapters (Ankit's observation_publisher) ---------------------------------------
SEND_EVERY="${DEMO_SEND_EVERY:-2}"
case "$SEND_EVERY" in 1|2) ;; *) echo "DEMO_SEND_EVERY must be 1 or 2 (0.5 s silence limit)" >&2; exit 1 ;; esac
mkdir -p "$V2_RUNTIME/publisher-state"
for n in 1 2 3; do
    v=vehicle-00$n
    SDV_MQTT_PASSWORD="$(secret adapter-$v)" start_bg "adapter-$v" "adapter-$v" bash -c \
        'tail -n 0 -f "$1/$2.jsonl" | awk -v n="$6" "index(\$0, \"\\\"sensorAvailable\\\":false\") || (NR - 1) % n == 0 { print; fflush() }" | exec "$3" -B -m scripts.v2_dev.observation_publisher --vehicle "$2" \
           --manifest "$1/manifest.json" --state-dir "$4/publisher-state" --mqtt-host 127.0.0.1 \
           --mqtt-port "$5" --mqtt-ca "$4/mqtt/server.crt" --mqtt-user "adapter-$2"' \
        "adapter-$v" "$OUT" "$v" "$PY" "$V2_RUNTIME" "$V2_MQTT_PORT" "$SEND_EVERY"
done
wait_until 60 "health persisted in Ditto" grep -q "event_persisted" "$RUN_DIR/ingress.log"

say ""
say "Dashboard: http://localhost:3000  (V2 view: vehicle-001..003, inject/clear goes to CARLA)"
say "Cars drive on autopilot; an injected obstruction or sensor fault stops that car."
say "CARLA camera follows the vehicle that last received an action."
say "Data window: twins stay current about 3.5 minutes with the dashboard open (measured). Re-run this script for a new session."
say "Stop: scripts/v2-e2e-down.sh   Logs: .local-run/v2/"
