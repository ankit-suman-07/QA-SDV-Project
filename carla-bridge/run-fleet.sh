#!/bin/sh
# Run three CARLA vehicles with front LiDAR and write V2 observations.
# Prerequisite: CARLA 0.9.15 running on CARLA_HOST:2000 with Town10HD_Opt loaded.
#
#   sh carla-bridge/run-fleet.sh [out-dir]
#
# Environment passed through: DURATION_SECONDS, SPAWN_POINTS, DRIVE, SEED,
# EXPECT_MAP, CARLA_HOST, CARLA_PORT, CONTROL, SCENARIO, BROKER_ENDPOINTS,
# SESSION_ID, SESSION_GENERATION, SESSIONS_FILE, RUNNER_STATE.
#   SESSIONS_FILE=<path> distinct authorized generation-1 sessions per vehicle (#73 sessions.json)
#   CARLA_OWNER_DIR=<dir>  host-level world-ownership directory (default: per user, outside
#                          every checkout; see README)
#   SPECTATOR=vehicle-00N  CARLA's window camera follows that vehicle
#   SPECTATOR=auto         ...follows whichever vehicle last got an inject/clear
#   RUNNER_STATE=<dir>   runner state directory (default carla-bridge/state); use a fresh
#                        one for an approved generation-1 run
#   CONTROL=1          serve the scenario provider on 127.0.0.1:8191-8193
#   SCENARIO=<name>    timeline file under carla-bridge/scenarios/
#   DURATION_SECONDS=0 run until Ctrl-C

set -eu

BRIDGE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
OUT=${1:-"${BRIDGE}/runs/$(date -u +%Y%m%dT%H%M%SZ)"}
IMAGE="qa-sdv-carla-client:0.9.15"

# World ownership is host-level: every checkout (clone or worktree) on this machine
# uses the same directory, so two checkouts cannot drive one CARLA world.
if [ -n "${CARLA_OWNER_DIR:-}" ]; then
    OWNERS="${CARLA_OWNER_DIR}"
elif [ "$(uname -s)" = "Darwin" ]; then
    OWNERS="${HOME}/Library/Application Support/qa-sdv-carla/owners"
else
    OWNERS="${XDG_STATE_HOME:-${HOME}/.local/state}/qa-sdv-carla/owners"
fi
if [ -n "${PRINT_OWNER_DIR:-}" ]; then
    printf '%s\n' "${OWNERS}"
    exit 0
fi

STATE="${RUNNER_STATE:-${BRIDGE}/state}"   # persisted session generation; git-ignored
mkdir -p "${OUT}" "${STATE}"
OUT=$(CDPATH= cd -- "${OUT}" && pwd)
STATE=$(CDPATH= cd -- "${STATE}" && pwd)
mkdir -p "${OWNERS}"
SESSIONS_SRC=""
SESSIONS_PATH=""
if [ -n "${SESSIONS_FILE:-}" ]; then
    [ -f "${SESSIONS_FILE}" ] || { echo "SESSIONS_FILE ${SESSIONS_FILE} not found" >&2; exit 64; }
    SESSIONS_SRC="$(CDPATH= cd -- "$(dirname -- "${SESSIONS_FILE}")" && pwd)/$(basename -- "${SESSIONS_FILE}")"
    SESSIONS_PATH="/sessions.json"
fi
docker build --platform linux/amd64 -q -t "${IMAGE}" "${BRIDGE}" >/dev/null

# One runner per CARLA world: Docker refuses a second container with this name,
# atomically, for same-alias starts. The runner itself owns the world by its
# episode ID (world-<episode>.owner in the host-level OWNERS directory), which covers
# every host alias and every checkout on this host.
WORLD="${CARLA_HOST:-host.docker.internal}-${CARLA_PORT:-2000}"
NAME="qa-sdv-carla-runner-$(printf '%s' "${WORLD}" | tr -c 'A-Za-z0-9.-' '_')"
if docker container inspect "${NAME}" >/dev/null 2>&1; then
    echo "another fleet runner (${NAME}) is using CARLA at ${WORLD}; stop it first" >&2
    exit 75
fi

PORTS=""
if [ "${CONTROL:-0}" = "1" ]; then
    PORTS="-p 127.0.0.1:8191:8191 -p 127.0.0.1:8192:8192 -p 127.0.0.1:8193:8193"
fi
SCENARIO_FILE=""
if [ -n "${SCENARIO:-}" ]; then
    SCENARIO_FILE="/scenarios/${SCENARIO}"
fi

# shellcheck disable=SC2086
# Quoted inside the expansion so a sessions path with spaces stays one argument.
docker run --rm --name "${NAME}" --platform linux/amd64 ${PORTS} \
    ${SESSIONS_SRC:+-v "${SESSIONS_SRC}:/sessions.json:ro"} \
    --add-host host.docker.internal:host-gateway \
    -v "${OUT}:/out" \
    -v "${STATE}:/state" \
    -v "${OWNERS}:/owners" \
    -v "${BRIDGE}/scenarios:/scenarios:ro" \
    -e CONTROL="${CONTROL:-0}" \
    -e BROKER_ENDPOINTS="${BROKER_ENDPOINTS:-}" \
    -e SCENARIO="${SCENARIO_FILE}" \
    -e CARLA_HOST="${CARLA_HOST:-host.docker.internal}" \
    -e CARLA_PORT="${CARLA_PORT:-2000}" \
    -e DURATION_SECONDS="${DURATION_SECONDS:-30}" \
    -e SPAWN_POINTS="${SPAWN_POINTS:-1,88,105}" \
    -e DRIVE="${DRIVE:-0}" \
    -e SEED="${SEED:-7}" \
    -e SESSION_ID="${SESSION_ID:-}" \
    -e SESSION_GENERATION="${SESSION_GENERATION:-}" \
    -e SESSIONS_FILE="${SESSIONS_PATH}" \
    -e SPECTATOR="${SPECTATOR:-}" \
    -e EXPECT_MAP="${EXPECT_MAP:-Town10HD_Opt}" \
    "${IMAGE}"

echo "Run output: ${OUT}"
