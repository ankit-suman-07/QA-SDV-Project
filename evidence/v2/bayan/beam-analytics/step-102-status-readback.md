# Step 102 status-readback validation

December 1, 2026. Branch bayan/feature/v2-beam-analytics, base
52bebe38b626530223d74113e8bdc6735bb7a449. The standalone validator
SHA-256 was d8475e641a1ecd1b520ad5ac8189362e96d840b16b958d24fa4123364083b8e2.
The synthetic sidecar SHA-256 was
219eea2fd6e69246b7faffb644693e7fa751c00e523d6346d285172275a120ff.
Pipeline code, episode code and approved summary schema remained unchanged.

With the pinned offline Docker prefix in
[checkpoint-2-baseline.md](checkpoint-2-baseline.md), and
/work/velocitas-app/app/src appended to PYTHONPATH:

```powershell
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_status_readback.py --tb=short
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_status_readback.py tests/test_v2_beam_analytics.py tests/test_c5_fingerprint.py tests/test_c5_replay_ledger.py tests/test_c5_ditto_store.py velocitas-app/app/tests/test_v2_receipt_gate.py --tb=short
git diff --check
```

The focused run exited 0 with 27 passes before adding the ambiguous-roster
case. The final combined run exited 0 with 230 passes and five passing
subtests, including all 202 previous tests and 28 readback cases. Python
and JSON syntax and tracked/untracked whitespace checks passed.
The test fixture matched a synthetic status write. The status readback
validator is independent of the Beam runner. The incomplete-history,
ambiguous-status and unresolved-write tests also ran the real Beam
DirectRunner to verify the 2.100-second observed duration and a null
confirmed duration. No test claimed actual Ditto persistence. No live
services were run and no packages were installed.
