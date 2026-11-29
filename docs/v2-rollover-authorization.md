# C5 backend rollover authorization HTTP v1

Ankit approved the durable claim design. Bayan's affected-owner review and
the joined three-vehicle acceptance remain pending. This API covers the
backend authorization boundary. Ingress owns the conditional Ditto write
and the readback that establishes durable activation.

## HTTP interface

Base path: `/internal/v2/rollover/v1/vehicles/{vehicleId}/authorizations`.
Registered IDs are `vehicle-001`, `vehicle-002`, and `vehicle-003`.
All requests carry an `Authorization: Bearer …` header. Configure a separate
credential per role and vehicle. The publisher can request and read decisions
for its own vehicle. Ingress can read, claim and confirm decisions for its own
vehicle. Use an authenticated server endpoint, with TLS required outside a
trusted loopback deployment. Keep this opt-in API off public ingress routes.

| Method and suffix | Caller | JSON body | Success |
|---|---|---|---|
| POST (base) | Publisher | `requestId`, `predecessor` | 201 new decision, 200 exact retry |
| GET `/{requestId}` | Publisher or ingress | None | 200 current decision |
| POST `/{requestId}/claim` | Ingress | `authorizationId` | 200 reserved decision or exact retry |
| POST `/{requestId}/confirm` | Ingress | `authorizationId`, `successor` | 200 activated decision or exact retry |

A session object has exactly `sessionId` (nonblank, unpadded string) and
`sessionGeneration` (integer 1 through 9007199254740991). The backend assigns
generation predecessor plus one and a fresh UUID session ID. Request and
authorization IDs are lowercase canonical UUIDs. Request IDs are scoped to
the vehicle. Operations are bound to
the vehicle in the path and to the authenticated role. JSON request objects
require exact fields and reject duplicate keys. The decision response contains
`vehicleId`, `requestId`, `authorizationId`, `predecessor`, `successor`,
`issuedAt`, `expiresAt` and `state`. Times are UTC ISO 8601. The authenticated
backend endpoint is the issuer. The URI version identifies the response schema.

HTTP 400 means malformed input, 401 missing or unrecognized credentials,
403 the credential belongs to another vehicle or role, 404 an unknown
vehicle or request, 409 a stale predecessor, conflicting reuse, conflicting
pending decision or invalid transition, 410 an expired unclaimed decision
at claim time, and 503 unavailable durable storage. GET and exact request
retries return expired decisions as `EXPIRED`.

## State and failure semantics

- `AUTHORIZED`: decision persisted; the predecessor is still current.
  The server clock must be strictly before `expiresAt` for a new claim.
  Default validity is 60 seconds. An expired unclaimed decision releases
  the vehicle slot without retiring the predecessor. Use a new request ID
  for a successor decision.
- `CLAIMED`: the backend has durably reserved this exact transition.
  The reservation survives restarts and expiry. Acquire it before attempting
  the conditional Ditto fence. Claim retries return the existing reservation.
- `ACTIVATED`: ingress has confirmed authoritative Ditto readback of the
  exact transition identity and successor. The confirmation body is ingress's
  authenticated attestation of that readback. The backend atomically records
  activation and advances its registered session. Confirming the same
  activation again is idempotent, including after later rollovers.
- `EXPIRED`: unclaimed at the deadline. Determined from the persisted deadline
  and server time. The backend records observed expiry so that a later clock
  correction cannot reopen the decision.

On uncertain ingress write, keep the claim and reload the authoritative Ditto
state. Confirm the same transition if committed. If the predecessor remains
current, reconcile and retry the same transition under the C5 conditional-write
rules. There is no automatic claim release or HTTP cancellation. If the
transition cannot be resolved with authoritative readback and retry, stop that
vehicle and reconcile with the owners before resuming. Publishers wait for
`ACTIVATED` and retain the original observation timestamps. C5 health receipts
still require actual observation persistence.

Use the approved generation-1 manifest to initialize the backend journal once.
Bind one journal to one deployment and keep it on durable local storage across
restarts. A missing journal prevents startup when the API is enabled.

## Deployment and ingress handoff

Use the [shared synthetic HTTP fixture](../tests/fixtures/v2/rollover/authorization.json)
to test the wire shapes. Production IDs and time bounds come from the
backend response. To initialize the private journal once, use the previously
approved #73 C5 manifest and a new path in a private, persistent directory:

```sh
umask 077
python - "$SDV_V2_SESSIONS_FILE" "$ROLLOVER_JOURNAL" <<'PY'
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, "integration/v2")
from prepare import unique_object, validate_sessions

manifest, journal = map(Path, sys.argv[1:])
sessions = validate_sessions(json.loads(manifest.read_text(), object_pairs_hook=unique_object))
with journal.open("x") as output:
    json.dump({"sessions": sessions, "decisions": {}}, output)
    output.flush()
    os.fsync(output.fileno())
directory = os.open(journal.parent, os.O_RDONLY)
try:
    os.fsync(directory)
finally:
    os.close(directory)
PY
```

Use a local filesystem that supports exclusive file locks, same-directory
atomic replacement and directory fsync. Run one backend owner per journal
and keep the file and its lock path on persistent storage. Disable the API
until initialization is complete. If storage fails, activation or issuance
may have committed before the client received a response. Restore the same
journal and retry with the original IDs. Never bootstrap a replacement
journal for a previously active deployment. Synchronize the backend UTC
clock before enabling authorization.

Add the following Spring configuration in the private runtime, and inject
the six distinct high-entropy tokens from local secrets. The TTL supports
positive durations up to ten minutes.

```yaml
sdv:
  v2:
    rollover:
      enabled: true
      journal: ${ROLLOVER_JOURNAL}
      ttl: 60s
      publisher-tokens:
        vehicle-001: ${ROLLOVER_PUBLISHER_001}
        vehicle-002: ${ROLLOVER_PUBLISHER_002}
        vehicle-003: ${ROLLOVER_PUBLISHER_003}
      ingress-tokens:
        vehicle-001: ${ROLLOVER_INGRESS_001}
        vehicle-002: ${ROLLOVER_INGRESS_002}
        vehicle-003: ${ROLLOVER_INGRESS_003}
```

1. The publisher retains its request UUID and predecessor across retries.
   Give ingress the vehicle and request ID over the deployment's control
   path. A supplied response or MQTT message carries no cutover authority.
2. Ingress makes its own authenticated GET to the configured backend, verifies
   the exact tuple against its current authoritative Ditto readback, and
   claims the authorization. Do not attempt a new write unless the response
   is `CLAIMED`. If the claim response is lost, retry it with the same IDs.
3. Persist the authorization ID with the successor fence in an ETag-protected
   Ditto write. On 412, timeout or restart, reload Ditto and reconcile
   against the same reservation. Retain the claim while the outcome is
   uncertain. If GET already returns `ACTIVATED`, reload the durable fence
   and avoid reapplying the transition.
4. Only after authoritative readback matches the authorization ID and successor
   tuple, POST confirmation with those values. If confirmation times out,
   repeat it with the same body. The publisher independently polls GET and
   proceeds only after `ACTIVATED`. The first successor observation and its
   persistence receipt follow the existing C5 requirements.

The backend trusts the scoped ingress principal's readback attestation.
The approved production control path for delivering request IDs to ingress,
Bayan's Ditto cutover and crash reconciliation, and measured capacity and
30-minute multi-rollover endurance require separate integration evidence.
