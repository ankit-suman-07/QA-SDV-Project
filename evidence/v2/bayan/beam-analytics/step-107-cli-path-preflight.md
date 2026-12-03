# Step 107 CLI path preflight GREEN

December 1, 2026. Branch bayan/feature/v2-beam-analytics, base
52bebe38b626530223d74113e8bdc6735bb7a449. Pipeline file SHA-256
f87930580b88f01009118ad006518c8ac5160b97a710aec6c5ca7252ebc7ac7a.
Analytics revision sha256:44c85b2d9b3d0e54a9d76828548fefd64d61d6c8d40120e9f3fcc5427fb81c03.
See [the original overwrite evidence](step-106-cli-path-collision-red.md).

The CLI checks all three output destinations before starting Beam or
writing. The checks protect the manifest, capture, supplied sidecars and
the Beam source and schemas it reads. Resolved path strings handle dot,
parent and symbolic aliases. Existing paths use filesystem identity checks
for hard links and case aliases. Existing output destinations are also
checked against each other. This is a preflight on the filesystem state
at that time. Concurrent path or link changes are outside its protection.

The five original collision cases returned CLI exit 2 and an actionable
collision message, with no changed or newly written outputs. A temporary
pytest logging hook recorded these hashes without editing the regression.

| Alias case | CLI exit | Input SHA-256 before and after |
|---|---:|---|
| Manifest via relative dot | 2 | a27c718344072ef1dd2b5817723cafec3b3cf8312c9a0a5bf2dcc5df5d0d7c21 |
| Capture via relative parent | 2 | cea6d19d3b211f23775aebffb2a896e734f0ad49f1b213c67a192c0919c17f58 |
| Sidecar at run-metadata destination | 2 | d7dfbd8e16f0aa823630b0433a4483720f3c6164ab48c423b582b2220dbfd2d8 |
| Manifest via symbolic link | 2 | a27c718344072ef1dd2b5817723cafec3b3cf8312c9a0a5bf2dcc5df5d0d7c21 |
| Capture via hard link | 2 | cea6d19d3b211f23775aebffb2a896e734f0ad49f1b213c67a192c0919c17f58 |
| Manifest via symbolic parent, independent probe | 2 | a27c718344072ef1dd2b5817723cafec3b3cf8312c9a0a5bf2dcc5df5d0d7c21 |
| Existing output-to-output hard link, independent probe | 2 | b8024142f728ea6e5e69e057c588ae65ec7ec287697c0855d4d88ddae09fc473 |

Using the pinned offline Docker prefix in
[checkpoint-2-baseline.md](checkpoint-2-baseline.md), with
/work/velocitas-app/app/src appended to PYTHONPATH:

```powershell
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_cli_paths.py --tb=short
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_cli_paths.py tests/test_v2_beam_status_readback.py tests/test_v2_beam_analytics.py tests/test_c5_fingerprint.py tests/test_c5_replay_ledger.py tests/test_c5_ditto_store.py velocitas-app/app/tests/test_v2_receipt_gate.py --tb=short
$beamBasetemp = '/scratch/case-probe-' + [guid]::NewGuid().ToString('N')
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_cli_paths.py -k case-insensitive --basetemp "$beamBasetemp" -rs
git diff --check
```

All commands exited 0. Focused Linux run 6 passed and 1 skipped. Full
Linux run 237 passed, 1 skipped and 8 passing subtests. The unchanged
case-insensitive test passed on the Windows-backed temporary bind mount,
with six deselections. The container's default filesystem is case-sensitive.
The Windows-backed test used the Linux Python process and does not establish
native Windows Python behavior. Safe output directory reuse passed.

Independent probes through `docker run -i @beamDocker -` exited 0.
The capture cases logged exit codes above and the export probe ran
`python -B -m analytics.beam.pipeline --manifest <manifest> --capture <capture> --output-dir <temporary-output>`
twice for each of the six fixtures. All safe CLI executions exited 0.
JSON and CSV matched the Step 105 hashes, every CSV reconstructed its
typed JSON, and both exports repeated byte-for-byte including run metadata.
Python AST checks and tracked/untracked whitespace checks passed. Existing
fixture files, the CLI regression and approved schemas were unchanged.

| Fixture | summary.json SHA-256 | summary.csv SHA-256 | run-metadata.json SHA-256 |
|---|---|---|---|
| confirmed-recovery | 0008ff401ac580f4efa67279a34cdfe984e3db19492a11359ed640f6db244aba | 095650c8d79507597994f5619658cbc5df4fb277bef813a250e27e61c93a37fb | 2630af85f608a748a66ae6e234c933b75f70860bc8f87ff6be852222de95b496 |
| episode-boundaries | fc0e1ee0d09c7f2a1806ec884ef8b3d4ec9f687ed68d6f1c1ee3bc25f2257e8e | 2346bd49e7d0cffcb604b2ef65fab75b7cc7c54681cf833603206b9793d5e772 | 768fef04d1ca3db3add5e1bf3b24eb421e5346e32f448e1d7e0b450f9d251b35 |
| interrupted-and-censored | 08d068fdb8dc25823d46e929859b0920001f454883ae7cada6b3454ea2028779 | cdddec6e854b2992115748bcbcf44f95fa22c828c875aaead10f5a97032840f7 | e9056d9236b845d6dcc9ad6e6bce23ca25208bdba540a0ad92f87593aa64fd84 |
| receipt-correlation | a30b53324821d39258676596f94e63d4ad7f90d3d92a1b8a2d32512ebe47be47 | 47f0e54e709a4e366e073e962ce968bb2ab25e5d4e30c7713c24b2fa39bd909a | 2b2ff16beb97b38c4cc28c942bf836a21daeb9b2923e863497c5e0a0f31f4a0b |
| status-correlation | 5f6f93a9c36ce4db2085fa901421cb34d1380b6efb8bfec8dcc1c5db2573ca61 | 5dae37c8d08cebe7e53b9fe1fdb789e4a30c938076e1f7f0942d10ebcffe9a0d | a43641266b0927397707a5088d08945e65338dd39cf278df9e5af578af85eb16 |
| three-vehicle-baseline | 334d3e95fbbaf221b89d4859f7fa294181b8f409c865bf6edacc8248b4202ed7 | 855e997e4b8c64042444c0eb200b54e1456f2c9be2322f34689038792a16ffee | 26217cde85488a96ee1c217a5b2114f58f4f54e60dc838f56e1a2c4fb8ebab3a |
