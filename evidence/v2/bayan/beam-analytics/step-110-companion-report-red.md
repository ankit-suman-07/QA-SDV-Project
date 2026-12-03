# Step 110 companion analytics contract RED

December 1, 2026. Branch bayan/feature/v2-beam-analytics at base
52bebe38b626530223d74113e8bdc6735bb7a449. Pipeline SHA-256 remains
f87930580b88f01009118ad006518c8ac5160b97a710aec6c5ca7252ebc7ac7a.
The [proposed contract](../../../../analytics/beam/contracts/analytics-details.md)
is separate from the approved summary. Existing fixtures were reused or
transformed only in temporary synthetic captures.

| Case | Physical lines | Eligible | Exact duplicates | Parser / semantic / conflicts | Known onsets | Completed samples | Sum and mean in ms | Exclusions |
|---|---:|---:|---:|---|---:|---:|---|---|
| Three-vehicle baseline | 5 | 3 | 1 | 1 / 0 / 0 | 0 | 0 | 0 / null | 0 |
| Episode boundaries | 14 | 14 | 0 | 0 / 0 / 0 | 2 | 1 | 2100 / 2100 | 1 right-censored |
| Interrupted | 7 | 7 | 0 | 0 / 0 / 0 | 2 | 0 | 0 / null | 1 both-censored and 2 right-censored |
| Missing sample | 13 | 13 | 0 | 0 / 0 / 0 | 2 | 0 | 0 / null | 1 GAP and 1 right-censored |
| Numeric and conflicts | 7 | 1 | 1 | 2 / 1 / 2 | null | 0 | 0 / null | null |
| Receipt correlation | 9 | 6 | 2 | 0 / 1 / 0 | 0 | 0 | 0 / null | 0 |
| Status correlation | 11 | 7 | 1 | 0 / 3 / 0 | 0 | 0 | 0 / null | 1 both-censored |
| Unequal per-vehicle samples | 24 | 24 | 0 | 0 / 0 / 0 | 3 | 3 | 6400 / 6400 divided by 3 | 0 |

The mixed input tests malformed JSON and a physical blank as two parser
rejects, one raw numeric underflow, and two rows for the conflicting
health identity. The status fixture expects an older revision, unmatched
reference and unauthorized generation as its semantic rejects. Ingress
dispositions remain unavailable in every case. The weighted case uses
two 2100-ms samples from vehicle-002 and one 2200-ms sample from
vehicle-003. An offline DirectRunner probe exited 0 and independently
confirmed episode states and source durations for the derived cases.

Using the pinned offline Docker prefix in
[the Beam run guide](../../../../analytics/beam/README.md), with the source
and dependency mounts read-only:

```powershell
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_analytics_details.py --tb=short
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_cli_paths.py tests/test_v2_beam_status_readback.py tests/test_v2_beam_analytics.py tests/test_c5_fingerprint.py tests/test_c5_replay_ledger.py tests/test_c5_ditto_store.py velocitas-app/app/tests/test_v2_receipt_gate.py --tb=short
git diff --check
```

Focused exit 1 with eight failures. The CLI exited 0 in every case.
Existing manifest and approved summary validation passed, baseline JSON
and CSV matched, and all eight failed on absent analytics-details.json
after DirectRunner execution. The old suite exited 0 with 237 passes,
one platform-dependent skip and eight passing subtests. Python syntax,
original fixture hashes, and tracked/untracked whitespace checks passed.
Production code, approved schemas, existing fixtures and the rollover
worktree were preserved.
