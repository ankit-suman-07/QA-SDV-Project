# V2-06 uProtocol integration checkpoint

Baseline and tested production tree: `92594b40f70e374793743691a74b36f6d0422623`.
The branch adds documentation only. The production RPC is blocked on the
approved Rust archive and the decisions in the
[health RPC handoff](../../../../docs/v2-uprotocol-health-rpc.md).

## Recorded checks

| Check | Result | Boundary |
|---|---|---|
| Tracked native source and lockfile search | No Rust Cargo manifest or lockfile in the checkout. The reproduction record locates the probe in a restricted archive. | Repository inspection |
| Native tool and Docker image checks | No `cargo` or `rustc` on PATH. The local image inventory includes Mosquitto 2.0.23. No matching Rust or uProtocol image was listed. | Runtime inventory. No services started. |
| V2 backend tests below | Exit 0. Four passed, zero failures, errors or skips. | Existing Spring backend with a local HTTP substitute for Ditto. |
| Prior native record | Healthy and fault fixture exchanges with matching native request IDs. Listener stopped with broker still running yielded DeadlineExceeded at 1,506 ms for a 1,500 ms TTL. | Historical ARM64 fixture-backed Rust/MQTT 5 probe. Reused as evidence. |

Executed from `backend/` with the existing local JDK 21 and cached Maven
dependencies in offline mode:

```sh
JAVA_HOME=/home/ankitsuman/.local/share/qa-sdv-v1/runtime/jdk21 \
  bash mvnw -o -q \
  '-Dtest=V2FleetProjectionTest#listsExactlyThreeAndPreservesIdentityAndRecovery+freshnessIsDerivedAtExactBoundaries+malformedMissingAndFailedReadAreIsolated+preservesLastAcceptedObservationAndCriticalFaultAfterRecoveryReset' test
```

The tests cover registered vehicle selection, freshness boundaries, fault and
recovery preservation, and per-vehicle isolation on malformed, missing, and
failed reads. Read failure is represented by the unavailable projection in
the current API. The checks exercise no new RPC code. Repository verification
guidance was used to record the boundary and gaps. Test-first implementation
starts once the native inputs and decisions listed in the handoff are available.

## Acceptance still pending

At the original checkpoint, obtain the approved archive and agree production addresses, protobuf field and
outcome mappings, and the authenticated backend and MQTT routes. Then verify a
real successful selected-vehicle health RPC for all three identities, unknown
and denied targets, correlation mismatch, and bounded deadlines with backend
and listener failures. Repeat with authoritative V2 data and record the joined
boundary. OpenSOVD remains separate.


## November 30 handoff verification

The branch resumed at `235a330545702c7016a7655c59b548c997d5c4d1`.
Production Java and telemetry files are unchanged from the baseline above.

The original `Bayan-Phase-V2-Native-Diagnostics-Handoff-2026-11-30.zip` and
its sidecar remain in the supplied handoff directory. The ZIP SHA-256 is
`6a809ab2be5e15fc7e877df86ec6969ad16819c2046b09eb9199bdfe3d91527d`.
Checks performed on Fedora x86-64:

```sh
archive_dir="$HOME/Desktop/SDV/native-diagnostics-handoff"
archive=Bayan-Phase-V2-Native-Diagnostics-Handoff-2026-11-30.zip
(cd "$archive_dir" && sha256sum -c "$archive.sha256")
handoff=$(mktemp -d /tmp/sdv-native-handoff.XXXXXX)
unzip -q "$archive_dir/$archive" -d "$handoff"
(cd "$handoff" && sha256sum -c SHA256SUMS.txt)
```

Both checksum commands exited 0. The internal manifest verified all 52
entries. Its source manifest identifies the original fixture as
`uprotocol-native-rpc-2026-11-17`. The supplied Rust source SHA-256 is
`6df5895da0be938b0250f7be5b2a5eceaacae8037cfddbd1a3108fbdcecee085`.
The original probe uses up-rust 0.9.0, up-transport-mqtt5 0.4.0, Tokio
1.45.1, async-trait 0.1.89, protobuf 3.7.2 and Mosquitto 2.0.23.
Its Dockerfile uses Rust 1.94.0-bookworm and the archived verification
reported rustc 1.94.1 on Linux AArch64.

The handoff README requests confirmation before broader distribution and
supplies no standalone license for the Rust probe. The archived payload
remains outside Git. The repository MIT license does not establish permission
for the separately supplied source. Obtain Bayan's redistribution terms
covering the probe and derivatives before pushing the adapted implementation.

The four focused Spring tests above were rerun. The first invocation exited 1
because the sandbox denied the HTTP substitute socket bind. The same command
with local socket access exited 0 with four tests, zero failures, errors or
skips. This verifies existing backend behavior against the HTTP substitute.

Docker listed Mosquitto 2.0.23 locally and no Rust image. Neither cargo nor
rustc was on PATH. The following registry inspection exited 1 with manifest
verification failed:

```sh
timeout 20 docker manifest inspect rust:1.94.0-bookworm@sha256:6ae102bdbf528294bc79ad6e1fae682f6f7c2a6e6621506ba959f9685b308a55
```

A native component rerun remains pending a verified x86-64 builder and
implementation. The archived healthy, fault and timeout measurements are
historical. Per-target TLS ACLs, native envelope correlation, controlled
backend cases and joined CARLA acceptance remain unverified. Affected-owner
review is pending. The repository verification-before-completion skill
guided this record of checks and limits.


## Permission and x86-64 adaptation

Ankit confirmed on November 30, 2026 that Bayan granted permission to adapt
the supplied Rust probe and commit it and its derivatives to the team repository.
The permission applies to that repository. The original probe has no standalone
license notice in the archive. This record does not infer a broader license grant
from the repository's MIT license. up-rust 0.9.0 and up-transport-mqtt5 0.4.0
declare Apache-2.0 in their pinned crate metadata. Cargo pulls dependency source
under the upstream terms. The branch preserves the archive separately and
attributes the adapted program to the original fixture source.

The locked build uses the x86-64 selection of
`rust:1.94.0-bookworm@sha256:365468470075493dc4583f47387001854321c5a8583ea9604b297e67f01c5a4f`.
Its compiler identified as rustc 1.94.0, commit
`4a4ef493e3a1488c6e321570238084b38948f6db`, host
`x86_64-unknown-linux-gnu`. Existing resolved registry package versions and
checksums were preserved. Tokio signal support added signal-hook-registry
1.4.8. The typed bindings are generated by the existing pinned
protobuf-codegen 3.7.2. The HTTP projection uses versions already in the
supplied lockfile.
