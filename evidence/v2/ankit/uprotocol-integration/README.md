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

Provide the approved archive and agree production addresses, protobuf field and
outcome mappings, and the authenticated backend and MQTT routes. Then verify a
real successful selected-vehicle health RPC for all three identities, unknown
and denied targets, correlation mismatch, and bounded deadlines with backend
and listener failures. Repeat with authoritative V2 data and record the joined
boundary. OpenSOVD remains separate.
