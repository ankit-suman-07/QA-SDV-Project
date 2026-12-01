#!/usr/bin/env bash
# DEMO BRANCH ONLY: stop what scripts/v2-e2e-up.sh started.
#   --keep-carla  leave the CARLA server running   --quiet  less output
# Only processes started by v2-e2e-up.sh are stopped, and only if the PID still runs the
# command it was started with. Containers are those of the qa-sdv-v2-e2e projects.
set -uo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_DIR="$ROOT/.local-run/v2"
DITTO_SOURCE="${DITTO_SOURCE:-$HOME/Library/Application Support/qa-sdv-v1/runtime/ditto-source}"
KEEP_CARLA=0 QUIET=0
for arg in "$@"; do
    case "$arg" in --keep-carla) KEEP_CARLA=1 ;; --quiet) QUIET=1 ;; esac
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
docker ps --format '{{.Names}}' | grep '^qa-sdv-carla-runner-' | xargs -r docker stop -t 20 >/dev/null 2>&1 &&
    say "[stopped] CARLA fleet run (actors cleaned up)"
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
        docker compose -p qa-sdv-v2-e2e-ditto -f "$DITTO_SOURCE/deployment/docker/docker-compose.yml" \
            -f "$ROOT/integration/v2/ditto.override.yaml" stop >/dev/null 2>&1 && say "[stopped] V2 Ditto"
    fi
fi

if [ "$KEEP_CARLA" = 0 ] && pgrep -f CarlaUE4 >/dev/null; then
    pkill -f CarlaUE4; pkill -f wineserver
    say "[stopped] CARLA"
fi
exit 0
