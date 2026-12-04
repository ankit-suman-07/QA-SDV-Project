#!/usr/bin/env bash
set -euo pipefail
role=$1
vehicle=$2
shift 2
[[ "$vehicle" =~ ^vehicle-00[123]$ ]]
case "$role" in
    query) principal="diag-client-${vehicle##*-}"; options=(--rm) ;;
    serve) principal="diag-server-${vehicle##*-}"; options=(-d --name "$V2_PROJECT-rpc-${vehicle##*-}") ;;
    *) exit 2 ;;
esac
exec docker run "${options[@]}" --pull never --network host --user "$(id -u):$(id -g)" \
    -v "$V2_RUNTIME/mqtt/server.crt:/tls/server.crt:ro" \
    -v "$V2_RUNTIME/secrets/$principal:/secrets/$principal:ro" \
    -e "SDV_DIAG_MQTT_URI=ssl://127.0.0.1:$V2_MQTT_PORT" \
    -e SDV_DIAG_MQTT_CA=/tls/server.crt -e SDV_DIAG_SECRET_DIR=/secrets \
    -e SDV_DIAG_BACKEND_PORT=8086 \
    "$SDV_DEMO_RPC_IMAGE" "$role" "$vehicle" "$@"
