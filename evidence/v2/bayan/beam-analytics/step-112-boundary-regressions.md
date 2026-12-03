# Step 112 capture boundary regressions

December 1, 2026. Branch bayan/feature/v2-beam-analytics, base
52bebe38b626530223d74113e8bdc6735bb7a449. The unchanged analytics revision
is sha256:8e44cde8d2360092b97dea3fe330252ce99e92b4e85b6436ec2bbb1f19843efd.

Seven synthetic CLI test cases are checked in. Both four-second empty
captures report zero input rows, observed health, coverage (0/3), and
observed rate. They report zero eligible recovery samples and a null mean.
Unavailable receipt/status channels keep their metrics null. Channels
captured with no records return zero. Both empty exports validate and
repeat byte-for-byte, and their typed CSV values match JSON.

Missing start, missing end and zero-length windows each produced CLI
exit 1 in a disposable probe. They fail manifest schema or positive
duration validation before Beam starts. The regression verifies no
new output directory or changed existing output and unchanged inputs.

The unauthorized generation capture runs through DirectRunner. Its
health row and receipt both reject with UNAUTHORIZED_SESSION, leaving
zero observed and confirmed health, coverage, rates, or episodes.
The authorized synthetic scopes accept three observations, two matching
confirmations and two status revisions, despite reusing an event ID
and a status revision/ID across scopes. A third, wrong-scope receipt
cannot confirm the original observation. The generation-1 fault remains
right-censored after generation 2 produces healthy data. The test does
not establish deployed rollover, capture completeness or Ditto status
persistence.

With the pinned offline Docker prefix in
[the Beam run guide](../../../../analytics/beam/README.md), using
read-only source and dependency mounts:

```powershell
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_boundaries.py --tb=short
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_boundaries.py tests/test_v2_beam_analytics_details.py tests/test_v2_beam_cli_paths.py tests/test_v2_beam_status_readback.py tests/test_v2_beam_analytics.py tests/test_c5_fingerprint.py tests/test_c5_replay_ledger.py tests/test_c5_ditto_store.py velocitas-app/app/tests/test_v2_receipt_gate.py --tb=short
git diff --check
```

An initial helper argument named health collided with a status payload
keyword before CLI execution. Renaming the helper argument fixed the test
setup without changing the assertions or production. The final focused
run exited 0 with seven passes. The combined run exited 0 with 253 passes,
one case-sensitive-filesystem skip and eight passing subtests. Syntax,
fixture integrity and tracked/untracked whitespace checks passed.
Production, schemas, original fixtures and Durable Session Rollover
files retained their prior hashes. No live services ran.
