# Checkpoint 2 C5 receipt correlation

November 30, 2026. Branch bayan/feature/v2-beam-analytics, base
52bebe38b626530223d74113e8bdc6735bb7a449. Tested uncommitted pipeline revision
sha256:2dbe6e9af934716b197bb41fcb4753912db602dea1601b916837fad1829c0171.

The previous RED reached the synthetic health-only manifest guard.
The updated guard admits an explicitly captured receipt channel, while
status, readback, and disposition channels remain outside this slice.
DirectRunner validates both row types, groups health payloads by scoped
event ID, and joins conflict-free health observations to receipts by
vehicle, session, generation, event ID, sequence, frame and exact wire
source timestamp. A join emits at most one confirmation per health key.
The receipt interpretation assumes the capture preserves the provenance
of authenticated C5 ingress. Correlated rate uses the capture window.

## Reproduction and results

Used Python 3.12.16, Apache Beam 2.78.0 and Linux aarch64 from the offline
Docker prefix in [the baseline record](checkpoint-2-baseline.md). The worktree
mount was read-only. The temporary mount supplied the existing rfc8785 0.1.4
package and received exports. PYTHONPATH also included
/work/velocitas-app/app/src for the receipt gate tests.

```powershell
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_analytics.py -k test_receipt_correlation_separates_observed_and_persisted_health
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_analytics.py tests/test_c5_fingerprint.py tests/test_c5_replay_ledger.py velocitas-app/app/tests/test_v2_receipt_gate.py
py -3.12-arm64 -B -m pytest -p no:cacheprovider -q tests/test_v2_mqtt_subscriber.py
foreach ($beamFixture in @('three-vehicle-baseline','receipt-correlation')) {
    foreach ($beamRun in @(1,2)) {
        $beamFixtureRoot = "tests/fixtures/v2/beam/$beamFixture"
        docker run @beamDocker -m analytics.beam.pipeline --manifest "$beamFixtureRoot/manifest.json" --capture "$beamFixtureRoot/capture.jsonl" --output-dir "/scratch/checkpoint2-$beamFixture-$beamRun"
    }
}
git diff --check
```

All commands above exited 0. The focused test reported one pass. The Beam
and C5 suite reported 163 passes. The subscriber suite reported 35 passes
on Windows CPython 3.12.10 ARM64 with its existing paho.mqtt 2.2.0. An earlier
container run including the subscriber suite exited 1 with 196 passes
and two import failures because paho was absent from the SDK image.
No packages were installed. Python AST parsing and whitespace checks
on tracked and untracked files passed.

Both fixture exports repeated byte-for-byte. A separate offline Python
probe fed through the same Docker prefix exited 0 and round-tripped all
35 baseline and 36 receipt CSV fields to their typed JSON values. It
also verified zero with an empty captured receipt channel, null with
an undeclared channel, validation rejection for the wrong topic, and
exclusion of a conflicted health identity despite a matching receipt.
The baseline summary still equals the approved expected fixture.

| Fixture | Artifact | SHA-256 |
|---|---|---|
| Three-vehicle baseline | summary.json | 334d3e95fbbaf221b89d4859f7fa294181b8f409c865bf6edacc8248b4202ed7 |
| Three-vehicle baseline | summary.csv | 855e997e4b8c64042444c0eb200b54e1456f2c9be2322f34689038792a16ffee |
| Three-vehicle baseline | run-metadata.json | 1b620faad5ea604678c233990c2820bfe72a5c0693a722ad4984ddfbca59ad8a |
| Receipt correlation | summary.json | a30b53324821d39258676596f94e63d4ad7f90d3d92a1b8a2d32512ebe47be47 |
| Receipt correlation | summary.csv | 47f0e54e709a4e366e073e962ce968bb2ab25e5d4e30c7713c24b2fa39bd909a |
| Receipt correlation | run-metadata.json | 76147bd1170e4dc21d1c425e7b5dbd29c9316e55ebed2729177f577b8ff37c37 |

The receipt capture JSONL SHA-256 is
84d1b9d53a341042b3143852b968eec315dedb9a8da0a3858003079808435427.
It produced three observed and two receipt-confirmed health observations.
Vehicle coverage was 3/3 observed and 2/3 confirmed. Four-second window
rates were 0.75 and 0.50 events per second respectively. Parser rejects
were zero, analytics validation rejects one, and ingress rejects null.
These are synthetic fixture results. No live services or capture ran.
