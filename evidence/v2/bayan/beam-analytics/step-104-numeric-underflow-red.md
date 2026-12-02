# Step 104 numeric underflow RED

December 1, 2026. Branch bayan/feature/v2-beam-analytics, base
52bebe38b626530223d74113e8bdc6735bb7a449. The unchanged pipeline file
SHA-256 is 6f2a1b40108d8bf4b39f97584880440ae1c6e34e4abd6aabceddba7a3934271e.

The regression supplies original numeric tokens to the C5 wire validator
and to DirectRunner in a temporary bounded synthetic capture. Each case
includes one matching synthetic receipt. Literal 0 and 1e-6 both passed.
The wire validator rejected 1e-400 as NUMERIC_UNDERFLOW. Beam counted the
underflowing row as observed and receipt-confirmed and added an episode.
Beam calls json.loads without a parse_float hook, so the value has already
rounded to 0.0 when decoded-envelope validation runs. The regression expects
one analytics validation rejection and zero observed or confirmed counts,
coverage, throughput and episodes. No ingress disposition is available.

Using the pinned offline Docker prefix in
[checkpoint-2-baseline.md](checkpoint-2-baseline.md), with
/work/velocitas-app/app/src appended to PYTHONPATH:

```powershell
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_analytics.py -k test_beam_rejects_numeric_underflow_before_float_conversion --tb=short
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_status_readback.py tests/test_v2_beam_analytics.py tests/test_c5_fingerprint.py tests/test_c5_replay_ledger.py tests/test_c5_ditto_store.py velocitas-app/app/tests/test_v2_receipt_gate.py -k 'not test_beam_rejects_numeric_underflow_before_float_conversion' --tb=short
```

Focused exit 1, with the underflow subtest failing after DirectRunner
returned and both control subtests passing. Existing suite exit 0 with
230 passes, five passing subtests, and one deselection. Python syntax,
whitespace and unchanged fixture checks passed. No production changes
or live services.
