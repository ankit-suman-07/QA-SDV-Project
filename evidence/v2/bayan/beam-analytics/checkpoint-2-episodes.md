# Checkpoint 2 fault episodes and recovery

December 1, 2026. Branch bayan/feature/v2-beam-analytics, base
52bebe38b626530223d74113e8bdc6735bb7a449. Tested analytics source revision
sha256:2835a3b97f9b486602c4249148310ff13aa3b7b94e52afaab63fd754a2cd935d.
The revision hashes pipeline.py and episodes.py together. Original RED
results remain in [episode-recovery-red.md](episode-recovery-red.md).

Beam groups validated, deduplicated observations and status by authorized
vehicle, session and generation. Replay preserves delivery positions and
checks sequence, frame and exact source-time watermarks. Per-fault episode
tracking follows the accepted reset path. It requires the observed start of
a continuous recovery window, at least two source seconds, and source and
observer-monotonic sample gaps at most 0.5 seconds. A matching status reset
interrupts the window while retaining the fault. Synthetic capture clocks
exercise observed continuity. Live producer-clock continuity, independently
confirmed episode history, clear timing, and rollover continuity were not
established by these captures.

Using the Docker prefix in [checkpoint-2-baseline.md](checkpoint-2-baseline.md),
with /work/velocitas-app/app/src appended to PYTHONPATH:

```powershell
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_analytics.py -k BeamEpisodeContractTest --tb=short
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_analytics.py tests/test_c5_fingerprint.py tests/test_c5_replay_ledger.py tests/test_c5_ditto_store.py velocitas-app/app/tests/test_v2_receipt_gate.py --tb=short
foreach ($beamFixture in @('three-vehicle-baseline','receipt-correlation','status-correlation','episode-boundaries','interrupted-and-censored')) {
    foreach ($beamRun in @(1,2)) {
        $beamFixtureRoot="tests/fixtures/v2/beam/$beamFixture"
        docker run @beamDocker -m analytics.beam.pipeline --manifest "$beamFixtureRoot/manifest.json" --capture "$beamFixtureRoot/capture.jsonl" --output-dir "/scratch/recovery-final-$beamFixture-$beamRun"
    }
}
git diff --check
```

All commands exited 0. Focused pytest reported 5 passed and 5 deselected.
The full suite reported 201 passed. Python 3.12.16 and Beam 2.78.0 ran on
Linux ARM64 DirectRunner. Production summary writing validates schema
1.0.0. A separate synthetic probe through `docker run -i @beamDocker -`
exited 0 and verified +00:00 normalization to Z for summary endpoints and
that a 0.5000001-second source gap prevents certification. Windows CPython
3.12.10 AST checks passed. A Windows Python CSV and checksum probe exited 0.
All 35 or 36 fields in each CSV rebuilt their typed JSON summary, separate
metadata repeated byte-for-byte, and the CLI created no projection file.

| Fixture | summary.json SHA-256 | summary.csv SHA-256 | run-metadata.json SHA-256 |
|---|---|---|---|
| three-vehicle-baseline | 334d3e95fbbaf221b89d4859f7fa294181b8f409c865bf6edacc8248b4202ed7 | 855e997e4b8c64042444c0eb200b54e1456f2c9be2322f34689038792a16ffee | 0e4a849d5bdf83442999d80933160c1bde6cf266f254fc5f68204cf1eb36af0d |
| receipt-correlation | a30b53324821d39258676596f94e63d4ad7f90d3d92a1b8a2d32512ebe47be47 | 47f0e54e709a4e366e073e962ce968bb2ab25e5d4e30c7713c24b2fa39bd909a | f8aaa55057db83061998a4dce103a7dfe59bd0db564ae1ee825ea2e234c15f07 |
| status-correlation | 5f6f93a9c36ce4db2085fa901421cb34d1380b6efb8bfec8dcc1c5db2573ca61 | 5dae37c8d08cebe7e53b9fe1fdb789e4a30c938076e1f7f0942d10ebcffe9a0d | deb52aace8e2850699f6251f3b07f86904c124b4e5e8f00353fddc0383f78a99 |
| episode-boundaries | fc0e1ee0d09c7f2a1806ec884ef8b3d4ec9f687ed68d6f1c1ee3bc25f2257e8e | 2346bd49e7d0cffcb604b2ef65fab75b7cc7c54681cf833603206b9793d5e772 | ad24119db89495fd0aacc4b7984d404bc76d85a29f9662af2a3df4be1b2fda11 |
| interrupted-and-censored | 08d068fdb8dc25823d46e929859b0920001f454883ae7cada6b3454ea2028779 | cdddec6e854b2992115748bcbcf44f95fa22c828c875aaead10f5a97032840f7 | 50598829ed1f7cb487e0ea103937bc1daaa16264ff2c90b989a74bfd028c4738 |

The episode-boundaries fixture yielded two observed onsets, one completion
and one right-censored episode. Source UTC 00:00:00.250Z to 00:00:02.350Z
produced a 2.100-second published duration. The opt-in diagnostic independently
verified the 2.000-second recovery window beginning at 00:00:00.350Z.
Removing the 00:00:00.750Z row created a 0.900-second gap and suppressed
completion and duration for the GAP episode. The interrupted fixture
produced two right-censored obstruction episodes on separate vehicles and
one both-censored sensor failure with no invented onset. The authorized
silence reset cleared the recovery window and preserved the fault.
Confirmed and clear-to-recovery durations remained null.
