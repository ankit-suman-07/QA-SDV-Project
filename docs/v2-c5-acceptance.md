# C5 MQTT acceptance launcher

This is an opt-in, repository-root launcher for a dedicated, authenticated
acceptance environment. The default Velocitas application and Docker entry
point remain V1. Ankit approved the [C5 receipt contract](v2-interface-contracts.md#observation-persistence-receipts)
and generation-1 scope of PR #68 within integration ownership. Record the
affected-owner reviews before merge. Before CARLA launch, approve one distinct,
unused generation-1 session ID per vehicle. Launch the runner with that approved
configuration and compare its emitted manifest with the approved map before
starting publication. The launcher uses the approved map. Follow the
[integration runtime steps](../integration/v2/README.md#launch-the-roles).

## Inputs

Use the approved TLS broker and an isolated Ditto instance with the
`sdv:vehicle-001`, `sdv:vehicle-002`, and `sdv:vehicle-003` test Things and
policies already provisioned. Use separate MQTT client IDs and credentials
for the ingress and each producer. Provision a fresh acceptance session
only after confirming it has never published and the target feature is
compatible with initial C5 provisioning. Use a new outbox for each fresh session and preserve it on restart.
Legacy outboxes without durable event-ID membership fail closed. Preserve
them and reconcile the previously used session before resuming publication.
Do not recreate the outbox for an active session or reset its status counter.

Set these environment variables in each role's terminal. Load passwords
from the approved local secret source and keep them out of shell history
and evidence.

| Variables | Value |
|---|---|
| `SDV_V2_ACCEPTANCE`, `SDV_V2_APPROVAL_REFERENCE` | `1` and the recorded acceptance approval reference |
| `SDV_V2_SESSIONS_FILE` | Local JSON object keyed by vehicle ID. Each value has exactly `sessionId` and `sessionGeneration`. Only integer generation `1` is supported. |
| `SDV_MQTT_HOST`, `SDV_MQTT_PORT`, `SDV_MQTT_TLS_CA` | Approved TLS broker host, port, and local CA file |
| `SDV_MQTT_CLIENT_ID`, `SDV_MQTT_USERNAME`, `SDV_MQTT_PASSWORD` | Stable role-specific ID and broker credentials |
| `SDV_DITTO_BASE_URL`, `SDV_DITTO_USERNAME`, `SDV_DITTO_PASSWORD` | Ingress only. Approved Ditto origin and credentials. Set `SDV_DITTO_TLS_CA` if a custom CA is required. |
| `SDV_V2_MAX_OBSERVATIONS`, `SDV_V2_MAX_METADATA_BYTES` | Ingress only. Explicit limits approved for this run. Limits remain provisional. |
| `SDV_V2_VEHICLE_ID`, `SDV_V2_OUTBOX` | Producer only. One authorized vehicle ID and a stable SQLite path on durable storage. Parent directory must exist. |

## Start

Use the [#73 integration runtime](../integration/v2/README.md) for the
TLS broker ACLs, role credentials, generated generation-1 manifest and
create-only Ditto provisioning. The initial three-vehicle run targets
180 seconds at 10 Hz per vehicle, subject to measured capacity and readback
headroom.

From the repository root in the team's Python environment, install the
pinned ingress dependencies once:

```sh
python -m pip install -r ditto/requirements-mqtt.txt
```

In each terminal, make the Velocitas source importable. For PowerShell run
`$env:PYTHONPATH = 'velocitas-app/app/src'`. For a POSIX shell run
`export PYTHONPATH=velocitas-app/app/src`.

1. Run one ingress process for the complete manifest:
   `python -m scripts.v2_dev.c5_acceptance ingress`.
2. In each vehicle producer's terminal, run
   `python -m scripts.v2_dev.c5_acceptance provision` once for a fresh,
   externally authorized session and new outbox path. Run
   `python -m scripts.v2_dev.c5_acceptance producer` to start or restart.
   Stop and reconcile if the outbox is missing, damaged, or from a
   different session.
3. Once the producer has joined the broker and received successful SUBACKs,
   start the authorized CARLA-to-KUKSA publisher. It must publish a
   companion observation only after the corresponding KUKSA writes are
   confirmed. Use synchronized UTC and the same manifest identity.
4. Stop the runners with Ctrl+C and retain the outboxes and sanitized
   observation evidence. Stop only services owned by the acceptance run.

## Trace one vehicle

| Topic | Publisher | Consumer |
|---|---|---|
| `sdv/{vehicleId}/v2/observations` | Adapter | Matching producer |
| `sdv/{vehicleId}/v2/health` | Producer | Shared C5 ingress |
| `sdv/{vehicleId}/v2/health/receipt` | Authenticated ingress | Matching producer |
| `sdv/{vehicleId}/v2/status` | Producer | Shared C5 ingress |

Use QoS 1 and non-retained messages. Verify broker ACLs using approved
positive and negative cases, including cross-vehicle and receipt-publish
denial. The acceptance ingress reuses the existing subscriber, including
its V1 subscription. Keep the run on a dedicated broker without an existing
ingress competing for these topics.

Capture a health event and read the intended Ditto v2 feature. Match
vehicle, session ID and generation, event ID, sequence, frame, original
source timestamp and accepted health fingerprint. Match the broker receipt
to that persisted observation. Use a controlled source pause to make the
100 ms evaluator detect silence and queue a reset. Verify that status is
published only after the matching receipt and that Ditto records the
status revision while keeping the accepted health observation and fault
pair unchanged. Check other twins for isolation. On a controlled process
restart, verify unchanged pending health or status bytes and confirm exact
retry reconciliation. MQTT PUBACK and local publish success are transport
signals. Use broker capture and Ditto readback for acceptance evidence.

Ankit must provide the approval, externally authorized manifest, broker
identity/ACL configuration, and isolated Ditto configuration. Emmanuel
must provide the live actor-to-vehicle mapping, time anchors, and fault,
dropout, and recovery scenarios. Joined live broker-to-Ditto delivery,
status readback formats and three-vehicle E2E acceptance remain pending.
The separate 30-minute endurance run remains required and depends on
[backend rollover authorization and durable ingress cutover](v2-interface-contracts.md#authorized-session-rollover-and-backend-handoff).
