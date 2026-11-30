# V2 uProtocol health RPC handoff

Status: archive received and verified. Ankit approved the implementation direction
on November 30, 2026. Redistribution permission and affected-owner review are
pending. Baseline: `92594b40f70e374793743691a74b36f6d0422623`.

The [native probe evidence](../evidence/v2/task-1/uprotocol-feasibility.md)
establishes fixture RPC using up-rust 0.9.0, up-transport-mqtt5 0.4.0 and
Mosquitto 2.0.23. Its `bayan.probe` authority and wrapper strings are fixture inputs.

## Production addressing

| Vehicle | GetVehicleHealth method URI | Caller source URI | Broker principals |
|---|---|---|---|
| vehicle-001 | `up://sdv.diagnostics/A001/1/A0` | `up://sdv.diagnostics/B001/1/0` | `diag-client-001`, `diag-server-001` |
| vehicle-002 | `up://sdv.diagnostics/A002/1/A0` | `up://sdv.diagnostics/B002/1/0` | `diag-client-002`, `diag-server-002` |
| vehicle-003 | `up://sdv.diagnostics/A003/1/A0` | `up://sdv.diagnostics/B003/1/0` | `diag-client-003`, `diag-server-003` |

Use entity major version 1, method resource ID 0x00A0 and caller entity resource
0. Bind each listener to its method and caller source. Check that the receiving
identity, request sink, request vehicle and projected vehicle agree before
returning a response.

## Protobuf binding

Use proto3 package `sdv.diagnostics.v1`. Preserve field presence for nullable
backend values. Use strings for project status and fault codes so new codes can
pass through unchanged.

| Message | Fields by tag |
|---|---|
| GetVehicleHealthRequest | 1 string vehicle_id, 2 optional string action_id, 3 optional string trace_id |
| GetVehicleHealthResponse | 1 string vehicle_id, 2 optional string health_status, 3 string availability, 4 ActiveFaults active_faults, 5 optional string recovery_state, 6 optional string recovery_started_at, 7 optional string source_timestamp, 8 string request_id, 9 optional string action_id, 10 optional string trace_id, 11 optional bool source_silent, 12 optional string last_event_id |
| ActiveFaults | 1 repeated string codes |

An absent ActiveFaults message represents a null upstream field. A present
message with zero codes represents an empty upstream list. Action and trace IDs
are optional as a pair. Echo them without using them for authorization.
Populate request_id from the native request UUID. Verify that the response
envelope reqid matches that UUID and record the distinct response envelope ID
during wire verification.

## Deployment and permissions

Run the native diagnostic service opt-in on the trusted x86-64 Fedora integration
host. Reuse the locked Rust/MQTT 5 dependency versions and use x86-64-compatible
build inputs. Reuse the [isolated TLS broker](../integration/v2/README.md)
and its local trust anchor with server verification enabled. Give each caller
write access only to its request route and read access only to its reply route.
Give each matching service identity the inverse permissions. Derive and confirm
the exact MQTT filters from the pinned SDK with positive and cross-target denied
tests before enabling the service. Preserve all existing telemetry ACL entries.

Keep the Spring state route on the trusted host's local network boundary
(`SERVER_ADDRESS=127.0.0.1` for a host process). The controller has no
request-level authorization. The TLS broker identities gate diagnostic callers
and the service must not expose a separate HTTP listener. The existing
Ditto reader credential remains backend-only. Store broker passwords and the
trust configuration in the external runtime directory. Do not enable the
service with a publicly reachable state endpoint.

## Authoritative read and response semantics

The existing backend read boundary is `GET /api/v2/vehicles/{vehicleId}/state`.
Use the following vehicle keys for routing after native URI allocation:

| Vehicle key | Backend state path | Ditto Thing |
|---|---|---|
| `vehicle-001` | `/api/v2/vehicles/vehicle-001/state` | `sdv:vehicle-001` |
| `vehicle-002` | `/api/v2/vehicles/vehicle-002/state` | `sdv:vehicle-002` |
| `vehicle-003` | `/api/v2/vehicles/vehicle-003/state` | `sdv:vehicle-003` |

Preserve backend availability, last-known health, active faults, recovery and
silence state, original source timestamp and observation identity. A known
vehicle without a trusted snapshot returns `UNAVAILABLE` with null observation
fields. A trusted aged snapshot can retain last-known values. Unknown vehicle
returns 404. The current Ditto reader handles a missing snapshot, rejected
snapshot, upstream HTTP error and transport failure through the same empty
result. If native RPC must surface those upstream failures separately, agree
on a read boundary that exposes the distinction while preserving the public
projection. The RPC can separately observe failure to reach Spring Boot.

Use a configurable end-to-end deadline of **1,500 ms** initially, with no
automatic retry. Bound the Spring read by the remaining request budget, including
connection and body reads. Map malformed requests to InvalidArgument, denied
sources to PermissionDenied where the server receives the request, and unknown
vehicles to NotFound. An unreachable Spring service maps to Unavailable and
elapsed budget maps to DeadlineExceeded. Broker connection failure is a client
transport error. A connected broker with a stopped listener can yield
DeadlineExceeded. An HTTP 200 projection with UNAVAILABLE stays a successful
RPC carrying that availability.

## Verification sequence

1. Reproduce the archived fixture RPC and confirm the request ID, response
   correlation and listener-down deadline.
2. Add failing tests for three vehicle mappings, mismatched target and
   correlation, empty and stale projections, denied access, unavailable
   service, and budget exhaustion. Connect the native handler to the protected
   read boundary and rerun against a deterministic upstream substitute.
3. Exercise the real broker with distinct scoped principals and a running
   backend. Verify successful and denied routes, then repeat with authoritative
   joined V2 twin data for acceptance. Capture the transport, application IDs
   and source observation identity without credentials.

[Checkpoint evidence](../evidence/v2/ankit/uprotocol-integration/README.md)
