#!/usr/bin/env bash
# Local Linux synthetic V2 demonstration.
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
ROOT="$PWD"
BASE="${SDV_DEMO_STATE:-${XDG_STATE_HOME:-$HOME/.local/state}/qa-sdv-synthetic-demo}"
BASE="$(realpath -m "$BASE")"
PREP="${SDV_PREPARED_RUNTIME:-$HOME/.local/share/qa-sdv-v1/runtime}"
PY="${SDV_DEMO_PYTHON:-$PREP/venv-3.12/bin/python}"
export JAVA_HOME="${JAVA_HOME:-$PREP/jdk21}"
export V2_UID="$(id -u)" V2_GID="$(id -g)" DITTO_VERSION=3.8.4
umask 077
mkdir -p "$BASE"
exec 9>"$BASE/lock"
flock -n 9 || { echo "Another demo command is active" >&2; exit 1; }

fail() { echo "Demo: $*" >&2; exit 1; }
mqtt() { docker compose -p "$V2_PROJECT-mqtt" -f integration/v2/mqtt.compose.yaml "$@"; }
ditto() {
    docker compose -p "$V2_PROJECT-ditto" -f "$DITTO_SOURCE/deployment/docker/docker-compose.yml" \
        -f integration/v2/ditto.override.yaml -f scripts/v2_synthetic_demo/ditto.yaml "$@"
}
sovd() {
    docker compose -f integration/v2/opensovd/compose.yaml \
        --env-file "$V2_RUNTIME/opensovd/$1/compose.env" "${@:2}"
}
kuksa() { docker compose -p "$V2_PROJECT-kuksa" -f "$V2_RUNTIME/kuksa.yaml" "$@"; }
secret() { cat "$V2_RUNTIME/secrets/$1"; }
identity() { awk '{sub(/^.*\) /,""); split($0,f," "); if (f[1] != "Z") print f[20]}' "/proc/$1/stat" 2>/dev/null; }
start() {
    local role=$1
    shift
    nohup "$@" 9>&- </dev/null > "$V2_RUNTIME/$role.log" 2>&1 &
    local pid=$!
    printf '%s %s\n' "$pid" "$(identity "$pid")" > "$V2_RUNTIME/$role.pid"
}
down() {
    local file pid stamp role failed=0
    for role in dashboard backend opensovd source-1 source-2 source-3 producer-1 producer-2 producer-3 ingress; do
        file="$V2_RUNTIME/$role.pid"
        [[ -f "$file" ]] || continue
        read -r pid stamp < "$file"
        if [[ -n "$stamp" && "$(identity "$pid")" == "$stamp" ]]; then
            kill "$pid" 2>/dev/null || true
            for _ in {1..100}; do
                [[ "$(identity "$pid")" == "$stamp" ]] || break
                sleep .1
            done
        fi
        if [[ -n "$stamp" && "$(identity "$pid")" == "$stamp" ]]; then
            echo "Failed to stop $role ($pid)" >&2
            failed=1
        else
            rm -f "$file"
        fi
    done
    for n in 1 2 3; do
        if [[ -f "$V2_RUNTIME/sovd-$n.owned" ]]; then
            if sovd "vehicle-00$n" down >> "$V2_RUNTIME/teardown.log" 2>&1; then
                rm -f "$V2_RUNTIME/sovd-$n.owned"
            else
                failed=1
            fi
        fi
        if [[ -f "$V2_RUNTIME/rpc-$n.cid" ]]; then
            if docker rm -f "$(cat "$V2_RUNTIME/rpc-$n.cid")" >> "$V2_RUNTIME/teardown.log" 2>&1; then
                rm -f "$V2_RUNTIME/rpc-$n.cid"
            else
                failed=1
            fi
        fi
    done
    for role in kuksa mqtt ditto; do
        [[ -f "$V2_RUNTIME/$role.owned" ]] || continue
        if "$role" down >> "$V2_RUNTIME/teardown.log" 2>&1; then
            rm -f "$V2_RUNTIME/$role.owned"
        else
            echo "Failed to stop $role. See $V2_RUNTIME/teardown.log" >&2
            failed=1
        fi
    done
    if (( failed == 0 )); then rm -f "$BASE/active"; fi
    return "$failed"
}
load() {
    [[ -f "$BASE/active" ]] || fail "no active run"
    export V2_RUNTIME="$(cat "$BASE/active")"
    export V2_PROJECT="$(basename "$V2_RUNTIME")"
    export V2_MQTT_PORT=18886 V2_DITTO_PORT=18086
    DITTO_SOURCE="$(cat "$V2_RUNTIME/ditto-source")"
}
wait_for() {
    local seconds=$1 role=$2
    shift 2
    local deadline=$((SECONDS + seconds))
    until "$@" >/dev/null 2>&1; do
        (( SECONDS < deadline )) || fail "$role did not become ready. See $V2_RUNTIME"
        sleep 1
    done
    echo "Ready: $role"
}
http() { curl --max-time 3 -fsS "$@"; }
ditto_ready() {
    local code
    code=$(printf 'user = "c5-ditto:%s"\n' "$(secret c5-ditto)" |
        curl --max-time 3 -s -o /dev/null -w '%{http_code}' --config - \
            "http://127.0.0.1:$V2_DITTO_PORT/api/2/things/sdv:vehicle-001")
    [[ "$code" == 200 || "$code" == 404 ]]
}
fleet_ready() {
    http http://127.0.0.1:3000/api/v2/fleet |
        "$PY" -c 'import json,sys; x=json.load(sys.stdin); assert len(x["vehicles"]) == 3 and all(v["availability"] == "AVAILABLE" and v["healthStatus"] == "HEALTHY" for v in x["vehicles"])'
}

