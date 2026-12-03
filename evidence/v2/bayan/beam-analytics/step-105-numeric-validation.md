# Step 105 numeric token validation GREEN

December 1, 2026. Branch bayan/feature/v2-beam-analytics, base
52bebe38b626530223d74113e8bdc6735bb7a449. Pipeline SHA-256
c904f410a7361c3af5d3b0738735751f5b8d06da07032965a1747616662af2c6.
Analytics revision
sha256:4c6f6bea6b59f6e73d8033dced0c373c3580d76b26b8f461ad41fc80c8df0028.
The earlier failure is preserved in
[step-104-numeric-underflow-red.md](step-104-numeric-underflow-red.md).

The Beam decoder now uses the existing C5 integer, float and nonfinite
hooks in its single JSON decode. Numeric EventError exceptions count as
analytics validation rejects. Syntax and duplicate-key errors retain
their existing parser rejection path. The unchanged regression verifies
one validation rejection and no observed or receipt-confirmed counts,
coverage, throughput or episode for 1e-400. Raw 0 and 1e-6 pass.

Using the offline Docker prefix in [checkpoint-2-baseline.md](checkpoint-2-baseline.md),
with /work/velocitas-app/app/src appended to PYTHONPATH:

```powershell
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_analytics.py -k test_beam_rejects_numeric_underflow_before_float_conversion --tb=short
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_status_readback.py tests/test_v2_beam_analytics.py tests/test_c5_fingerprint.py tests/test_c5_replay_ledger.py tests/test_c5_ditto_store.py velocitas-app/app/tests/test_v2_receipt_gate.py --tb=short
git diff --check
```

The focused command exited 0 with one pass and three passing subtests.
The combined command exited 0 with 231 passes and eight passing subtests.
Python AST and tracked/untracked whitespace checks passed. All 17 existing
fixture files, the test file and the approved summary schema kept their hashes.

An offline Python probe through `docker run -i @beamDocker -` exited 0.
It checked numeric underflow, overflow, NaN, Infinity, unsafe integers
and duplicate keys. It reconstructed the exact pre-fix pipeline in
disposable container storage and verified its known SHA-256 before use.
For each of the six fixture manifests, it executed
`python -B /tmp/beam-underflow-*/pipeline.py --manifest <manifest> --capture <capture> --output-dir <before>`
and twice ran
`python -B -m analytics.beam.pipeline --manifest <manifest> --capture <capture> --output-dir <output>`.
All subprocesses exited 0. JSON and CSV were byte-identical to pre-fix
outputs and to their repeats, and CSV round-tripped to the typed JSON.
Run metadata repeated byte-for-byte with the updated pipeline revision.

| Fixture | summary.json SHA-256 | summary.csv SHA-256 | run-metadata.json SHA-256 |
|---|---|---|---|
| confirmed-recovery | 0008ff401ac580f4efa67279a34cdfe984e3db19492a11359ed640f6db244aba | 095650c8d79507597994f5619658cbc5df4fb277bef813a250e27e61c93a37fb | cf694106407427b02016af43d71e571cd22da6683729de0cebe5dc48102054fd |
| episode-boundaries | fc0e1ee0d09c7f2a1806ec884ef8b3d4ec9f687ed68d6f1c1ee3bc25f2257e8e | 2346bd49e7d0cffcb604b2ef65fab75b7cc7c54681cf833603206b9793d5e772 | 4cb14a4a1edf42167dae778537564afba4908c8ec63fd69c233f948f7ae5a0d1 |
| interrupted-and-censored | 08d068fdb8dc25823d46e929859b0920001f454883ae7cada6b3454ea2028779 | cdddec6e854b2992115748bcbcf44f95fa22c828c875aaead10f5a97032840f7 | 1f2bed232fc5837b4a45fef8d8500f60475c6932c2e069d112914c348283a703 |
| receipt-correlation | a30b53324821d39258676596f94e63d4ad7f90d3d92a1b8a2d32512ebe47be47 | 47f0e54e709a4e366e073e962ce968bb2ab25e5d4e30c7713c24b2fa39bd909a | a752383394fe3f9e7da02c641f7c82a3a69a17082639988ebba3471d443b372d |
| status-correlation | 5f6f93a9c36ce4db2085fa901421cb34d1380b6efb8bfec8dcc1c5db2573ca61 | 5dae37c8d08cebe7e53b9fe1fdb789e4a30c938076e1f7f0942d10ebcffe9a0d | 9038294b9309070dd5a390cdaad9fafcf086c3ceaf2076acb6d05f67fb3c3798 |
| three-vehicle-baseline | 334d3e95fbbaf221b89d4859f7fa294181b8f409c865bf6edacc8248b4202ed7 | 855e997e4b8c64042444c0eb200b54e1456f2c9be2322f34689038792a16ffee | 503340b0de7bdf7138871fa3c1e9a3d89921657fa5b9d58be3492e45893dd77a |

The validator can only inspect numeric tokens preserved in the bytes
passed to Beam. A previously lossy normalizer may already have discarded
the original spelling. No changes were made to operational components
or the separate CLI path-collision defect.
