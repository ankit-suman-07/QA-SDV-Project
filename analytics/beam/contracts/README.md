# V2 Beam capture and summary contract

Version 1.0.0 is a bounded batch analytics format. The [C5 wire contract](../../../docs/v2-interface-contracts.md)
governs application payloads. The [V2 trace runbook](../../../scripts/v2_acceptance/README.md)
defines the existing health row. The [measurement procedure](../../../evidence/v2/ankit/measurements-comparison/README.md)
defines separate normalized trials and ground-truth markers.

## Capture

A run contains a UTF-8 JSON manifest and a UTF-8 JSONL capture. Link the original
sanitized evidence in the run record. Hash the full JSONL bytes, including
newlines and malformed records, as captureSha256. Order in the file records
capture order. Use a positive half-open observer window [windowStart, windowEnd)
in UTC, with an explicit roster of authorized vehicle/session pairs. Compare
window boundaries and calculate duration using all supplied fractional UTC digits
before converting summary numbers to JSON. Each vehicle has unique authorized generation and session IDs, with external
authorization for successors. A manifest entry cannot prove a cutover.
Record the exact producer/ingress revision in the run evidence and set
implementationSha to the capture's implementation revision for recorded
runs. Synthetic fixtures may use null. RECORDED_MQTT describes capture
provenance and does not establish joined CARLA acceptance.

The health row retains boundary, topic and payload from the V2 trace format.
The same wrapper carries status and healthReceipt in this analytics format.
Preserve the exact application values, including its source UTC spelling.
Keep raw invalid lines for parser accounting. A decoded normalized capture
may already have lost wire-level invalid tokens or duplicate keys. Preserve
the original MQTT bytes separately when those checks matter. Topic suffix and
boundary select the schema, and the topic vehicle must equal payload.vehicleId.

Record observer UTC as observedAt for timed coverage. An omitted observer UTC
requires evidence that the capture as a whole was bounded by the manifest.
Use observerElapsedSeconds only when measured on a single monotonic clock
relative to window opening. A passive observer's monotonic gaps describe
that observer. Certifying the Velocitas recovery gap also requires producer
receipt timing or equivalent producer evidence. Source UTC is original sample
time. Processing time describes Velocitas processing. Status evaluation time
describes the reset decision and never orders revisions. These clocks are
never substituted for one another. Do not calculate cross-host intervals
without known clock alignment and uncertainty.

## Identity and evidence

Scope health IDs by vehicleId, sessionId and sessionGeneration. Validate
sequence, frame and source time against the authorized observation stream.
Status uses statusEventId and statusRevision in the same vehicle/session scope,
with revision gaps allowed. It references the exact health eventId, sequence,
frame and sourceTimestamp. It clears recovery progress and can mark silence,
while retaining the observation and its health/fault pair. A status row does
not advance health throughput or close a fault. Preserve status revision order
and place a status after its referenced observation. Do not infer order from
Beam processing order or repair a stale run by sorting away known late delivery.

Compare validated C5 canonical fingerprints within the message type and
scoped ID. Count extra deliveries with the same fingerprint as exact retries.
Conflicting fingerprints for a scoped ID, or conflicting status revision
reuse, are validation rejects. If no authoritative evidence resolves which
variant was accepted, omit the disputed identity from state history. Count
these conflicts separately from parser rejects. Report observed schema-valid
stale traffic separately from persistence eligibility when its disposition
can be established. A late line alone provides no ingress disposition.

MQTT capture and PUBACK establish transport evidence. A receipt must come from
authenticated ingress and match the whole observation reference and authorized
vehicle/session tuple. Deduplicate receipts. A receipt has no commit clock or
payload fingerprint, so it cannot resolve competing payloads sharing that
reference. Correlated Ditto readback may prove the specific accepted payload
with its observation reference and fingerprint. A status readback should
match vehicle/session, status revision, status ID hash and fingerprint from the
durable status records. Health receipts only attest health writes or exact
retry reconciliation. Correlate actual ingress rejects from a disposition
record with the scoped identity or payload digest and the captured delivery
reference. Keep these evidence artifacts alongside the capture. Checkpoint 1
defines the MQTT row variants. The separate [C5 status-readback contract](status-readback.md)
defines per-record validation and the limits of those matches. Disposition and
clear-execution ingestion formats remain outside this contract.

## Summary

All counts use the manifest window and declared evidence. CAPTURED means a
channel was collected for the stated scope. NOT_CAPTURED means unavailable.
Report null for unavailable counts, rates, and coverage. Use 0 for a
captured channel with zero qualifying records. An empty episode array means
no episodes were found in the observed history. A null array means the health
history needed to evaluate episodes was unavailable. Neither implies complete
fault history. Include all three vehicles in the maps. Vehicle coverage uses
the number of vehicles with an eligible health observation over the three
registered vehicles. Record time in seconds and compute rates per second
from unique counts and captureDurationSeconds. Keep the observed and
persistence-confirmed rates separate.

Count distinct inactive-to-active episodes per vehicle and fault code.
Repeated active rows and IN_PROGRESS retain the existing episode. For a
completed episode with known boundaries, duration is completed recovery
source UTC minus fault onset source UTC. Confirmed duration requires
persistence evidence and a sufficiently complete accepted history. An
unavailable duration is null. Preserve left/right-censored, doubly censored
and gap-interrupted episodes without inventing a boundary. Close active
episodes as GAP when observation continuity breaks. An already-active fault
in the first post-gap observation has an unknown onset. Neither interval
supplies a duration sample without both verified endpoints. Link episodes
across a session change only with authorized continuity evidence. Correlated
confirmed clear execution may support a separate clear-to-recovery duration.
An empty sample set supplies no mean. Status-only silence is neither a new
fault episode nor proof that a retained fault cleared.

Use deterministic vehicle and episode ordering. The [baseline example](../../../tests/fixtures/v2/beam/three-vehicle-baseline/expected-summary.json)
is synthetic. Its 0.75 rate is an observed delivery metric. Accepted throughput
is null. The companion episode-boundaries capture derives from the shared
recovery sequence, starts after a known healthy sample, and includes repeated
faulting state, completed recovery, a second unfinished episode, stale traffic,
and a status-only silence reset. It has no receipt or ingress disposition
evidence. Internally, the completed observed episode spans 0.250 to 2.350
source seconds. The second begins at 3.000 source seconds and has no observed
completion. Compare the contract and example with Ankit before using them as
a dashboard interface. A CSV projection is a Checkpoint 2 deliverable.

The JSON Schemas cover structural constraints. The existing C5 validators and
capture-aware checks cover cross-record ordering, topic equality, session
authorization, reference matching, fingerprint conflicts, clock bounds and
arithmetic. JSON Schema alone cannot prove those rules.