case "${1:-up}" in
down)
    [[ -f "$BASE/active" ]] || exit 0
    load
    down
    exit
    ;;
mode)
    load
    [[ "${2:-}" =~ ^vehicle-00[123]$ ]] || fail "expected vehicle-001 through vehicle-003"
    case "${3:-}" in healthy|failed|dropout) ;; *) fail "expected healthy, failed or dropout";; esac
    printf '%s\n' "$3" > "$V2_RUNTIME/$2.mode.tmp"
    mv "$V2_RUNTIME/$2.mode.tmp" "$V2_RUNTIME/$2.mode"
    exit
    ;;
up) ;;
*) fail "usage: $0 [up|down|mode VEHICLE healthy|failed|dropout]";;
esac

[[ ! -f "$BASE/active" ]] || fail "a run owns this state directory, use down first"
[[ -x "$PY" && -x "$JAVA_HOME/bin/java" ]] || fail "configure SDV_DEMO_PYTHON and JAVA_HOME"
"$PY" -c 'import rfc8785, paho.mqtt, kuksa_client, apache_beam, jsonschema'
docker info --format '{{.ServerVersion}}' >/dev/null
ditto_source="$(realpath "${DITTO_SOURCE:-$PREP/ditto-source}")"
[[ -f "$ditto_source/deployment/docker/docker-compose.yml" ]] || fail "prepared Ditto checkout required"
"$PY" - <<'PY'
import os
import socket

ports = (3000, 8086, 18086, 18886, 8194, 8195, 8196, 55601, 55602, 55603)
if os.environ.get("SDV_DEMO_SOVD_HANDOFF"):
    ports += (20001, *range(20100, 20106))
for port in ports:
    try:
        with socket.socket() as listener:
            # Match the demo listeners: closed connections in TIME_WAIT can be reused.
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", port))
            listener.listen()
    except OSError as error:
        raise SystemExit(f"Demo: unable to listen on 127.0.0.1:{port}: {error.strerror}") from error
PY
project="qa-sdv-synthetic-$(openssl rand -hex 6)"
export V2_RUNTIME="$BASE/$project" V2_MQTT_PORT=18886 V2_DITTO_PORT=18086
export SDV_ENABLE_NATIVE_DIAGNOSTICS=1
sh integration/v2/setup-secrets.sh
printf '%s\n' "$ditto_source" > "$V2_RUNTIME/ditto-source"
printf '%s\n' "$V2_RUNTIME" > "$BASE/active"
load
trap 'status=$?; trap - EXIT; if (( status != 0 )); then down || true; fi; exit "$status"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

