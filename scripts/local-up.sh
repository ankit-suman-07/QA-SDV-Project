#!/usr/bin/env bash
# Start the local project on macOS: V1 stack (Ditto, brokers, simulators, Velocitas
# apps, ingress, backend, dashboard) and CARLA. Credentials come from .env.local.
#
#   scripts/local-up.sh              V1 + CARLA (CARLA server only)
#   scripts/local-up.sh --fleet      ... and a CARLA fleet run (CONTROL=1)
#   scripts/local-up.sh --no-carla   V1 only
#   scripts/local-up.sh --no-v1      CARLA only
#   scripts/local-up.sh --check-env  validate .env.local and exit
#
# Already running parts are left as they are, and local-down.sh stops only what this
# script started (recorded in .local-run/). Optional .env.local: CARLA_SESSIONS_FILE,
# CARLA_SPECTATOR (vehicle-00N or auto; needs the runner from #80/#81, unset = the
# CARLA window camera is not moved). Stop with scripts/local-down.sh.
# Never enable shell tracing here: credentials are in the environment.
set -euo pipefail
set +x

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${LOCAL_ENV_FILE:-$ROOT/.env.local}"
RUN_DIR="$ROOT/.local-run"            # pids and logs (git-ignored)
V1_RUNTIME="${V1_RUNTIME:-$HOME/Library/Application Support/qa-sdv-v1/runtime}"
PYTHON="${V1_PYTHON:-$V1_RUNTIME/venv-3.12/bin/python}"
CARLA_APP="${CARLA_APP:-$HOME/Applications/Sikarugir/Carla.app}"
CLIENT_IMAGE="qa-sdv-carla-client:0.9.15"
# The fleet runner container name, derived exactly as carla-bridge/run-fleet.sh does.
RUNNER_WORLD="${CARLA_HOST:-host.docker.internal}-${CARLA_PORT:-2000}"
RUNNER_NAME="qa-sdv-carla-runner-$(printf '%s' "${RUNNER_WORLD}" | tr -c 'A-Za-z0-9.-' '_')"
ALLOWED_KEYS="SDV_DITTO_USERNAME SDV_DITTO_PASSWORD SDV_V1_FLEET_USERNAME SDV_V1_FLEET_PASSWORD CARLA_SESSIONS_FILE CARLA_SPECTATOR"

WANT_V1=1 WANT_CARLA=1 WANT_FLEET=0 CHECK_ONLY=0
for arg in "$@"; do
    case "$arg" in
        --no-carla) WANT_CARLA=0 ;;
        --no-v1) WANT_V1=0 ;;
        --fleet) WANT_FLEET=1 ;;
        --check-env) CHECK_ONLY=1 ;;
        --print-runner-name) printf '%s\n' "$RUNNER_NAME"; exit 0 ;;  # for tests
        *) echo "unknown option: $arg" >&2; exit 64 ;;
    esac
done

say() { printf '%s\n' "$*"; }
fail() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

# --- credentials ------------------------------------------------------------
load_env() {
    [ -f "$ENV_FILE" ] || fail "$ENV_FILE not found. Copy .env.example to .env.local, fill it in, chmod 600."
    local mode
    # GNU stat first: on Linux "stat -f" means file-system status, not BSD format.
    mode=$(stat -c %a "$ENV_FILE" 2>/dev/null || stat -f %Lp "$ENV_FILE")
    case "$mode" in 600|400) ;; *) fail "$ENV_FILE is readable by others (mode $mode). Run: chmod 600 $ENV_FILE" ;; esac
    local line key value n=0
    while IFS= read -r line || [ -n "$line" ]; do
        n=$((n + 1))
        case "$line" in ''|'#'*) continue ;; esac
        case "$line" in *=*) ;; *) fail "$ENV_FILE line $n is not KEY=VALUE" ;; esac
        key=${line%%=*}
        value=${line#*=}
        case " $ALLOWED_KEYS " in *" $key "*) ;; *) fail "$ENV_FILE line $n: unknown key $key" ;; esac
        export "$key=$value"
    done < "$ENV_FILE"
    [ -n "${SDV_DITTO_USERNAME:-}" ] && [ -n "${SDV_DITTO_PASSWORD:-}" ] \
        || fail "SDV_DITTO_USERNAME and SDV_DITTO_PASSWORD must be set in $ENV_FILE"
    if { [ -n "${SDV_V1_FLEET_USERNAME:-}" ] && [ -z "${SDV_V1_FLEET_PASSWORD:-}" ]; } ||
       { [ -z "${SDV_V1_FLEET_USERNAME:-}" ] && [ -n "${SDV_V1_FLEET_PASSWORD:-}" ]; }; then
        fail "set SDV_V1_FLEET_USERNAME and SDV_V1_FLEET_PASSWORD together, or neither"
    fi
}

