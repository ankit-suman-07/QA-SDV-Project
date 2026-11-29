# V2 backend rollover authorization evidence

Baseline `1bfa7d6b72072f9f1865b0083102622a647d681b` includes #68 and #73.
Implementation checkpoint `366373a2c73a17a90d2bf2911bccc5f0b1bf105c`.
Ankit approved claiming before expiry and preserving the claim until authoritative
reconciliation. See the [HTTP contract and ingress handoff](../../../../docs/v2-rollover-authorization.md)
and [shared fixture](../../../../tests/fixtures/v2/rollover/authorization.json).
Affected-owner review is pending.

## Checks

From `backend/`, with the existing Java 21 JDK at
`~/.local/share/qa-sdv-v1/runtime/jdk21`:

| Command | Boundary and observed result |
|---|---|
| `bash mvnw -o -q -Dtest=RolloverTest test` | Exit 0, 5 focused store and Spring MVC component tests. Durable claim across expiry/restart, exact confirmation, conflicting predecessor and concurrent requests, invalid generation, authenticated roles, vehicle isolation, fail-closed startup and opt-in settings. |
| `bash mvnw -o -q test` | Existing backend regression and rollover tests, using local HTTP fixtures. Exit 0 outside the sandbox, 237 tests before the additional opt-in configuration test. |
| From repository root, `python -B -m scripts.v2_dev.check` | Exit 0, 28 synthetic JSON files and 8 tests. |
| From repository root, `git diff --check` | Exit 0. |

The initial test-first attempt could not compile with the host's runtime-only
Java installation. Switched to the existing Java 21 JDK. The first full suite
attempt inside the sandbox could not bind loopback sockets or attach Mockito's
test agent. The same suite passed outside the sandbox. No dependency
installation or full-stack startup was needed.

## Integration still pending

The backend stores a scoped ingress attestation after authoritative Ditto
readback. It has no Ditto write path. Bayan owns claim acquisition before
writing, authorization-ID binding in the durable fence, readback and 412/timeout
reconciliation. Leave an uncertain claim reserved and retry or reconcile it
before requesting another successor. Publishers poll activation separately
from C5 health receipts. The deployment control path for notifying ingress,
the three-vehicle live run and 30-minute endurance acceptance remain pending.
