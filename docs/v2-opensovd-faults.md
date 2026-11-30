# V2 OpenSOVD active vehicle faults

The Spring V2 state read is authoritative. The opt-in project adapter
projects the active set into a dedicated simulated ECU, then verifies it
through Eclipse CDA's native fault collection read. CDA performs UDS
ReadDTCInformation over DoIP. The authenticated project HTTP reply includes
the native collection and the Spring fields required to interpret it. It is
a project endpoint backed by CDA.

| Vehicle | Private simulator | DoIP ECU | Native resource |
|---|---|---|---|
| vehicle-001 | Dedicated Compose project ending in 001 | FLXC1000 at 0x1000 | /vehicle/v15/components/flxc1000/faults |
| vehicle-002 | Dedicated Compose project ending in 002 | FLXC1000 at 0x1000 | /vehicle/v15/components/flxc1000/faults |
| vehicle-003 | Dedicated Compose project ending in 003 | FLXC1000 at 0x1000 | /vehicle/v15/components/flxc1000/faults |

Each component ID and DoIP address is local to its private network. Route
selection binds the project vehicle to its own CDA port, simulator port,
CDA credential and read credential. Use the proven FLXC1000 MDD set from
the verified handoff. The project uses simulated diagnostic providers.

| Spring active fault | Project fault ID | Simulated DTC | Native status |
|---|---|---|---|
| LIDAR_OBSTRUCTION | lidar-obstruction | F1D001 | testFailed |
| LIDAR_SENSOR_FAILURE | lidar-sensor-failure | F1D002 | testFailed |

These project assignments are for this local simulation. The CDA decoding
extension admits only these two project codes when the loaded MDD lacks a
descriptor. The raw response retains the actual CDA code and status. The
adapter adds project identity and severity from Spring. Fixture 01E240
remains historical feasibility evidence.

The authorized read is `GET /api/v2/opensovd/vehicles/{vehicleId}/faults`.
Use Spring `GET /api/v2/vehicles/{vehicleId}/state` over trusted loopback.
For AVAILABLE and trusted STALE snapshots, preserve health, recovery, source
silence, event/session identity and source timestamp. Preserve retained
faults exactly. CDA's numeric severity for the project extension is unset
in meaning and the project severity comes from Spring healthStatus.
The Spring projection has no per-fault first/last seen timestamps or
action/trace fields. Preserve the observation timestamp and identity
without synthesizing absent fault history.

For a trusted healthy snapshot CDA must also return an empty active set.
Known unavailable or unusable data returns 503. Malformed or inconsistent
upstream data and diagnostic provider failures return 502. A deadline
returns 504. Unknown vehicle returns 404, missing or invalid bearer 401 and
a valid bearer for another vehicle 403.

Use one per-vehicle lock across the state read, simulator reconciliation,
and CDA read. Reconcile only the two project codes in Standard memory
using the private simulator API, then require the actual native active set
to match the same Spring snapshot. A retry after partial synchronization
reconciles again. No operation changes CARLA, Spring state, twins or vehicle
health. Expose only the read operation to callers. Use local loopback for
the project adapter, Spring and published container ports. Keep simulator
control, CDA client and JWT signing secrets, and scoped caller bearers in
the private local runtime. The CDA uses its bearer path with runtime
credentials and signing keys. Use the integration host as the trust boundary.

CDA source pin is `c52b062c6e8d3dcfe4be05583f233ee5a2ec9d3f`. The pinned
source and the MDD payloads retain their Apache-2.0 notices. The production
binding awaits affected-owner review and joined CARLA acceptance.
