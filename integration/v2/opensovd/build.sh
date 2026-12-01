#!/bin/sh
set -eu

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
source_archive=$(realpath "${1:?supply the pinned upstream ZIP}")
revision=c52b062c6e8d3dcfe4be05583f233ee5a2ec9d3f
digest=cdc8c83d6d7b4ffc61ebdb571a58353a16f388c0d1a43b245655e0f46b684957
printf '%s  %s\n' "$digest" "$source_archive" | sha256sum -c -
stage=$(mktemp -d)
trap 'rm -r -- "$stage"' EXIT
unzip -q "$source_archive" -d "$stage"
source_tree="$stage/classic-diagnostic-adapter-$revision"
docker build --platform linux/amd64 --build-context "binding=$here" \
    -t sdv-opensovd-cda:local -f "$here/Dockerfile.cda" "$source_tree"
docker build --platform linux/amd64 --build-context "binding=$here" \
    -t sdv-opensovd-ecu:local -f "$here/Dockerfile.ecu" "$source_tree/testcontainer/ecu-sim"
