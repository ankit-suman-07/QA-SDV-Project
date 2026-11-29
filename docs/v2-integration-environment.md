# V2 three-vehicle integration preparation

Baseline for preparation: `49b4a169`. Reviewed interfaces: #68
`8d753eb` (C5 launcher), #71 `dd5765c` (fleet runner), #72 `9fea32b`
(scenarios, stacked on #71). Run from the respective revisions or reviewed
successors. Keep their implementations in the owners' branches.

## Session and receipt decision

Ankit approved adopting the [#68 receipt contract](v2-interface-contracts.md#observation-persistence-receipts)
for the initial generation-1 scope. The exact topic is
`sdv/{vehicleId}/v2/health/receipt`, QoS 1, non-retained. Ingress alone publishes
after a confirmed Ditto write or exact retry of the current accepted observation.
The producer matches schema, vehicle, session and all four observation-reference
fields. An MQTT PUBACK cannot unlock status. The receipt carries no fingerprint.
The status envelope has its own ordered revision and preserves the accepted
observation identity, watermark, original source time and fault pair.

Ankit must record the run approval with Bayan and Emmanuel after reviewing the
concrete session IDs, receipt ACLs, persistence/readback format and budgets.
The checked-in session fixture is synthetic. To authorize the actual run, take
the fresh generation-1 identity from Emmanuel's CARLA manifest, verify no
publication has used that identity and that the three Things have no V2
feature, then record approval and generate the C5 manifest as described below.
A local file or environment variable supplies the approved identity to #68.
It cannot grant successor authority. Never relabel generation 2 as generation 1
or recreate state to reuse an active identity.

Use 10 Hz per vehicle and a 180-second measurement window, approximately
1,800 observations per vehicle. Use 2,400 observation slots and 300 KiB total
metadata as candidate short-run settings, subject to approval and measured
Ditto sizes and headroom for startup/status traffic. The launcher exposes only
observation count and combined metadata ceilings. Measure the serialized whole
Thing and properties against the C5 read limit and confirm the live status
serialization profile before the joined run. Stop before exhaustion. The
30-minute run requires authorized rollover, independent ingress verification,
producer cutover and measured capacity. Backend authorization and durable
ingress cutover are separate follow-up work.

## Owner handoff

| Owner | Inputs and responsibilities |
|---|---|
| Ankit | Own the private broker and Ditto project. Record approval, map the adapter to each KUKSA broker, wire backend readback and scenario providers, and capture the joined evidence. |
| Bayan | Use the same C5 manifest for ingress and all three producers. Provision distinct outboxes once and retain them across process restart. Confirm attachment to the intended Things, actual status write/readback, receipt regeneration and broker ACK timing. |
| Emmanuel | Use a dedicated CARLA world and fresh integration runner state. Supply the manifest and clock anchors and capture independent ground truth for obstruction, dropout and recovery. Stage the runner without live publication until the manifest is approved and producer subscriptions are ready. |

The service commands, role configuration and verification checklist are in the
[integration runtime README](../integration/v2/README.md).
