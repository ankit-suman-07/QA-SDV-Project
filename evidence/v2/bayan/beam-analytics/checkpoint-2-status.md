# Checkpoint 2 C5 status correlation

November 30, 2026. Branch bayan/feature/v2-beam-analytics, base
52bebe38b626530223d74113e8bdc6735bb7a449. Tested uncommitted pipeline
SHA-256 4ed6b0a4fd93fa5e962a374a9dfdd56d6ef01ada600b02c05e6df8f128dc9860.
The earlier manifest-guard failure is recorded in
[status-correlation-red.md](status-correlation-red.md).

Using the pinned offline Docker prefix in
[checkpoint-2-baseline.md](checkpoint-2-baseline.md), with
/work/velocitas-app/app/src appended to PYTHONPATH:

```powershell
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_analytics.py tests/test_c5_fingerprint.py tests/test_c5_replay_ledger.py tests/test_c5_ditto_store.py velocitas-app/app/tests/test_v2_receipt_gate.py --tb=short
foreach ($beamFixture in @('three-vehicle-baseline','receipt-correlation','status-correlation')) {
    foreach ($beamRun in @(1,2)) {
        $beamFixtureRoot="tests/fixtures/v2/beam/$beamFixture"
        docker run @beamDocker -m analytics.beam.pipeline --manifest "$beamFixtureRoot/manifest.json" --capture "$beamFixtureRoot/capture.jsonl" --output-dir "/scratch/status-$beamFixture-$beamRun"
    }
}
git diff --check
```

Each command exited 0. Pytest reported 196 passed, including the status,
receipt and baseline tests. A separate Python probe fed through
`docker run -i @beamDocker -` exited 0. It round-tripped all 35 baseline
and 36 receipt and status CSV fields to their JSON values. It confirmed
byte-identical repeat exports and exercised a late exact retry following
health supersession, conflicting status ID and revision reuse, and removal
of the superseded projection. Python AST validation and tracked and
untracked whitespace checks passed.

| Fixture | summary.json SHA-256 | summary.csv SHA-256 | run-metadata.json SHA-256 |
|---|---|---|---|
| Baseline | 334d3e95fbbaf221b89d4859f7fa294181b8f409c865bf6edacc8248b4202ed7 | 855e997e4b8c64042444c0eb200b54e1456f2c9be2322f34689038792a16ffee | 3c145f3fa29908fad2b3e425b647683e53021bd86dc29d9863190c245f6d6f32 |
| Receipts | a30b53324821d39258676596f94e63d4ad7f90d3d92a1b8a2d32512ebe47be47 | 47f0e54e709a4e366e073e962ce968bb2ab25e5d4e30c7713c24b2fa39bd909a | e7797ea4fb164b5460b00c05718c77af09b96dd57c388a788a1b8184d829195d |
| Status | 2a29322b317aad2d0646ce7300eec6a0a002ba0a63d9646855c016b9d374b87b | 5d6771d4338ffd271bd9c71e956193d5c75765bf16b0057c9f2f3459885b82e8 | 03136e24cad12c0c5c45115b0ac37fd759730be564b3751664b3eac9f6b983c2 |

The synthetic status fixture produced 3 observed health events, 2
receipt-confirmed health events, 3/3 observed and 2/3 confirmed coverage,
and rates of 0.75 and 0.50 events/s over four seconds. It produced 2
eligible statuses, 1 exact status retry, 3 validation rejects and 0 parser
rejects. Status readback was unavailable.

Indexed capture lines preserve observer delivery order. Beam groups status
and eligible health history by vehicle, session and generation. The replay
recognizes exact retries before checking the current reference, rejects
conflicting or stale deliveries, and applies a reset only to the matching
current observation. The opt-in projection verified revision and watermark
3 for vehicle-002, clearing IN_PROGRESS and recoveryStartedAt, setting
sourceSilent true, and preserving the original observation reference,
CRITICAL classification and LIDAR_OBSTRUCTION fault. This observed
projection does not establish a Ditto write or reconstruct live rollover.
The projection is separate from the CLI summary and CSV.
