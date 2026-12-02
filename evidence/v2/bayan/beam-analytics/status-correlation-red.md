# C5 status correlation RED

November 30, 2026. Branch bayan/feature/v2-beam-analytics, base
52bebe38b626530223d74113e8bdc6735bb7a449. The production pipeline retained
SHA-256 2dbe6e9af934716b197bb41fcb4753912db602dea1601b916837fad1829c0171.

The focused synthetic capture has three health observations, two receipts,
and six status deliveries. Two eligible statuses intentionally share the same
revision and ID across vehicles. Vehicle-002's status resets IN_PROGRESS to
NONE, clears recoveryStartedAt, sets sourceSilent true, and retains the
CRITICAL/LIDAR_OBSTRUCTION pair and complete observation reference. The exact
retry adds no transition. The older unseen revision, peer reference under
vehicle-002 and unauthorized generation are validation rejects.

Expected summary 1.0.0 metrics are three observed health events, two
receipt-confirmed health events, two unique eligible statuses, one duplicate
status, three validation rejects and no parser rejects. Coverage remains 3/3
observed and 2/3 confirmed. Rates over four seconds remain 0.75 and 0.50.
The fixture has no status readback or ingress dispositions.

The summary can compare health counts, confirmation counts and episodes
with the same capture excluding status. It has no per-vehicle status
watermark, projected recovery or silence state, applied-transition list,
or confirmed status-write metric. A future test can assert a tagged Beam
projection output before aggregation, carrying scoped observation reference,
status revision, outcome and projected recovery/silence. That output can
preserve the approved summary and keep status readback evidence separate.

Using the pinned offline Docker prefix in [the baseline record](checkpoint-2-baseline.md),
with /work/velocitas-app/app/src appended to PYTHONPATH:

- `docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_analytics.py -k test_status_reset_does_not_inflate_health_or_receipt_counts --tb=short`
  exited 1 with one failure and four deselections. Manifest and row validation
  and the C5 reset assertions passed. The health-plus-receipt control ran on
  DirectRunner. The status-bearing run failed at the pre-pipeline manifest
  guard, which allows health and optional receipts only.
- `docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_analytics.py tests/test_c5_fingerprint.py tests/test_c5_replay_ledger.py velocitas-app/app/tests/test_v2_receipt_gate.py -k 'not test_status_reset_does_not_inflate_health_or_receipt_counts'`
  exited 0 with 163 passes and one deselection. The baseline and receipt
  correlation regressions ran on DirectRunner.

No status transform executed. No live services ran.
