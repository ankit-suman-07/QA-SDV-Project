# V2 Apache Beam analytics

Run a bounded synthetic V2 capture through Apache Beam DirectRunner and export
schema 1.0.0 JSON, a typed CSV projection, separate run metadata, and companion analytics details. The CLI
reads files locally. It needs no MQTT, Ditto, CARLA, dashboard, or cloud service.
The CLI also accepts normalized recorded MQTT health, status and receipt rows
with a recorded implementation SHA. The synthetic demo records those inputs
from a running broker. Persistence evidence still requires the matching
receipt or readback channel.

## Pinned runtime

| Component | Pin |
|---|---|
| Platform | Docker Linux ARM64 |
| SDK image | apache/beam_python3.12_sdk@sha256:5f236009fe91e9243ccfbc872440045f27eb29f3f7ba3d52468b47797fbf0a98 |
| Image contents verified | Python 3.12.16, Apache Beam 2.78.0, jsonschema 4.26.0, pytest 9.1.1, pip 26.2.2 |
| Additional wheel | rfc8785 0.1.4 (pure Python), pinned by SHA-256 in [requirements.txt](requirements.txt) |

The digest pins the image and its bundled dependencies. The external wheel
supplies C5 canonical fingerprints. Pytest is for the verification suite.
The documented Beam/C5 suite does not need paho-mqtt.

## Prepare dependencies in PowerShell

Run these commands from the repository root with the pinned image already in
the local Docker cache. If the image is missing, an authorized download is
`docker pull --platform linux/arm64 $beamImage` after setting the variable
below. The remaining commands create a fresh scratch directory outside Git.

```powershell
$beamImage = 'apache/beam_python3.12_sdk@sha256:5f236009fe91e9243ccfbc872440045f27eb29f3f7ba3d52468b47797fbf0a98'
$beamTemp = Join-Path ([IO.Path]::GetTempPath()) ('sdv-beam-handoff-' + [guid]::NewGuid().ToString('N'))
$beamWheelhouse = Join-Path $beamTemp 'wheels'
New-Item -ItemType Directory -Path $beamWheelhouse | Out-Null
$beamMounts = @(
    '--mount', "type=bind,source=$((Get-Location).Path),target=/work,readonly",
    '--mount', "type=bind,source=$beamTemp,target=/scratch"
)
```

Place an already trusted copy of `rfc8785-0.1.4-py3-none-any.whl` in
`$beamWheelhouse`. If an external download is authorized and needed, run this
separate network-enabled command. It verifies the pinned wheel hash.

```powershell
docker run --rm --pull=never --platform linux/arm64 @beamMounts --entrypoint python $beamImage -B -m pip --disable-pip-version-check download --no-deps --no-cache-dir --only-binary=:all: --require-hashes --dest /scratch/wheels -r /work/analytics/beam/requirements.txt
if ($LASTEXITCODE) { throw 'Beam wheel download failed' }
```

The install and every command below disable container networking. Pip installs
only the verified wheel into the fresh scratch directory.

```powershell
$beamDocker = @('--rm','--pull=never','--platform','linux/arm64','--network','none') +
    $beamMounts + @('--workdir','/work',
    '--env','PYTHONPATH=/work:/scratch/deps:/work/velocitas-app/app/src',
    '--entrypoint','python',$beamImage,'-B')
docker run @beamDocker -m pip --disable-pip-version-check install --no-index --no-deps --no-cache-dir --no-compile --only-binary=:all: --require-hashes --find-links=/scratch/wheels --target /scratch/deps -r analytics/beam/requirements.txt
if ($LASTEXITCODE) { throw 'Offline Beam dependency setup failed' }
```

## Run the synthetic baseline

```powershell
$beamFixture = 'tests/fixtures/v2/beam/three-vehicle-baseline'
foreach ($beamExample in @('/scratch/baseline','/scratch/baseline-repeat')) {
    docker run @beamDocker -m analytics.beam.pipeline --manifest "$beamFixture/manifest.json" --capture "$beamFixture/capture.jsonl" --output-dir $beamExample
    if ($LASTEXITCODE) { throw 'Beam baseline failed' }
}
```

The run ID, capture window, authorized sessions, and capture checksum come
from the manifest. Use an output directory separate from the manifest, capture,
and optional sidecar files. A verified evidence artifact can be supplied with
`--sidecar NAME PATH SHA256`. The example needs no sidecars.

See the [checked-in synthetic outputs](examples/three-vehicle-baseline/README.md)
for checksums and expected values. The [capture and summary contracts](contracts/README.md)
describe timestamp and evidence semantics. CSV uses sorted dotted field
paths with JSON-encoded values, so numeric values and nulls retain their types.
The summary records observed and persistence-confirmed metrics separately. The
[versioned companion](contracts/analytics-details.md) reports disjoint captured-row
outcomes, rejection reasons, and observed fleet recovery aggregates.

To run the same offline verification suite:

```powershell
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_boundaries.py tests/test_v2_beam_analytics_details.py tests/test_v2_beam_cli_paths.py tests/test_v2_beam_status_readback.py tests/test_v2_beam_analytics.py tests/test_c5_fingerprint.py tests/test_c5_replay_ledger.py tests/test_c5_ditto_store.py velocitas-app/app/tests/test_v2_receipt_gate.py --tb=short
```

The case-insensitive CLI regression skips when the test directory is on a
case-sensitive filesystem.
