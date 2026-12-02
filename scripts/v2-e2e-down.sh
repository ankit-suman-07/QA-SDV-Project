#!/usr/bin/env bash
# DEMO BRANCH ONLY: stop what scripts/v2-e2e-up.sh started.
#   --keep-carla   leave CARLA running   --close-carla  close CARLA even if it was open
#                  before v2-e2e-up.sh   --quiet  less output
# CARLA is closed only if v2-e2e-up.sh opened it (or --close-carla), and only the
# runner container v2-e2e-up.sh started is stopped.
# Only processes started by v2-e2e-up.sh are stopped, and only if the PID still runs the
# command it was started with. Containers are those of the qa-sdv-v2-e2e projects.
set -uo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_DIR="$ROOT/.local-run/v2"
DITTO_SOURCE="${DITTO_SOURCE:-$HOME/Library/Application Support/qa-sdv-v1/runtime/ditto-source}"
KEEP_CARLA=0 CLOSE_CARLA=0 QUIET=0
for arg in "$@"; do
    case "$arg" in --keep-carla) KEEP_CARLA=1 ;; --close-carla) CLOSE_CARLA=1 ;; --quiet) QUIET=1 ;; esac
done
say() { [ "$QUIET" = 1 ] || printf '%s\n' "$*"; }

stop_role() {  # pid file: "pid marker"; stop only if the pid's command contains the marker
    local file=$1 name pid marker
    name=$(basename "$file" .pid)
    read -r pid marker < "$file" || { rm -f "$file"; return; }
    if [ -n "$pid" ] && ps -p "$pid" -o command= 2>/dev/null | grep -qF -- "$marker"; then
        pkill -TERM -P "$pid" 2>/dev/null   # children (tail | publisher pipeline)
        kill -TERM "$pid" 2>/dev/null
        for _ in $(seq 1 20); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
        kill -0 "$pid" 2>/dev/null && kill -KILL "$pid" 2>/dev/null
        say "[stopped] $name"
    else
        say "[not running or not ours] $name"
    fi
    rm -f "$file"
}

[ -d "$RUN_DIR" ] || { say "nothing started here"; exit 0; }
# Stop sources first, then consumers.
for f in "$RUN_DIR"/adapter-*.pid; do [ -e "$f" ] && stop_role "$f"; done
if [ -f "$RUN_DIR/runner-container" ]; then
    docker stop -t 20 "$(cat "$RUN_DIR/runner-container")" >/dev/null 2>&1 &&
        say "[stopped] CARLA fleet run (actors cleaned up)"
    rm -f "$RUN_DIR/runner-container"
fi
[ -e "$RUN_DIR/carla-fleet.pid" ] && stop_role "$RUN_DIR/carla-fleet.pid"
for f in "$RUN_DIR"/producer-*.pid "$RUN_DIR/ingress.pid" "$RUN_DIR/backend.pid" "$RUN_DIR/dashboard.pid"; do
    [ -e "$f" ] && stop_role "$f"
done

if docker info >/dev/null 2>&1; then
    for n in 1 2 3; do docker rm -f "qa-sdv-v2-e2e-kuksa-00$n" >/dev/null 2>&1; done
    say "[stopped] KUKSA x3"
    if [ -f "$RUN_DIR/runtime" ]; then
        export V2_RUNTIME="$(cat "$RUN_DIR/runtime")" V2_UID="$(id -u)" V2_GID="$(id -g)" DITTO_VERSION=3.8.4
        docker compose -p qa-sdv-v2-e2e-mqtt -f "$ROOT/integration/v2/mqtt.compose.yaml" stop >/dev/null 2>&1 &&
            say "[stopped] V2 MQTT broker"
        demo_override=()   # absent for sessions started before the demo override existed
        [ -f "$RUN_DIR/ditto-demo.override.yaml" ] && demo_override=(-f "$RUN_DIR/ditto-demo.override.yaml")
        if docker compose -p qa-sdv-v2-e2e-ditto -f "$DITTO_SOURCE/deployment/docker/docker-compose.yml" \
            -f "$ROOT/integration/v2/ditto.override.yaml" ${demo_override[@]+"${demo_override[@]}"} stop >/dev/null 2>&1; then
            say "[stopped] V2 Ditto"
        else
            echo "[warning] could not stop V2 Ditto (project qa-sdv-v2-e2e-ditto); check docker ps" >&2
        fi
    fi
fi

if [ "$KEEP_CARLA" = 0 ] && pgrep -f CarlaUE4 >/dev/null; then
    if [ -f "$RUN_DIR/carla-started-by-demo" ] || [ "$CLOSE_CARLA" = 1 ]; then
        pkill -f CarlaUE4   # CARLA's own processes only; other Wine apps are left alone
        rm -f "$RUN_DIR/carla-started-by-demo"
        say "[stopped] CARLA"
    else
        say "[left running] CARLA was open before the demo (use --close-carla to close it)"
    fi
fi
exit 0