git rev-parse HEAD > "$V2_RUNTIME/revision"
(cd backend && bash mvnw -B -q -DskipTests clean package) > "$V2_RUNTIME/build.log" 2>&1
cat > "$V2_RUNTIME/kuksa.yaml" <<'YAML'
services:
YAML
for n in 1 2 3; do
    cat >> "$V2_RUNTIME/kuksa.yaml" <<YAML
  vehicle-00$n:
    image: ghcr.io/eclipse-kuksa/kuksa-databroker:0.7.0
    command: ["--insecure", "--vss", "/config/vss.json"]
    volumes:
      - type: bind
        source: "$ROOT/vehicle-simulator/config/vss-with-autonomous-sensors.json"
        target: /config/vss.json
        read_only: true
    ports: ["127.0.0.1:5560$n:55555"]
YAML
done
for role in mqtt ditto kuksa; do
    touch "$V2_RUNTIME/$role.owned"
    "$role" up -d > "$V2_RUNTIME/$role.log" 2>&1
done
wait_for 180 Ditto ditto_ready
SDV_DITTO_PASSWORD="$(secret c5-ditto)" "$PY" integration/v2/prepare.py provision-ditto --port "$V2_DITTO_PORT"
openssl rand -hex 24 > "$V2_RUNTIME/secrets/actions-token"
"$PY" - "$V2_RUNTIME" <<'PY'
import json
from pathlib import Path
import sys
root = Path(sys.argv[1])
vehicles = {
    f"vehicle-00{n}": {"speedMps": 6 + n, "distanceMeters": 20 + 5*n, "scenarioPort": 8193+n}
    for n in range(1, 4)
}
sessions = {v: {"sessionId": f"{root.name}-{v}", "sessionGeneration": 1} for v in vehicles}
for name, data in (("sessions", sessions), ("config", {"mqttPort": 18886, "vehicles": vehicles})):
    (root / f"{name}.json").write_text(json.dumps(data))
PY
export PYTHONPATH="$ROOT:$ROOT/velocitas-app/app/src:$ROOT/carla-bridge/src"
export SDV_V2_ACCEPTANCE=1 SDV_V2_APPROVAL_REFERENCE="synthetic-demo:$V2_PROJECT"
export SDV_V2_SESSIONS_FILE="$V2_RUNTIME/sessions.json"
export SDV_MQTT_HOST=127.0.0.1 SDV_MQTT_PORT="$V2_MQTT_PORT" SDV_MQTT_TLS_CA="$V2_RUNTIME/mqtt/server.crt"
SDV_MQTT_CLIENT_ID=c5-ingress SDV_MQTT_USERNAME=c5-ingress SDV_MQTT_PASSWORD="$(secret c5-ingress)" \
    SDV_DITTO_BASE_URL="http://127.0.0.1:$V2_DITTO_PORT" SDV_DITTO_USERNAME=c5-ditto \
    SDV_DITTO_PASSWORD="$(secret c5-ditto)" SDV_V2_MAX_OBSERVATIONS=4000 SDV_V2_MAX_METADATA_BYTES=921600 \
    start ingress "$PY" -u -B -m scripts.v2_dev.c5_acceptance ingress
wait_for 30 ingress grep -q 'v2/status' "$V2_RUNTIME/ingress.log"
args=("--sdv.v2.actions.enabled=true" "--sdv.v2.actions.journal=$V2_RUNTIME/actions.jsonl")
if [[ -n "${SDV_DEMO_RPC_IMAGE:-}" ]]; then
    export SDV_DEMO_RPC_IMAGE
    for n in 1 2 3; do
        scripts/v2_synthetic_demo/rpc.sh serve "vehicle-00$n" > "$V2_RUNTIME/rpc-$n.cid.tmp"
        mv "$V2_RUNTIME/rpc-$n.cid.tmp" "$V2_RUNTIME/rpc-$n.cid"
        wait_for 20 "RPC listener $n" bash -c 'docker logs "$1" 2>&1 | grep -q READY' _ \
            "$(cat "$V2_RUNTIME/rpc-$n.cid")"
    done
    args+=("--sdv.v2.actions.native-reads.rpc-executable=$ROOT/scripts/v2_synthetic_demo/rpc.sh")
