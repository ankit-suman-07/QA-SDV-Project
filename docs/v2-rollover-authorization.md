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
authorization IDs are lowercase canonical UUIDs. Operations are bound to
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
- `EXPIRED`: unclaimed at the deadline. Derived from the persisted decision
  and server time. It cannot subsequently be claimed once observed expired.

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
