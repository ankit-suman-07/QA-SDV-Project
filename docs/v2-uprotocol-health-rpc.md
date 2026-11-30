# V2 uProtocol health RPC handoff

Status: awaiting the native probe bundle and production binding decisions.
Baseline: `92594b40f70e374793743691a74b36f6d0422623`.

The scoped operation is one selected-vehicle health request/response over native
uProtocol. [V2-C6 and C7](v2-interface-contracts.md#v2-c6-api-fleet-and-diagnostics)
govern data semantics and permissions. [Native probe evidence](../evidence/v2/task-1/uprotocol-feasibility.md)
establishes broker-backed RPC with `up-rust 0.9.0`,
`up-transport-mqtt5 0.4.0`, and Mosquitto 2.0.23. The only recorded method
address is the fixture URI `up://bayan.probe/A001/1/A0`. The repository
contains an earlier Java serialization path and project HTTP substitutes.
The Rust RPC sources, protobuf bindings and Cargo lock are in the approved
`uprotocol-native-rpc-2026-11-17` bundle described by the
[reproduction record](../evidence/v2/task-1/reproduction.md).

## Confirm before implementing the production binding

| Decision or input | Needed to resume | Owner |
|---|---|---|
| Native sources | Provide the approved bundle and permission to reuse the client/server, protobuf definitions, lockfile and image pin. Reproduce the fixture exchange at the archived dependency revisions before changing its data source. | Bayan supplies, Ankit integrates |
| URI and service allocation | Record one exact `GetVehicleHealth` method URI per vehicle, including authority, entity, major version and resource ID. Record the authorized caller and response source addresses. Require the selected URI, authenticated scope, request vehicle and projected vehicle to agree. | Ankit with Bayan |
| Payload and outcomes | Confirm the exact protobuf package and field numbers, presence of absent observation fields, and native status mapping for unknown vehicle, unauthorized caller, provider failure and deadline. Confirm how upstream failures are distinguished from known unavailable data. | Ankit with Bayan |
| Runtime permissions | Record TLS trust, broker identities, per-target request and response ACLs, and the protected read route from the Rust service to Spring Boot. The backend's Ditto reader identity applies to backend-to-Ditto traffic. It does not authorize callers of the backend vehicle-state endpoint. | Ankit with Bayan |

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

Preserve vehicle ID, action ID and trace ID and verify native request-ID
correlation. Use the C6 project budget of 2 seconds for the complete RPC,
including the authoritative read. Confirm timeout behavior with the broker up
and the native listener stopped, and with a deliberately delayed upstream
read. The feasibility probe used a 1.5-second TTL.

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
