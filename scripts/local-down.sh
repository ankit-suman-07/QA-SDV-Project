#!/usr/bin/env bash
# Stop what scripts/local-up.sh started. Containers are stopped, never removed, and
# no volume is touched, so Ditto/MongoDB data and twins are kept.
#
#   scripts/local-down.sh              stop everything, including CARLA
#   scripts/local-down.sh --keep-carla leave the CARLA server running
set -uo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_DIR="$ROOT/.local-run"
V1_RUNTIME="${V1_RUNTIME:-$HOME/Library/Application Support/qa-sdv-v1/runtime}"
KEEP_CARLA=0
[ "${1:-}" = "--keep-carla" ] && KEEP_CARLA=1

stop_pid() {
    local name=$1 pid_file="$RUN_DIR/$1.pid"
    [ -f "$pid_file" ] || { echo "[not started here] $name"; return; }
    local pid; pid=$(cat "$pid_file")
    if kill -0 "$pid" 2>/dev/null; then
        kill -TERM "$pid"
        for _ in $(seq 1 15); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
        kill -0 "$pid" 2>/dev/null && kill -KILL "$pid"
        echo "[stopped] $name"
    else
        echo "[not running] $name"
    fi
    rm -f "$pid_file"
}

# CARLA fleet first: SIGTERM lets it clean up its actors and release world ownership.
stop_pid carla-fleet
docker ps --format '{{.Names}}' | grep '^qa-sdv-carla-runner-' | xargs -r docker stop -t 20 >/dev/null
stop_pid dashboard
stop_pid backend
stop_pid ingress

if docker info >/dev/null 2>&1; then
    docker compose -p qa-sdv-v1 -f "$ROOT/vehicle-simulator/docker-compose.v1.yml" \
        -f "$V1_RUNTIME/edge-local.yaml" stop >/dev/null 2>&1 && echo "[stopped] V1 edge (brokers, simulators, apps)"
    DITTO_VERSION=3.8.4 docker compose -p qa-sdv-v1-ditto \
        -f "$V1_RUNTIME/ditto-source/deployment/docker/docker-compose.yml" \
        -f "$V1_RUNTIME/ditto-local.yaml" stop >/dev/null 2>&1 && echo "[stopped] Ditto (data kept)"
fi

if [ "$KEEP_CARLA" = 0 ] && pgrep -f CarlaUE4 >/dev/null; then
    pkill -f CarlaUE4; pkill -f wineserver
    echo "[stopped] CARLA"
fi
leftover=$(ls "$ROOT/carla-bridge/owners/" 2>/dev/null)
[ -n "$leftover" ] && echo "NOTE: carla-bridge/owners/ still has: $leftover (delete it if no runner is active)"
exit 0
