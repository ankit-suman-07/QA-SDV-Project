# Step 111 companion analytics GREEN

December 1, 2026. Branch bayan/feature/v2-beam-analytics, base
52bebe38b626530223d74113e8bdc6735bb7a449. Pipeline SHA-256
065210c538fb00cdf04aaa4a8aee287dd4c44a84e2f415c98a49d130d53ccb69.
Analytics revision
sha256:8e44cde8d2360092b97dea3fe330252ce99e92b4e85b6436ec2bbb1f19843efd.
The prior RED is in [step-110-companion-report-red.md](step-110-companion-report-red.md).

The existing Beam reader preserves all physical lines. The companion uses
Beam counts and existing health, status, receipt and episode results. The
row partition and reason totals are checked before export. An unmatched
receipt counts as a delivery and supplies no confirmation. The fleet
duration mean weights eligible completed samples equally and excludes
censored, interrupted and GAP intervals. No ingress or persisted
recovery evidence was inferred.

Using the pinned offline Docker prefix in
[the Beam run guide](../../../../analytics/beam/README.md):

```powershell
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_analytics_details.py --tb=short
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_analytics_details.py tests/test_v2_beam_cli_paths.py tests/test_v2_beam_status_readback.py tests/test_v2_beam_analytics.py tests/test_c5_fingerprint.py tests/test_c5_replay_ledger.py tests/test_c5_ditto_store.py velocitas-app/app/tests/test_v2_receipt_gate.py --tb=short
git diff --check
```

Focused exit 0 with eight passes and unchanged Step 110 assertions.
Full exit 0 with 246 passes, one case-sensitive-filesystem skip, and
eight passing subtests. The new path regression verifies a sidecar at
analytics-details.json is rejected with no writes. The CLI preflight
checks the companion against every protected input and other destination.
Existing path alias, numeric-underflow, receipt, status and episode
regressions passed. Python AST and tracked/untracked whitespace passed.
All 17 prior fixture files, the approved summary schema, and the
Durable Session Rollover files retained their hashes.

An offline Python probe via `docker run -i @beamDocker -` exited 0.
For each manifest it ran the following twice with distinct disposable output
directories, with every CLI exit 0:

```text
python -B -m analytics.beam.pipeline --manifest <manifest> --capture <capture.jsonl> --output-dir <temporary-output>
```

Both copies of each artifact matched byte-for-byte. Typed CSV reconstructed
summary JSON. All six approved summary JSON and CSV files retained their
Step 107 hashes. The separate run metadata now records the new revision.
The durable baseline now includes the verified companion export.

| Fixture | summary.json SHA-256 | summary.csv SHA-256 | run-metadata.json SHA-256 | analytics-details.json SHA-256 |
|---|---|---|---|---|
| confirmed-recovery | 0008ff401ac580f4efa67279a34cdfe984e3db19492a11359ed640f6db244aba | 095650c8d79507597994f5619658cbc5df4fb277bef813a250e27e61c93a37fb | 89ce5dd235f90f591f751e5a7fb183249604e1b1227b8de1d0fc1dae93899c85 | 30cfa21231df445d22d0062f49d9a1f4e22c8648e397bbee09958d738616136b |
| episode-boundaries | fc0e1ee0d09c7f2a1806ec884ef8b3d4ec9f687ed68d6f1c1ee3bc25f2257e8e | 2346bd49e7d0cffcb604b2ef65fab75b7cc7c54681cf833603206b9793d5e772 | 49a7860b3abc1a932bd30cdc864bc5ab64bca050e65d28f4fa2a93934952165d | a6cd0107881ed754d48f4c5da56f2d0588210005199d42bfbec25363b858e801 |
| interrupted-and-censored | 08d068fdb8dc25823d46e929859b0920001f454883ae7cada6b3454ea2028779 | cdddec6e854b2992115748bcbcf44f95fa22c828c875aaead10f5a97032840f7 | 5ada5faade8b34fc6c055cba6367cf67ef275d1a830aa6d0bd58277bb49bac91 | d9a4080e1f430f48061c56e24b7357faaeea4921f5ab5f87008dd3ddf05c9271 |
| receipt-correlation | a30b53324821d39258676596f94e63d4ad7f90d3d92a1b8a2d32512ebe47be47 | 47f0e54e709a4e366e073e962ce968bb2ab25e5d4e30c7713c24b2fa39bd909a | 728d36844d17e04622a8d9125a53d906890300b902a9fe2cd9b1a832b123ce7e | 0bfe91ded0bca1ace5a8c1ae1e75952445b138d3a9643b52c87c9cbe84b195f1 |
| status-correlation | 5f6f93a9c36ce4db2085fa901421cb34d1380b6efb8bfec8dcc1c5db2573ca61 | 5dae37c8d08cebe7e53b9fe1fdb789e4a30c938076e1f7f0942d10ebcffe9a0d | 6af97862d0b8e5ffc79ea0c5c307323ba1203395fa51ae9b6e8b9d7322a5df67 | 1629cc555af3e1c7c34b6b74a27834177a3bffd04873f159596f1fad4767e989 |
| three-vehicle-baseline | 334d3e95fbbaf221b89d4859f7fa294181b8f409c865bf6edacc8248b4202ed7 | 855e997e4b8c64042444c0eb200b54e1456f2c9be2322f34689038792a16ffee | dd2d3c4a97c27c0981e9e648387c0f9c0121c00968209c0c0a640d29d5e46d04 | c1de64480cb10be65960bf320ac2046efd147c0ebd2950f28e88473b2d4d679f |

Baseline counted five rows, three eligible health records, one duplicate
and one MALFORMED_JSON reject. Episode-boundaries produced two onsets,
one 2100-ms sample, a 2100-ms mean and one right-censored exclusion.
The unequal-sample case counted three samples totaling 6400 ms and a mean
of 6400 divided by 3 ms. Empty sample sets report zero count and null mean.
All checked outputs carry SYNTHETIC_CHECK scope.
