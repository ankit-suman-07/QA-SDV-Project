# C5 receipt correlation RED

November 30, 2026. Branch bayan/feature/v2-beam-analytics, base
52bebe38b626530223d74113e8bdc6735bb7a449. The tested uncommitted pipeline
was unchanged at SHA-256 bdcbc4c26e1daa4869b176baa13b1612c18a15c6f4ca526a12b3791d53cefada.

Ran the pinned Python 3.12 Linux ARM64 SDK image documented in
[the baseline verification](checkpoint-2-baseline.md), with networking
disabled and both the Beam worktree and temporary dependency mount read-only.
Added /work/velocitas-app/app/src to the container PYTHONPATH for the existing
receipt gate tests. Commands below follow the Docker prefix in that record.

- `-m pytest -p no:cacheprovider -q tests/test_v2_beam_analytics.py -k test_receipt_correlation_separates_observed_and_persisted_health`
  exited 1 with one failure and three deselections. The manifest, capture hash
  and nine JSONL rows passed validation. The existing health-only guard in
  run_capture rejected the captured receipt channel before starting Beam.
- `-m pytest -p no:cacheprovider -q tests/test_v2_beam_analytics.py tests/test_c5_fingerprint.py tests/test_c5_replay_ledger.py velocitas-app/app/tests/test_v2_receipt_gate.py -k 'not test_receipt_correlation_separates_observed_and_persisted_health'`
  exited 0 with 162 passes and one deselection. The original baseline ran on DirectRunner.

The synthetic four-second capture expects three observed and two confirmed
health observations, one duplicate health delivery, one duplicate receipt
with no additional confirmations, one structurally valid unmatched receipt,
one unauthorized session validation reject and no parser rejects. Rates use
the four-second capture window. No ingress dispositions were captured.

The closed version 1.0.0 summary has no unmatched-receipt or duplicate-receipt
counter. The regression checks the impact on confirmation and distinguishes
an unmatched authorized receipt from a validation rejection. Additional
identity probes are in the regression and remain pending until the manifest
guard admits receipt captures. No live services ran.
