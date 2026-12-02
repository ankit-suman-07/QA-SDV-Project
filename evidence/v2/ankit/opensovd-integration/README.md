# V2-06 OpenSOVD integration evidence

Implementation `1a3df86e1ee34f3a296d6728677cd01896db960f`.
Base `654e9c8664327890fd3d5a7bfa67bf988370c819` includes merged #79.
Upstream Eclipse classic-diagnostic-adapter revision
`c52b062c6e8d3dcfe4be05583f233ee5a2ec9d3f`.

## Verified inputs and dependencies

- External Bayan handoff ZIP SHA-256
  `6a809ab2be5e15fc7e877df86ec6969ad16819c2046b09eb9199bdfe3d91527d`.
  The external digest and all 52 internal entries verified. The original
  archive remains in the handoff directory and the extracted assets remain
  outside Git.
- Official upstream CDA ZIP SHA-256
  `cdc8c83d6d7b4ffc61ebdb571a58353a16f388c0d1a43b245655e0f46b684957`.
  Verified against the archived reproduction record. The build retains the
  upstream Cargo.lock and uses `cargo build --locked`. The local extensions
  use runtime credentials and add only the two project DTC descriptors when
  absent from the MDD. Upstream Apache-2.0 LICENSE and NOTICE are included
  with the build sources and runtime images. The archived MDDs remain
  unchanged with their adjacent notices.
- The CDA image built on Fedora x86-64 with Rust 1.94.0 and the pinned
  Debian bookworm builder and runtime in `Dockerfile.cda`. Verified image ID
  `sha256:baa151451675aea01d0219a20bf17996bb9814098325b8f830141b4ed056031f`
  reported `linux/amd64`.
- The unchanged upstream ECU simulator built with Gradle 8.14.3 and Eclipse
  Temurin 21.0.9+10 on amd64. The build uses upstream project configuration
  and the pinned container images. The Gradle dependency graph has upstream
  version constraints, with no claim of byte-identical resolution across
  builds. Verified image ID
  `sha256:64dfb3641e991043a9f5f3c9305f4ff33693f312677a0ea2945aea52cc5228c8`
  reported `linux/amd64`.

## Focused verification and reproduction

Run from the repository root. Choose six consecutive unused loopback ports
on the integration host.

```sh
(cd "$HANDOFF_DIRECTORY" && sha256sum -c Bayan-Phase-V2-Native-Diagnostics-Handoff-2026-11-30.zip.sha256)
(cd "$EXTRACTED_HANDOFF" && sha256sum -c SHA256SUMS.txt)
curl -fL https://codeload.github.com/eclipse-opensovd/classic-diagnostic-adapter/zip/c52b062c6e8d3dcfe4be05583f233ee5a2ec9d3f -o "$UPSTREAM_CDA_ZIP"
sh integration/v2/opensovd/build.sh "$UPSTREAM_CDA_ZIP"
PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s integration/v2/opensovd -p test_service.py
PYTHONDONTWRITEBYTECODE=1 python integration/v2/opensovd/verify_native.py --handoff "$EXTRACTED_HANDOFF" --first-port 21270
git diff --check
```

The focused Python suite first failed at the missing adapter import and then
passed five tests after implementation. It checks the three bindings,
per-vehicle caller scope, retained fault metadata, unavailable data and failure
on disagreement between the Spring snapshot and native fault collection.
The repository test-driven development guidance was used before adding the
adapter. The V2 verification-before-completion skill guided exact-revision
and runtime evidence.

The first native run could not read the private mounted configuration
because the capability-dropped CDA ran as a different UID. The runtime now
binds it to the host runtime owner's UID/GID and uses private writable
container storage at `/tmp/cda-storage`. The MDD mount stays read-only.
The next run reached all three native successful cases before the harness
failed to parse the HTTP server's HTML unsupported-method response.
The harness now reads JSON only when the response declares JSON.

## Measured native component results

The final verification command exited 0 using the two images listed above,
six loopback ports starting at 21270 and a 2.0 s adapter deadline.
The [sanitized responses](native-responses.jsonl) include ECU recordings
and the stopped-ECU CDA response. Each successful read recorded UDS
`19 02 01` on the selected simulated ECU. The three private Compose
projects were removed and no test containers remained.

| Target | Spring projection | CDA active collection |
|---|---|---|
| vehicle-001 | AVAILABLE, HEALTHY | HTTP 200, empty |
| vehicle-002 | AVAILABLE, WARNING obstruction | HTTP 200, F1D001, testFailed, mask 29 |
| vehicle-003 | STALE, CRITICAL sensor failure, RECOVERING | HTTP 200, F1D002, testFailed, mask 29 |

- The gateway preserved Spring source timestamp, event identity, availability
  and recovery state. A subsequent healthy snapshot removed the older
  obstruction DTC and the native collection became empty.
- The project endpoint returned 401 for missing and invalid bearers, 403
  for a valid bearer from another vehicle, and 404 for an unregistered
  target. The unsupported DELETE returned 501. CDA refused invalid credentials
  and a JWT signed by another vehicle's instance.
- Spring UNAVAILABLE returned HTTP 503. A delayed state read returned
  HTTP 504 after 2.004 s.
- With vehicle-001's simulator stopped, its native CDA returned HTTP 504
  with `not-responding`. Its project read returned HTTP 502, and vehicle-002
  stayed readable.

## Joined acceptance pending

The harness uses the real CDA and simulated ECUs with controlled HTTP inputs
matching the Spring API. For joined verification, connect the adapter to the
actual Spring service after the approved three-vehicle telemetry run is
available. Compare each authenticated diagnostic response with the same
vehicle's Spring event and source timestamp. Record healthy, both supported
faults, retained recovery, unavailable data and per-vehicle isolation. Obtain
affected-owner review. The deployment changes no existing V1, V2 telemetry
or uProtocol routes.

[Mapping and deployment guide](../../../../docs/v2-opensovd-faults.md)
