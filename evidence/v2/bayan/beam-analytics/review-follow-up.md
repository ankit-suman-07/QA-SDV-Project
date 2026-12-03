# PR #87 review follow-up

2026-12-02. Started from PR head `c45e9290d6bcf51cd3d7596580852c7cb7092b3d`. Verification applies to the implementation and test content in the two review-fix commits on this branch, ending at the commit containing this record.

Python 3.12.16, Apache Beam 2.78.0 (local DirectRunner), jsonschema 4.26.0 and rfc8785 0.1.4. The targeted regressions initially reproduced an unsplit episode and a sub-microsecond capture window incorrectly rejected as zero-length. The gap-focused selection subsequently exited 0 with four passes and five passing subtests.

```sh
python -B -m pytest -p no:cacheprovider -q tests/test_v2_beam_analytics.py tests/test_v2_beam_analytics_details.py tests/test_v2_beam_boundaries.py tests/test_v2_beam_cli_paths.py tests/test_v2_beam_status_readback.py --tb=short
python -B -m analytics.beam.pipeline --manifest tests/fixtures/v2/beam/three-vehicle-baseline/manifest.json --capture tests/fixtures/v2/beam/three-vehicle-baseline/capture.jsonl --output-dir /tmp/qa-pr87-current-baseline
git diff --check
```

Pytest exited 0 with 64 passes, one filesystem-dependent skip and eight passing subtests. A continuous post-gap recovery retains a left-censored episode and the pre-gap episode remains GAP. Neither contributes a duration sample. The window regression checks the inclusive start, exclusive UTC and observer elapsed ends, rejection before the start, and a declared 300 ns duration. Window arithmetic uses exact fractional UTC instants before converting report numbers to JSON.

The baseline command exited 0. Its JSON summary and CSV matched the checked-in files byte for byte. The regenerated metadata and companion record carry the new analytics source digest, and all four example checksums passed.

Used the repository's verification-before-completion customization to match the evidence to the contract behavior and record the actual command results. Synthetic and offline evidence only. Joined live MQTT/Ditto and three-vehicle acceptance remain pending. Confirmed recovery duration remains unavailable without complete, ordered persistence evidence.
