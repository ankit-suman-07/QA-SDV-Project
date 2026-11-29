# Initial V2 integration environment verification

2026-11-29 UTC. Source baseline `49b4a169b3f87ffa5c29f6907075542b35409fe4`.
Runtime configuration was committed at `bedab25`. Live commands used
`integration/v2/verify.py` with Git blob
`897294a7241f5bcbd0604a256a7f7061b174b320` (included in this checkpoint).
Compatibility pins were #68 `8d753ebec616e0154c80a92950696dd3ce7371a5`,
#71 `dd5765c5b2f82d3b0cca8c450fcdcb7f999fa91b` and
#72 `9fea32b8c630cbde0b2cbc7c682bc9ac29832491`. All three PRs were open.

| Boundary | Command and expected outcome | Result |
|---|---|---|
| Synthetic, manifest and preflight | `python -B -m unittest tests.test_v2_integration_environment` | Exit 0, 4 tests. Three registered identities accepted, malformed/duplicate/noninitial sessions rejected, and an occupied Thing blocks provisioning writes. |
| Synthetic, shared fixtures | `python -B -m scripts.v2_dev.check` | Exit 0, 25 synthetic JSON files, 8 tests, local links checked. |
| Static | `sh -n integration/v2/setup-secrets.sh`, `git diff --check`, both Compose `config --quiet` | Exit 0. Ditto Compose reported the upstream obsolete version-field warning. |
| Pinned interface replay | Convert #71 `live-3/manifest.json` and construct #68's `HealthReceiptGate` for every result. Feed #72's `dropout-vehicle-003/manifest.json` as a negative case. | Exit 0. #71's original generation-1 ID was preserved and matched all three constructor identities. #72's archived generation 6 was rejected. No publication or authorization. |
| Live MQTT component | `python -B integration/v2/verify.py mqtt /tmp/qa-sdv-c5-prep-verify` with the repository's Paho 2.x environment | Exit 0. TLS, authenticated delivery across the four topic types for all three vehicles, anonymous denial, cross-vehicle publish denial and cross-vehicle delivery filtering, and producer receipt-publish denial. MQTT v5 exposes broker denial codes. |
| Live Ditto component | `python -B integration/v2/prepare.py provision-ditto`, then `python -B integration/v2/verify.py ditto /tmp/qa-sdv-c5-prep-verify` | Provisioning and final probe exit 0. Three policies and fresh Things, reader GET, reader write denial, wrong-password 401, create 201, duplicate creation 412, current ETag 204, stale ETag 412, matching readback and cleanup. |

Private Compose projects `qa-sdv-c5-prep-verify-mqtt` and
`qa-sdv-c5-prep-verify-ditto` used ports 18884 and 18084 on loopback.
Mosquitto 2.0.23 image manifest digest was
`sha256:6a332cc7a8dbe011cbc076180cbb76b37c6f0f55809682ea08e7980ef0112ad9`.
Ditto used upstream revision `5dbb05e6294e5ac0103506102baff9eab755d180` and
Ditto 3.8.4 services with a new named MongoDB 7.0 volume.
The first provisioning attempt stopped on policy readback. Ditto put the
default `importable: implicit` on each policy entry. Moved
`importable: never` into each entry, removed only the policy created by
that attempt using its ETag, then provisioned and verified successfully.
The conditional probe used a disposable feature and left the V2 feature
absent. The private projects were shut down with their volume retained.

## Pending for joined acceptance

Supply the recorded owner approval and actual fresh generation-1 CARLA
manifest before publishing. The synthetic fixture and replay check carry
no run authorization. Live probes did not run CARLA, real KUKSA publication,
the #68 producer/ingress, status overlay serialization, backend or dashboard.
Measure actual 10 Hz throughput and readback headroom before accepting a
180-second run. Verify receipt ordering/retry, source silence and recovery
and compare all three twins. The 30-minute run additionally needs authorized
rollover and verification of the durable cutover.

Used the repository's customized verification-before-completion skill to
map requirements to explicit negative cases and to keep command result,
runtime boundary and owner approval distinct.
