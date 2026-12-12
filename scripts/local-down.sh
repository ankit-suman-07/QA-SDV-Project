#!/usr/bin/env bash
# Stop what scripts/local-up.sh started in this checkout, and nothing else. Containers
# are stopped, never removed, and no volume is touched, so Ditto/MongoDB data and twins
# are kept. Anything that was already running before local-up.sh is left running.
#
#   scripts/local-down.sh              stop what local-up.sh started, including CARLA
#   scripts/local-down.sh --keep-carla leave the CARLA server running
set -uo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_DIR="$ROOT/.local-run"
V1_RUNTIME="${V1_RUNTIME:-$HOME/Library/Application Support/qa-sdv-v1/runtime}"
KEEP_CARLA=0
[ "${1:-}" = "--keep-carla" ] && KEEP_CARLA=1

stop_pid() {  # pid file holds "pid marker"; stop only if that pid still runs our command
    local name=$1 pid_file="$RUN_DIR/$1.pid" pid marker
    [ -f "$pid_file" ] || { echo "[not started here] $name"; return; }
    read -r pid marker < "$pid_file" || true
    if [ -n "${pid:-}" ] && [ -n "${marker:-}" ] &&
        ps -p "$pid" -o command= 2>/dev/null | grep -qF -- "$marker"; then
        kill -TERM "$pid"
        for _ in $(seq 1 15); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
        kill -0 "$pid" 2>/dev/null && kill -KILL "$pid"
        echo "[stopped] $name"
    else
        echo "[not running or not ours] $name"
    fi
    rm -f "$pid_file"
}

# CARLA fleet first: SIGTERM lets it clean up its actors and release world ownership.
stop_pid carla-fleet
if [ -f "$RUN_DIR/runner-container" ]; then   # only the runner local-up.sh started
    docker stop -t 20 "$(cat "$RUN_DIR/runner-container")" >/dev/null 2>&1 &&
        echo "[stopped] CARLA fleet run"
    rm -f "$RUN_DIR/runner-container"
fi
stop_pid dashboard
stop_pid backend
stop_pid ingress

if [ -f "$RUN_DIR/started-edge" ] || [ -f "$RUN_DIR/started-ditto" ]; then
    if docker info >/dev/null 2>&1; then
        if [ -f "$RUN_DIR/started-edge" ]; then
            docker compose -p qa-sdv-v1 -f "$ROOT/vehicle-simulator/docker-compose.v1.yml" \
                -f "$V1_RUNTIME/edge-local.yaml" stop >/dev/null 2>&1 &&
                echo "[stopped] V1 edge (brokers, simulators, apps)"
            rm -f "$RUN_DIR/started-edge"
        fi
        if [ -f "$RUN_DIR/started-ditto" ]; then
            DITTO_VERSION=3.8.4 docker compose -p qa-sdv-v1-ditto \
                -f "$V1_RUNTIME/ditto-source/deployment/docker/docker-compose.yml" \
                -f "$V1_RUNTIME/ditto-local.yaml" stop >/dev/null 2>&1 && echo "[stopped] Ditto (data kept)"
            rm -f "$RUN_DIR/started-ditto"
        fi
    else
        echo "[skipped] Docker is not running; containers left as they are" >&2
    fi
fi

if [ "$KEEP_CARLA" = 0 ] && [ -f "$RUN_DIR/started-carla" ]; then
    if pgrep -f CarlaUE4 >/dev/null; then
        pkill -f CarlaUE4   # CARLA's own processes only; other Wine apps are left alone
        echo "[stopped] CARLA"
    fi
    rm -f "$RUN_DIR/started-carla"
fi
# World owner files live in the host-level directory run-fleet.sh uses (same rule).
if [ -n "${CARLA_OWNER_DIR:-}" ]; then
    OWNERS="$CARLA_OWNER_DIR"
elif [ "$(uname -s)" = "Darwin" ]; then
    OWNERS="$HOME/Library/Application Support/qa-sdv-carla/owners"
else
    OWNERS="${XDG_STATE_HOME:-$HOME/.local/state}/qa-sdv-carla/owners"
fi
leftover=$(ls "$OWNERS" 2>/dev/null)
[ -n "$leftover" ] && echo "NOTE: $OWNERS still has: $leftover (delete it if no CARLA runner is active)"
exit 0
