#!/usr/bin/env bash
# Prepare the local runtime, then hand ownership to the V2 demo launcher.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
fail() { printf 'V2 demo: %s\n' "$*" >&2; exit 1; }

case "${1:-}" in
    --stop) [[ $# == 1 ]] || fail "usage: $0 [--stop]" ;;
    "") [[ $# == 0 ]] || fail "usage: $0 [--stop]" ;;
    *) fail "usage: $0 [--stop]" ;;
esac

[[ "$(uname -s)" == Linux ]] || fail "a Linux host is required"
for tool in realpath flock; do
    command -v "$tool" >/dev/null || fail "install $tool and retry"
done
if [[ "${1:-}" == --stop ]]; then
    exec bash scripts/v2-synthetic-demo.sh down
fi

for tool in docker git curl openssl awk nohup; do
    command -v "$tool" >/dev/null || fail "install $tool and retry"
done
docker compose version >/dev/null || fail "install Docker Compose v2 and retry"
docker info --format '{{.ServerVersion}}' >/dev/null || fail "start Docker and check access for this user"

state="$(realpath -m "${SDV_DEMO_STATE:-${XDG_STATE_HOME:-$HOME/.local/state}/qa-sdv-synthetic-demo}")"
prepared="${SDV_PREPARED_RUNTIME:-$HOME/.local/share/qa-sdv-v1/runtime}"
case "$state" in
    "$PWD"|"$PWD"/*) fail "set SDV_DEMO_STATE outside the checkout" ;;
esac
umask 077
mkdir -p "$state"
export SDV_DEMO_STATE="$state"
if [[ -f "$state/active" ]]; then
    fail "this state directory has an active run. Use ./run-v2-demo.sh --stop before restarting"
fi
exec 8>"$state/bootstrap.lock"
flock -n 8 || fail "another demo is preparing this state directory"

jdk21() { [[ -x "$1/bin/javac" ]] && [[ "$("$1/bin/javac" -version 2>&1)" =~ ^javac\ 21(\.|$) ]]; }
if [[ -z "${JAVA_HOME:-}" ]]; then
    if jdk21 "$prepared/jdk21"; then
        JAVA_HOME="$prepared/jdk21"
    elif javac_path="$(command -v javac)" && jdk21 "$(dirname "$(dirname "$(realpath "$javac_path")")")"; then
        JAVA_HOME="$(dirname "$(dirname "$(realpath "$javac_path")")")"
    else
        fail "install a JDK 21 or set JAVA_HOME to its location"
    fi
fi
jdk21 "$JAVA_HOME" || fail "JAVA_HOME must point to a JDK 21"
export JAVA_HOME

if [[ -z "${SDV_DEMO_PYTHON:-}" ]]; then
    SDV_DEMO_PYTHON="$state/python/bin/python"
    if [[ ! -x "$SDV_DEMO_PYTHON" ]]; then
        if command -v uv >/dev/null; then
            uv venv --python 3.12 "$state/python"
        elif command -v python3.12 >/dev/null; then
            python3.12 -m venv "$state/python"
        else
            fail "install uv or Python 3.12 with venv and retry"
        fi
    fi
    if ! "$SDV_DEMO_PYTHON" -c 'import rfc8785, paho.mqtt, kuksa_client, apache_beam, jsonschema' >/dev/null 2>&1; then
        if command -v uv >/dev/null; then
            uv pip install --python "$SDV_DEMO_PYTHON" -r scripts/v2_synthetic_demo/requirements.txt
        else
            "$SDV_DEMO_PYTHON" -m pip install -r scripts/v2_synthetic_demo/requirements.txt
        fi
    fi
fi
[[ -x "$SDV_DEMO_PYTHON" ]] || fail "SDV_DEMO_PYTHON must point to an executable interpreter"
export SDV_DEMO_PYTHON

if [[ -z "${DITTO_SOURCE:-}" ]]; then
    if [[ -f "$prepared/ditto-source/deployment/docker/docker-compose.yml" ]]; then
        DITTO_SOURCE="$prepared/ditto-source"
    else
        DITTO_SOURCE="$state/ditto-source"
        if [[ ! -e "$DITTO_SOURCE" ]]; then
            git clone --branch 3.8.4 --depth 1 https://github.com/eclipse-ditto/ditto.git "$DITTO_SOURCE"
        fi
    fi
fi
[[ -f "$DITTO_SOURCE/deployment/docker/docker-compose.yml" ]] || fail "DITTO_SOURCE must point to a Ditto 3.8.4 checkout"
[[ "$(git -C "$DITTO_SOURCE" rev-parse HEAD)" == 5dbb05e6294e5ac0103506102baff9eab755d180 ]] ||
    fail "DITTO_SOURCE must use the documented Ditto 3.8.4 revision"
export DITTO_SOURCE

if [[ -z "${SDV_DEMO_RPC_IMAGE:-}" ]]; then
    for image in sdv-vehicle-health-rpc:local sdv-vehicle-health-rpc:840ccc3; do
        if docker image inspect "$image" >/dev/null 2>&1; then
            export SDV_DEMO_RPC_IMAGE="$image"
            break
        fi
    done
fi
if [[ -z "${SDV_DEMO_SOVD_HANDOFF:-}" && -f "$prepared/opensovd-handoff/SHA256SUMS.txt" ]]; then
    export SDV_DEMO_SOVD_HANDOFF="$prepared/opensovd-handoff"
fi
if [[ -z "${SDV_DEMO_RPC_IMAGE:-}" ]]; then
    echo "uProtocol unavailable (no prepared RPC image)."
fi
if [[ -z "${SDV_DEMO_SOVD_HANDOFF:-}" ]]; then
    echo "OpenSOVD unavailable (no prepared handoff)."
fi
echo "Kanto managed restart is unavailable in this launcher (no V2 lifecycle executor configured)."

exec 8>&-
exec bash scripts/v2-synthetic-demo.sh up
