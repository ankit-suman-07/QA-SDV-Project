# Beam baseline DirectRunner verification

November 30, 2026. Branch bayan/feature/v2-beam-analytics, base
52bebe38b626530223d74113e8bdc6735bb7a449. The tested uncommitted
pipeline revision is
sha256:bdcbc4c26e1daa4869b176baa13b1612c18a15c6f4ca526a12b3791d53cefada.

The existing RED test drove the first implementation slice. The same
fixture passed on the digest-pinned Linux ARM64 image using Beam 2.78.0,
Python 3.12.16 and BundleBasedDirectRunner. No operational services ran.
The Windows host's existing pure-Python rfc8785 0.1.4 package was copied
into the temporary run directory and exposed through PYTHONPATH.

From the Beam worktree, with the temporary directory assigned to
$beamTemp and the package copied under its deps directory, the PowerShell
command prefix was:

```powershell
$beamImage = 'apache/beam_python3.12_sdk@sha256:5f236009fe91e9243ccfbc872440045f27eb29f3f7ba3d52468b47797fbf0a98'
$beamDocker = @('--rm','--pull=never','--platform','linux/arm64','--network','none',
    '--mount',"type=bind,source=$((Get-Location).Path),target=/work,readonly",
    '--mount',"type=bind,source=$beamTemp,target=/scratch",
    '--workdir','/work','--env','PYTHONPATH=/work:/scratch/deps',
    '--entrypoint','python',$beamImage,'-B')
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_analytics.py tests/test_c5_fingerprint.py tests/test_c5_replay_ledger.py
docker run @beamDocker -m analytics.beam.pipeline --manifest tests/fixtures/v2/beam/three-vehicle-baseline/manifest.json --capture tests/fixtures/v2/beam/three-vehicle-baseline/capture.jsonl --output-dir /scratch/out
```

Both commands exited 0. Pytest reported 134 passed. DirectRunner processed
the bounded synthetic capture with SHA-256
cea6d19d3b211f23775aebffb2a896e734f0ad49f1b213c67a192c0919c17f58.
The version 1.0.0 JSON equals the approved expected-summary fixture.
All 35 CSV fields round-trip to the same typed JSON values.

An offline verification probe additionally ran the pipeline with one
conflicting variant of the duplicated event and a misrouted event. It
reported two unique observations, three conflicting deliveries, four
validation rejects and one parser reject. An optional supplied sidecar
was recorded only after its SHA-256 matched. A wrong checksum was rejected
before export, and the verified sidecar did not change summary metrics.

| Artifact | SHA-256 |
|---|---|
| summary.json | 334d3e95fbbaf221b89d4859f7fa294181b8f409c865bf6edacc8248b4202ed7 |
| summary.csv | 855e997e4b8c64042444c0eb200b54e1456f2c9be2322f34689038792a16ffee |
| run-metadata.json | 97b575216dddc1aa00dc05cf5058a8ab1b58a2a7a5a27da78fd34f7d47d9672f |

The outputs repeated byte-for-byte. CSV uses sorted dotted field paths
and JSON-encoded cells. The approved manifest and summary schemas are
closed to extra fields. The separate run-metadata.json records the
pipeline content revision and optional sidecar references with checksums.
Checksum verification establishes integrity only. Persistence and ingress
rejection values remain null. Recorded MQTT, status/receipt joins,
disposition parsing and fault/recovery analysis remain pending.