fi
if [[ -n "${SDV_DEMO_SOVD_HANDOFF:-}" ]]; then
    "$PY" integration/v2/opensovd/prepare_runtime.py --handoff "$SDV_DEMO_SOVD_HANDOFF" \
        --runtime "$V2_RUNTIME/opensovd" --first-port 20100
    for n in 1 2 3; do
        touch "$V2_RUNTIME/sovd-$n.owned"
        sovd "vehicle-00$n" up -d --pull never > "$V2_RUNTIME/sovd-$n.log" 2>&1
        wait_for 45 "OpenSOVD CDA $n" http "http://127.0.0.1:$((20098+2*n))/health/ready"
    done
    start opensovd "$PY" -B integration/v2/opensovd/service.py \
        --runtime "$V2_RUNTIME/opensovd" --spring-port 8086 --port 20001 --deadline 2.0
    args+=("--sdv.v2.actions.native-reads.open-sovd-runtime=$V2_RUNTIME/opensovd"
           "--sdv.v2.actions.native-reads.open-sovd-port=20001")
fi
for n in 1 2 3; do
    vehicle="vehicle-00$n"
    (
        export SDV_MQTT_CLIENT_ID="producer-$vehicle" SDV_MQTT_USERNAME="producer-$vehicle"
        export SDV_MQTT_PASSWORD="$(secret "producer-$vehicle")" SDV_V2_VEHICLE_ID="$vehicle"
        export SDV_V2_OUTBOX="$V2_RUNTIME/outboxes/$vehicle.sqlite3"
        "$PY" -B -m scripts.v2_dev.c5_acceptance provision
        start "producer-$n" "$PY" -u -B -m scripts.v2_dev.c5_acceptance producer
    )
    args+=("--sdv.v2.actions.scenario-providers[$vehicle]=http://127.0.0.1:$((8193+n))"
           "--sdv.v2.actions.results[$vehicle]=http://127.0.0.1:$((8193+n))")
done
SERVER_ADDRESS=127.0.0.1 SERVER_PORT=8086 SDV_VEHICLE_IDS=vehicle-001,vehicle-002,vehicle-003 \
    SDV_V1_DITTO_MODE=live SDV_V1_DITTO_BASE_URL="http://127.0.0.1:$V2_DITTO_PORT" \
    SDV_V1_DITTO_USERNAME=c5-backend SDV_V1_DITTO_PASSWORD="$(secret c5-backend)" \
    SDV_V2_ACTIONS_TOKEN="$(secret actions-token)" \
    start backend "$JAVA_HOME/bin/java" -jar backend/target/backend-0.0.1-SNAPSHOT.jar "${args[@]}"
wait_for 60 backend http http://127.0.0.1:8086/actuator/health
mkdir "$V2_RUNTIME/frontend"
cp -R frontend/*.html frontend/css frontend/js "$V2_RUNTIME/frontend/"
"$PY" - "$V2_RUNTIME" <<'PY'
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
root = Path(sys.argv[1])
script = '<script>globalThis.SDV_CONFIG={V2_API_BASE_URL:location.origin,V2_BEAM_SUMMARY_URL:"/beam-summary.json"}</script>'
for page in (root / "frontend").glob("*.html"):
    page.write_text(page.read_text().replace("<head>", "<head>" + script, 1))
sessions = json.loads((root / "sessions.json").read_text())
manifest = {"utcOrigin": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "simulationOrigin": 0, "vehicles": [
                {"vehicleId": v, "broker": "127.0.0.1", "brokerPort": 55600+n, **session}
                for n, (v, session) in enumerate(sessions.items(), 1)]}
(root / "manifest.json").write_text(json.dumps(manifest))
PY
start dashboard "$PY" -B -m scripts.v2_synthetic_demo.gateway "$V2_RUNTIME/frontend" \
    "$V2_RUNTIME/secrets/actions-token" --backend http://127.0.0.1:8086 --cache-seconds 0.5
for n in 1 2 3; do
    start "source-$n" "$PY" -u -B -m scripts.v2_synthetic_demo.provider "$V2_RUNTIME" "vehicle-00$n"
done
wait_for 45 'three healthy synthetic vehicles' fleet_ready
"$PY" -B -m scripts.v2_synthetic_demo.verify "$V2_RUNTIME" "$V2_RUNTIME/verification"
echo "Dashboard http://localhost:3000/ ($V2_RUNTIME)"
