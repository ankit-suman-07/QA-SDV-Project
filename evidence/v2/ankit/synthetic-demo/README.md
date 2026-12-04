# CARLA-free V2 rehearsal

The live run used implementation `8c3670c96c3076d63298e8f5b4b394d12942a439`
on base `61c79477c79c5bff4caa32d71748df8f92205aae`. Sensor observations
were synthetic. KUKSA 0.7.0, the Velocitas V2 producer, Mosquitto 2.0.23
with TLS, C5 ingress, Ditto 3.8.4, Spring Boot built from the checkout,
and the frontend were running components. The bounded Beam run used
CPython 3.12, DirectRunner 2.78.0, and jsonschema 4.26.0. The native
test used image `sdv-vehicle-health-rpc:840ccc3` and the verified Bayan
handoff with the prepared local CDA and DoIP ECU images.

## Commands

```sh
export SDV_DEMO_STATE=/tmp/qa-sdv-synthetic-run
export SDV_DEMO_PYTHON=/tmp/qa-sdv-synthetic-python/bin/python
export SDV_DEMO_RPC_IMAGE=sdv-vehicle-health-rpc:840ccc3
export SDV_DEMO_SOVD_HANDOFF=/tmp/qa-sdv-synthetic-sovd
bash scripts/v2-synthetic-demo.sh up
bash scripts/v2-synthetic-demo.sh down
```

The isolated runtime directory contains secrets and is excluded from the
evidence. Only these checked-in artifacts are intended for sharing. See the
[launcher guide](../../../../scripts/v2_synthetic_demo/README.md) for portable
paths and setup.

## Results

| Check | Observed result | Artifact |
|---|---|---|
| Three vehicles and six telemetry fields | All three AVAILABLE and HEALTHY. Speed, front LiDAR, battery, coolant temperature, coolant pressure, and front-left tire pressure populated with synthetic provenance. | [API, Ditto and diagnostics results](results.json) |
| Targeted injection and clearance | vehicle-002 became CRITICAL with LiDAR obstruction. Inject and clear reached SUCCEEDED with matching action and trace identifiers and persisted history. Fresh source data drove observed recovery. | [Scenario ground truth](scenario-ground-truth.jsonl), [API results](results.json) |
| Sensor failure, dropout and isolation | vehicle-002 reported LiDAR sensor failure, recovered, propagated a silence revision during dropout, became STALE with the same last observation ID, and resumed with a fresh observation. Peers remained healthy in polling and the captured health stream. | [Capture](capture.jsonl), [API results](results.json) |
| Native diagnostics | uProtocol returned distinct request and response IDs and the selected vehicle’s health in 43 ms in both tested states. OpenSOVD returned an empty collection when healthy and DTC F1D001 during obstruction. | [API results](results.json), [OpenSOVD log excerpt](opensovd-excerpt.txt) |
| Beam and runtime measurements | 174 unique MQTT health events and one status revision in 16.366 s. Per-vehicle health counts 65, 44 and 65. Parser and validation rejects both zero. Source-to-MQTT-observer median 78, 82 and 79 ms, maxima 131, 136 and 138 ms, in vehicle order. | [Beam summary](summary.json), [analytics details](analytics-details.json), [container resource sample](container-resources.txt) |

The observer and synthetic source ran on the same host. Latency above
measures source timestamp to broker observer receipt. The verifier checked
that the sampled backend states and three Ditto twin event IDs appear on
MQTT. Beam measured the observed stream and received no persistence receipt
or status-readback sidecar, so its persistence coverage remains unknown.
The source published at 4 Hz per vehicle. Ditto used the demo's increased
memory and Thing size settings, with search disabled. This bounded run did
not establish a long-session performance guarantee or a live rollover.

The existing V2 Kanto preflight is an offline descriptor. The prepared
Kanto artifacts here were for V1 and container-management.service was inactive.
A V2 image and lifecycle executor with
reviewed bindings were unavailable, so managed restart is unverified.
The CARLA-backed acceptance run remains separate.

## Focused checks

- Provider test plus Beam boundary suite. Exit 0, 10 passed.
- Provider test plus Beam analytics suite. Exit 0, 13 passed and 8 subtests.
- Bash syntax and Git whitespace checks passed.
- The preliminary launcher used the wrong fleet health JSON property. The
  real pipeline nevertheless served data. The final launcher checks
  `healthStatus`. The preliminary Beam run rejected the recorded scope.
  The final implementation accepts recorded captures with an implementation
  SHA and preserves the channel validation.
- Frontend contract suite `npm test`. Exit 0, 19 passed.

## Restart and browser

The second isolated run reused the checked-out implementation and generated a
new session for each vehicle. Chromium 159 verified the Fleet roster, six
synthetic provenance labels for each selected vehicle, succeeded Diagnostics
history, both native reads, and the recorded MQTT summary in Performance &
Testing. The separate longitudinal measurement cards were left pending.
[Browser checks](browser-check.txt) · [Fleet](fleet.png) · [Vehicles](vehicles.png) ·
[Diagnostics](diagnostics.png) · [Performance & Testing](performance.png)

At follow-up the three vehicles were AVAILABLE at frame 107 with source age
311 ms as of the generated fleet response. Startup also ran the full verifier
against the fresh session. [Follow-up snapshot](fleet-followup.json) ·
[Second run manifest](restart-manifest.json) · [Lifecycle and gateway checks](lifecycle.txt)

## PR #96 root launcher review

From the repository root, run `./run-v2-demo.sh`, open
`http://localhost:3000/`, and stop with `./run-v2-demo.sh --stop`.
The review used a clean persistent demo state directory, with no Python,
JDK, RPC-image, or Ditto environment overrides. The wrapper created a
Python 3.12 environment, detected the prepared JDK and pinned Ditto checkout
and selected the cached RPC image. The existing OpenSOVD handoff was
checksum-verified and unpacked into persistent state, then passed via
`SDV_DEMO_SOVD_HANDOFF`. The runtime launcher did not load dependencies
from the previous rehearsal's temporary directories.

The first wrapper rehearsal completed the live verifier and reported the
dashboard URL, but immediate restart failed in the port preflight. Linux
still held closed connections in TIME_WAIT on ports including 3000 and 8086.
The corrected preflight probes with the same address reuse as the real
listeners. A focused loopback check verified that an unrelated active
listener is still rejected and a closed connection can be reused.

The prepared host supplied JDK 21, Docker Compose and Ditto. The fallback
Ditto clone was outside the live rehearsal. Kanto managed restart remained
unconfigured and the root launcher reported it explicitly.

The fixed implementation, `76a5a99267622d17305a23e328734c33f3625da8`,
passed two consecutive wrapper launches. They used fresh vehicle sessions
under runs `qa-sdv-synthetic-2a02c3683a04` and
`qa-sdv-synthetic-cdc9101146f9`. In each run the verifier asserted six
synthetic telemetry fields per vehicle, obstruction and clear outcomes,
sensor failure and recovery, source silence and staleness, peer isolation,
and the MQTT-to-Ditto event correlation. Native uProtocol and OpenSOVD
passed, including the obstruction DTC F1D001. Beam observed 177 and 184
unique MQTT health events, respectively, with one status revision in each
run and zero parser or validation rejects. Chromium on the second run
verified all four pages and read the native results through Diagnostics.
[Browser check output](pr96-browser.txt)

An active second launch was declined and preserved the original state pointer.
The immediate launch after shutdown succeeded. The gateway rejected a
foreign-origin diagnostic POST with HTTP 403. Two final stops exited zero
and cleared the active pointer. All pre-existing container IDs and Docker
volumes were present afterward. Demo volumes were retained.
