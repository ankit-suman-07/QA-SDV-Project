# Evidence for a persistence-confirmed recovery duration

December 1, 2026. Branch bayan/feature/v2-beam-analytics, base
52bebe38b626530223d74113e8bdc6735bb7a449. This is a proposed evidence gate
for review. Confirmed recovery duration remains null until the end-to-end
evidence contract is approved and the necessary evidence is available.

| Evidence | Claim supported |
|---|---|
| Captured health | A validated delivery reported an observation and classification. An ordered complete capture can establish an observed episode and source-time interval. |
| Authenticated C5 health receipt | Ingress confirmed the matching health write or durably reconciled an exact retry. Match vehicle, session, generation, event ID, sequence, frame and exact source timestamp. The receipt has neither a payload fingerprint nor a commit timestamp. Resolve conflicting payloads with independent fingerprint evidence. Duplicate receipts add no coverage. |
| Ditto status readback | A scoped status record with matching revision, ID hash and canonical fingerprint can corroborate that status write when tied to its original validated envelope and reference. A watermark or latest twin snapshot alone cannot establish the full history. |
| Correlated ingress disposition | A trusted disposition can support the specific outcome its contract records. A terminal rejection, uncertain outcome, or transport ACK establishes no successful write. Silence in a partial log establishes no outcome. |
| Independent recovery or clear evidence | A trusted producer trace can substantiate continuity and recovery markers. A correlated executed clear can provide a separate clear-to-recovery start. Command dispatch does not establish clear execution. Neither marker proves Ditto persistence. |
| SHA-256 sidecar reference | Matches artifact bytes to the reference in run metadata. It does not authenticate the publisher or establish completeness. |

## Proposed minimum gate

- Establish a known inactive baseline, eligible fault onset, and one complete
  recovery sequence through the clearing health observation in the same
  authorized vehicle, session and generation. Use original source UTC for
  the endpoints. The approved duration is onset to completion. Recovery
  start to completion is separate. Missing onset, completion or continuity
  leaves the confirmed duration null.
- Establish continuity under C2/C4 with the source and producer monotonic
  receipt clocks. Record clock alignment and uncertainty where independent
  producer artifacts are correlated. Capture observer timing is useful for
  detecting observation gaps and does not substitute for producer timing.
- Match authenticated receipts or independently correlated committed-write
  evidence for every health record needed to establish the baseline,
  onset, continuity and completion. Include the relevant status history.
  A reset invalidates its recovery window. Any relevant status with an
  unresolved persistence outcome prevents certification of that persisted
  history. Independently establish that the history is complete before
  interpreting absence of a reset as evidence. CAPTURED or a revision gap
  alone does not establish completeness or a missing commit.
- Pin the authorized session manifest, capture window and evidence cutoff.
  The fixture uses the approved half-open capture bounds and its in-window
  receipt rows. A future live evidence contract must explicitly identify
  any post-capture drain window, its trust source and how its evidence is
  bound to eligible capture rows. Never use observer or receipt arrival
  times as onset, completion or commit timestamps.
- Retain sanitized provenance, clocks, identity mapping, and original
  artifacts with SHA-256 references. Sidecar digest verification is
  necessary for integrity and insufficient for the evidence claim.
  Leave clearToRecoverySeconds null absent independently verified clear
  execution with compatible timestamps. Do not infer rollover continuity.

## Status readback proposal for owner review

The existing V2 trace runbook already normalizes a twin row from
features.v2.properties and the actual whole-Thing thingId. Retain that
representation where possible and link it to the authorized raw HTTP
readback and its digest. For status evidence, the minimum record needs
vehicle and session/generation, original status envelope and exact
observationRef, status revision, the matched status ID SHA-256 and C5
fingerprint from _ingress.statusRecords, readback observer UTC, and the
artifact and run identity. Record the snapshot watermark for context.
A newer latest observation may coexist with a historical status record.
Join the historical record to the original status envelope instead of
using the newer public observation tuple. The cutoff and means of
establishing history completeness need review by the capture and
integration owners. No new normalized sidecar format is implemented.
See [C5 acceptance](../../../../docs/v2-c5-acceptance.md),
[interface contracts](../../../../docs/v2-interface-contracts.md), and the
[V2 trace runbook](../../../../scripts/v2_acceptance/README.md).

## Deterministic verification

The confirmed-recovery fixture contains ten observed health events and
eight matching generated receipts for vehicle-002, from healthy baseline
through recovery. Its bounded synthetic episode has a 2.100-second
observed duration from source UTC 00:00:00.250Z to 00:00:02.350Z. The
complete-receipt, missing, unrelated and duplicate cases all retain
that observed duration. Their receipt-confirmed health counts are
8, 7, 7, and 8 respectively. Removing a health sample and its receipt
produces GAP and a null observed duration. The existing interrupted
fixture verifies that an observed reset has no status write confirmation.
Every case keeps confirmed recovery duration null. The provenance text
is a checksum-tested synthetic artifact only.

- Capture SHA-256 2c5f134055d5a0955b368426565a627dd543ca219f25560763e0a4ef6f191b09
- Provenance SHA-256 ac701ca65ed24b1d8992a75ce0788e31475c017afc97dd1a552c9d3f6070fc7e

Using the pinned offline Docker prefix in
[checkpoint-2-baseline.md](checkpoint-2-baseline.md), with
/work/velocitas-app/app/src appended to PYTHONPATH:

```powershell
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_analytics.py -k test_confirmed_recovery_requires_complete_persistence_evidence --tb=short
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_analytics.py tests/test_c5_fingerprint.py tests/test_c5_replay_ledger.py tests/test_c5_ditto_store.py velocitas-app/app/tests/test_v2_receipt_gate.py --tb=short
git diff --check
```

Focused exit 0 with one pass and five passing subtests. Full regression
exit 0 with 202 passes and five passing subtests. Manifest, rows and summary
validated against schema 1.0.0. Syntax and whitespace checks passed.
The guardrail tests already pass. A positive confirmed-duration test is
blocked by the missing approved completeness and readback contract.
No production changes or live service execution occurred.
