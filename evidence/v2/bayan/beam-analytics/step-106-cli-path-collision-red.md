# Step 106 CLI path collision RED

December 1, 2026. Branch bayan/feature/v2-beam-analytics, base
52bebe38b626530223d74113e8bdc6735bb7a449. The production pipeline retained
SHA-256 c904f410a7361c3af5d3b0738735751f5b8d06da07032965a1747616662af2c6.

The CLI takes a manifest, capture and optional checked sidecars. Export
writes summary.json, run-metadata.json and summary.csv. A manifest copy
named summary.json in the output directory was replaced with the summary
while the CLI exited 0 with empty stderr. The new parameterized test
snapshots every input and output destination, including pre-existing and
absent outputs, then restores each changed disposable input before asserting
the CLI result. No repository fixture is used as a writable target.

| Alias case | Input SHA-256 before CLI | Input SHA-256 after CLI, before restoration |
|---|---|---|
| Manifest using relative dot | a27c718344072ef1dd2b5817723cafec3b3cf8312c9a0a5bf2dcc5df5d0d7c21 | 334d3e95fbbaf221b89d4859f7fa294181b8f409c865bf6edacc8248b4202ed7 |
| Capture using relative parent | cea6d19d3b211f23775aebffb2a896e734f0ad49f1b213c67a192c0919c17f58 | 855e997e4b8c64042444c0eb200b54e1456f2c9be2322f34689038792a16ffee |
| Sidecar at metadata path | d7dfbd8e16f0aa823630b0433a4483720f3c6164ab48c423b582b2220dbfd2d8 | a1bb0b83be983aab90496affcc2d9499b86e50e5766e9b53ba431761aafadc19 |
| Manifest through a symbolic link | a27c718344072ef1dd2b5817723cafec3b3cf8312c9a0a5bf2dcc5df5d0d7c21 | 334d3e95fbbaf221b89d4859f7fa294181b8f409c865bf6edacc8248b4202ed7 |
| Capture through a hard link | cea6d19d3b211f23775aebffb2a896e734f0ad49f1b213c67a192c0919c17f58 | 855e997e4b8c64042444c0eb200b54e1456f2c9be2322f34689038792a16ffee |

All five cases exited 0. The sidecar output contains its supplied path,
so its overwritten metadata hash records this particular temporary run.

The pinned Linux ARM64 container supported both symbolic and hard links on
the test filesystem. A case-variant alias was skipped because the filesystem
was case-sensitive. This run did not establish case-insensitive Windows
behavior. The test discovers that capability and skips unavailable links.

Using the Docker prefix in [checkpoint-2-baseline.md](checkpoint-2-baseline.md),
with /work/velocitas-app/app/src appended to PYTHONPATH:

```powershell
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_cli_paths.py --tb=short
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_status_readback.py tests/test_v2_beam_analytics.py tests/test_c5_fingerprint.py tests/test_c5_replay_ledger.py tests/test_c5_ditto_store.py velocitas-app/app/tests/test_v2_receipt_gate.py --tb=short
git diff --check
```

The new suite exited 1 with five failures, one pass, and one skip. The
positive control exported approved JSON and equivalent typed CSV, verified
sidecar metadata, and reused a separate output directory with byte-identical
outputs and unchanged inputs. The existing suite exited 0 with 231 passes
and eight passing subtests, including the numeric-token fix. Syntax, fixture
hash and tracked/untracked whitespace checks passed. Production, schema and
the Durable Session Rollover worktree were unchanged.
