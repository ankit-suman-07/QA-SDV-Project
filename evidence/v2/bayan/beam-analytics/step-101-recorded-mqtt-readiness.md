# Step 101 recorded MQTT capture readiness

December 1, 2026. Branch bayan/feature/v2-beam-analytics at base
52bebe38b626530223d74113e8bdc6735bb7a449. The production pipeline and
episode module retain SHA-256 hashes
6f2a1b40108d8bf4b39f97584880440ae1c6e34e4abd6aabceddba7a3934271e and
5953ed70737e9e448a12f7e7914e90b886987bbd20bf67d902f52e488d0f1c45.

**Blocked.** The V2 acceptance runbook defines normalized health rows
with boundary, topic and payload and asks operators to retain raw
sanitized data. The approved Beam capture schema also defines status
and healthReceipt rows with optional observedAt and observerElapsedSeconds.
No authoritative raw production recorder format or representative V2
health/status/receipt capture with collector clock and window metadata
was found in the checked repository. The tracked V2 evidence scan covered
17 JSONL files. None contained these MQTT rows. The files cover CARLA
source and runner samples, extraction review, and native OpenSOVD
responses. Beam fixtures are synthetic. Local development replay capture
uses mosquitto_sub verbose topic/payload output without observation
timestamps. Its sdv/+/v2/+ subscription misses the nested receipt topic.
The integration MQTT verification routes synthetic ACL probe bytes.
The V2 measurement calculator consumes selected identity/timestamp trial
rows and is not a raw recorder.

V1 evidence includes topic/event JSON, demo collector rows with receivedAt
UTC, QoS and retain, and acceptance collector rows with monotonic time,
QoS, retain, valid and event. Those use the V1 health topic and envelope.
Their observer timestamps can document those V1 runs. They do not supply
V2 session/generation identity, status or C5 receipt timing.

## Smallest proposed capture handoff

Use a read-only authorized observer and keep each raw delivery in file
order with topic, exact payload bytes (base64 in a JSONL wrapper if needed),
observedAt UTC, observer elapsed seconds when measured on the same monotonic
clock, and observed QoS/retain metadata. Agree the exact raw wrapper against
one representative capture before writing a normalizer. Record the explicit
health, status and nested health/receipt subscriptions, successful SUBACKs,
capture bounds, cutoff, observer clock origin, collector identity and revision,
authorized session roster, provenance, and any gaps. Uncollected channels
remain NOT_CAPTURED. Capture timing cannot be reconstructed from source,
processing or evaluation time.

An offline normalizer would route exact V2 topics to the existing health,
status and healthReceipt boundaries, validate strict UTF-8 JSON and C5
identity without rewriting source timestamp spelling, retain duplicates and
file order, and preserve rejected raw records with their evidence. Keep
the original bytes and their SHA-256 in run metadata via the existing
sidecar reference mechanism. Hash normalized JSONL independently as
captureSha256, including newlines. Record capture implementation revision
and the separate analytics revision. RECORDED_MQTT denotes recorded delivery
provenance. A receipt supports health persistence only with matching identity
and authenticated ingress provenance. Neither transport nor a captured status
can establish a Ditto status write. Maintain null for unavailable evidence.

Both approved schemas already allow RECORDED_MQTT. The current pipeline
explicitly gates scope and health provenance to synthetic input. No code
or test was added against an unapproved raw format. The positive confirmed
recovery evidence gate remains outside this task.

## Existing regression

With the pinned offline Docker prefix in
[checkpoint-2-baseline.md](checkpoint-2-baseline.md), and
/work/velocitas-app/app/src appended to PYTHONPATH:

```powershell
docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_analytics.py tests/test_c5_fingerprint.py tests/test_c5_replay_ledger.py tests/test_c5_ditto_store.py velocitas-app/app/tests/test_v2_receipt_gate.py --tb=short
```

Exit 0 with 202 passed and five passing subtests. No services started.
