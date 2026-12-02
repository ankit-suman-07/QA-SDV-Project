#!/bin/sh
set -eu
umask 077

: "${V2_RUNTIME:?set V2_RUNTIME to a new absolute directory outside Git}"
case "$V2_RUNTIME" in
    /*) ;;
    *) exit 2 ;;
esac
root=$(git rev-parse --show-toplevel)
runtime=$(realpath -m "$V2_RUNTIME")
case "$runtime/" in
    "$root/"*) echo "Choose a runtime outside the checkout" >&2; exit 2 ;;
esac
if git -C "$(dirname "$runtime")" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    echo "Choose a runtime outside Git" >&2
    exit 2
fi

mkdir "$runtime"
mkdir "$runtime/mqtt" "$runtime/broker-data" "$runtime/secrets" "$runtime/outboxes"
set -- c5-ingress adapter-vehicle-001 adapter-vehicle-002 adapter-vehicle-003 \
    producer-vehicle-001 producer-vehicle-002 producer-vehicle-003
if [ "${SDV_ENABLE_NATIVE_DIAGNOSTICS:-0}" = 1 ]; then
    for vehicle in 001 002 003; do
        set -- "$@" "diag-client-$vehicle" "diag-server-$vehicle"
    done
fi
for service do
    openssl rand -hex 24 > "$runtime/secrets/$service"
    printf '%s:%s\n' "$service" "$(cat "$runtime/secrets/$service")" >> "$runtime/mqtt/passwords"
done
docker run --rm --network none --user "$(id -u):$(id -g)" \
    -v "$runtime/mqtt:/runtime" --entrypoint mosquitto_passwd eclipse-mosquitto:2.0.23 \
    -U /runtime/passwords

openssl req -x509 -newkey rsa:3072 -nodes -days 14 \
    -subj '/CN=QA SDV V2 loopback MQTT' \
    -addext 'subjectAltName=DNS:localhost,IP:127.0.0.1' \
    -keyout "$runtime/mqtt/server.key" -out "$runtime/mqtt/server.crt"

for service in c5-ditto c5-backend; do
    openssl rand -hex 24 > "$runtime/secrets/$service"
    hash=$(openssl passwd -apr1 -stdin < "$runtime/secrets/$service")
    printf '%s:%s\n' "$service" "$hash" >> "$runtime/ditto.htpasswd"
done
# The nginx worker reads this hash file. The host parent stays mode 0700.
chmod 644 "$runtime/ditto.htpasswd"