# --- helpers ----------------------------------------------------------------
wait_until() {  # wait_until <seconds> <description> <command...>
    local limit=$1 what=$2; shift 2
    local i
    for i in $(seq 1 "$limit"); do
        if "$@" >/dev/null 2>&1; then say "[ready] $what"; return 0; fi
        sleep 1
    done
    fail "$what not ready after ${limit}s"
}

ditto_ok() {  # authenticated read; password goes through curl's config on stdin, not argv
    local code
    local user=${SDV_DITTO_USERNAME//\\/\\\\} pass=${SDV_DITTO_PASSWORD//\\/\\\\}
    user=${user//\"/\\\"}; pass=${pass//\"/\\\"}
    code=$(printf 'user = "%s:%s"\n' "$user" "$pass" |
        curl -s -o /dev/null -w '%{http_code}' --max-time 5 --config - http://127.0.0.1:18080/api/2/things)
    [ "$code" = 200 ]
}

port_open() { nc -z -w2 127.0.0.1 "$1"; }

start_bg() {  # start_bg <name> <marker> <command...>; skip if our process is alive
    # The pid file holds "pid marker": local-down.sh stops the pid only while its command
    # line still contains the marker, so a reused pid is never killed.
    local name=$1 marker=$2; shift 2
    local pid_file="$RUN_DIR/$name.pid" pid=""
    [ -f "$pid_file" ] && { read -r pid _ < "$pid_file" || true; }
    if [ -n "$pid" ] && ps -p "$pid" -o command= 2>/dev/null | grep -qF -- "$marker"; then
        say "[running] $name (pid $pid)"
        return 0
    fi
    nohup "$@" > "$RUN_DIR/$name.log" 2>&1 &
    echo "$! $marker" > "$pid_file"
    say "[started] $name (pid $!, log .local-run/$name.log)"
}

running() { [ -n "$("$@" ps -q 2>/dev/null)" ]; }  # running <compose function>

ditto_stack() {
    DITTO_VERSION=3.8.4 docker compose -p qa-sdv-v1-ditto \
        -f "$V1_RUNTIME/ditto-source/deployment/docker/docker-compose.yml" \
        -f "$V1_RUNTIME/ditto-local.yaml" "$@"
}

edge() {
    docker compose -p qa-sdv-v1 -f "$ROOT/vehicle-simulator/docker-compose.v1.yml" \
        -f "$V1_RUNTIME/edge-local.yaml" "$@"
}

ensure_edge_override() {  # docs/local-setup.md section 7: loopback-only ports, only if absent
    [ -e "$V1_RUNTIME/edge-local.yaml" ] && return 0
    cat > "$V1_RUNTIME/edge-local.yaml" <<'YAML'
services:
  mqtt:
    ports: !override ["127.0.0.1:18883:1883"]
  kuksa-001:
    ports: !override ["127.0.0.1:55556:55555"]
  kuksa-002:
    ports: !override ["127.0.0.1:55557:55555"]
  provider-001:
    ports: !override ["127.0.0.1:8091:8090"]
  provider-002:
    ports: !override ["127.0.0.1:8092:8090"]
YAML
    say "[created] $V1_RUNTIME/edge-local.yaml"
}

carla_world_ok() {
    docker run --rm --platform linux/amd64 --add-host host.docker.internal:host-gateway \
        --entrypoint python3 "$CLIENT_IMAGE" -c "
import carla; c = carla.Client('host.docker.internal', 2000); c.set_timeout(20)
print(c.get_world().get_map().name)" 2>/dev/null | grep -q Town
}

# --- run ----------------------------------------------------------------------
if [ "$WANT_V1" = 1 ] || [ "$CHECK_ONLY" = 1 ]; then
    load_env  # CARLA alone needs no credentials
elif [ -f "$ENV_FILE" ]; then
    load_env  # still picks up the optional CARLA_* settings
fi
if [ "$CHECK_ONLY" = 1 ]; then say "[ok] $ENV_FILE"; exit 0; fi
mkdir -p "$RUN_DIR"
cd "$ROOT"

if { [ "$WANT_V1" = 1 ] || [ "$WANT_CARLA" = 1 ]; } && ! docker info >/dev/null 2>&1; then
    say "[starting] Docker Desktop"
    open -a Docker
    wait_until 120 "Docker" docker info
fi

if [ "$WANT_V1" = 1 ]; then
    [ -x "$PYTHON" ] || fail "missing $PYTHON (docs/local-setup.md section 3)"
    [ -f "$V1_RUNTIME/ditto-local.yaml" ] || fail "missing $V1_RUNTIME/ditto-local.yaml (docs/local-setup.md section 5)"
    if [ -n "${V1_JAVA_HOME:-}" ]; then  # optional override, like V1_PYTHON / V1_RUNTIME
        [ -x "$V1_JAVA_HOME/bin/java" ] || fail "no java in V1_JAVA_HOME=$V1_JAVA_HOME"
        export JAVA_HOME="$V1_JAVA_HOME"
    else
        /usr/libexec/java_home -v 21 >/dev/null 2>&1 || fail "Java 21 not found"
        export JAVA_HOME="$(/usr/libexec/java_home -v 21)"
    fi

    if running ditto_stack; then
        say "[running] Ditto (left as it is)"
    else
        # Recorded before `up`: if it fails halfway, local-down.sh still stops what started.
        touch "$RUN_DIR/started-ditto"
        ditto_stack up -d >/dev/null 2>&1
    fi
    wait_until 180 "Ditto (authenticated read)" ditto_ok

    ensure_edge_override
    EDGE_STARTED=0
    if running edge; then
        say "[running] V1 edge (left as it is; apps not restarted)"
    else
        touch "$RUN_DIR/started-edge"  # before `up`, as for Ditto
        edge up -d --no-build mqtt kuksa-001 kuksa-002 provider-001 provider-002 >/dev/null 2>&1
        EDGE_STARTED=1
    fi
    wait_until 60 "simulator vehicle-001" curl -sf --max-time 3 http://127.0.0.1:8091/health
    wait_until 60 "simulator vehicle-002" curl -sf --max-time 3 http://127.0.0.1:8092/health

    start_bg ingress "ditto.v1 run" env SDV_DITTO_BASE_URL=http://127.0.0.1:18080 SDV_MQTT_HOST=127.0.0.1 \
        SDV_MQTT_PORT=18883 SDV_MQTT_CLIENT_ID=qa-sdv-v1-twin-ingress \
        "$PYTHON" -B -m ditto.v1 run
    if [ "$EDGE_STARTED" = 1 ]; then  # apps (re)connect to the brokers started above
        edge up -d --no-build app-001 app-002 >/dev/null 2>&1 && edge restart app-001 app-002 >/dev/null 2>&1
        say "[ready] Velocitas apps"
    fi

    JAR="$ROOT/backend/target/backend-0.0.1-SNAPSHOT.jar"
    if [ ! -f "$JAR" ]; then
        say "[building] backend (first run)"
        (cd backend && bash ./mvnw -q --batch-mode --no-transfer-progress clean package -DskipTests)
    fi
    FLEET=false
    [ -n "${SDV_V1_FLEET_USERNAME:-}" ] && FLEET=true
    start_bg backend "backend-0.0.1-SNAPSHOT.jar" env SERVER_ADDRESS=127.0.0.1 SERVER_PORT=8082 \
        SDV_VEHICLE_IDS=vehicle-001,vehicle-002 SDV_V1_DITTO_MODE=live \
        SDV_V1_DITTO_BASE_URL=http://127.0.0.1:18080 \
        SDV_V1_DITTO_USERNAME="$SDV_DITTO_USERNAME" SDV_V1_DITTO_PASSWORD="$SDV_DITTO_PASSWORD" \
        SDV_SIMULATOR_MODE=http SDV_PROVIDER_001_BASE_URL=http://127.0.0.1:8091 \
        SDV_PROVIDER_002_BASE_URL=http://127.0.0.1:8092 SDV_V1_FLEET_ENABLED="$FLEET" \
        SDV_V1_FLEET_USERNAME="${SDV_V1_FLEET_USERNAME:-}" \
        SDV_V1_FLEET_PASSWORD="${SDV_V1_FLEET_PASSWORD:-}" \
        "$JAVA_HOME/bin/java" -jar "$JAR"
    wait_until 120 "backend" curl -sf --max-time 3 http://127.0.0.1:8082/actuator/health

    start_bg dashboard "http.server 3000" "$PYTHON" -m http.server 3000 --bind 127.0.0.1 --directory frontend
    wait_until 20 "dashboard" curl -sf --max-time 3 http://127.0.0.1:3000/
fi

if [ "$WANT_CARLA" = 1 ]; then
    [ -d "$CARLA_APP" ] || fail "CARLA not found at $CARLA_APP"
    if ! port_open 2000; then
        say "[starting] CARLA"
        open "$CARLA_APP"
        touch "$RUN_DIR/started-carla"   # local-down.sh closes only a CARLA it opened
        wait_until 360 "CARLA port 2000" port_open 2000
    fi
    docker image inspect "$CLIENT_IMAGE" >/dev/null 2>&1 ||
        docker build --platform linux/amd64 -q -t "$CLIENT_IMAGE" "$ROOT/carla-bridge" >/dev/null
    wait_until 300 "CARLA world (map loaded)" carla_world_ok

    if [ "$WANT_FLEET" = 1 ]; then
        state="$RUN_DIR/carla-state-$(date -u +%Y%m%dT%H%M%SZ)"   # fresh every run
        mkdir -p "$state"
        if docker container inspect "$RUNNER_NAME" >/dev/null 2>&1; then
            fail "a CARLA fleet runner ($RUNNER_NAME) is already running; stop it first"
        fi
        # SPECTATOR is passed only when set: it needs the runner from #80/#81.
        start_bg carla-fleet "carla-bridge/run-fleet.sh" env \
            ${CARLA_SPECTATOR:+SPECTATOR="$CARLA_SPECTATOR"} CONTROL=1 DURATION_SECONDS=0 \
            RUNNER_STATE="$state" SESSIONS_FILE="${CARLA_SESSIONS_FILE:-}" \
            sh carla-bridge/run-fleet.sh
        wait_until 240 "CARLA fleet scenario provider" port_open 8191
        # Record the runner only if this launch is still running and the container exists:
        # Docker refuses a second container with this name, so it is the one we started.
        read -r fleet_pid _ < "$RUN_DIR/carla-fleet.pid" || true
        if [ -n "${fleet_pid:-}" ] && kill -0 "$fleet_pid" 2>/dev/null && docker container inspect "$RUNNER_NAME" >/dev/null 2>&1; then
            echo "$RUNNER_NAME" > "$RUN_DIR/runner-container"   # local-down.sh stops only this one
        else
            fail "the CARLA fleet run did not start (see .local-run/carla-fleet.log)"
        fi
    fi
fi

say ""
[ "$WANT_V1" = 1 ] && say "Dashboard: http://localhost:3000   Backend: http://127.0.0.1:8082"
[ "$WANT_CARLA" = 1 ] && [ "$WANT_FLEET" = 1 ] && say "CARLA scenario endpoints: 127.0.0.1:8191-8193"
say "Logs: .local-run/   Stop: scripts/local-down.sh"
