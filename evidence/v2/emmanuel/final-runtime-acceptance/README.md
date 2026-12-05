# Final live CARLA runtime evidence (2026-12-05 UTC)

**Owner:** Emmanuel · **Scope:** `DEMO_JOINED_CARLA` on the local demo stack. This is
runtime evidence for the report, **not** the V2 acceptance run: the demo forwards every
2nd CARLA frame (5 Hz, not V2-C2 10 Hz), uses synthetic generation-1 session IDs and
demo-only capacity settings ([demo branch notes](https://github.com/ankit-suman-07/QA-SDV-Project/blob/emmanuel/integration/v2-e2e-demo/evidence/v2/emmanuel/e2e-demo/README.md)).
No acceptance criterion is claimed as passed here.

## Revisions

| What | Revision |
|---|---|
| Report baseline (this branch starts here) | main `99187494258993ff093921e4c3720e54605576c1` |
| Runtime (CARLA chain) | `emmanuel/integration/v2-e2e-demo` at `d1065698ce7aa969c25fd34297975d3ea5083bda` (pushed) |
| Beam pipeline used for the analytics attempt | main `9918749` (`analytics/beam/pipeline.py`). The `implementationSha` inside the Beam outputs is the runtime SHA under analysis (`d1065698…`), taken from the manifest; the pipeline code is identified by `analyticsPipelineRevision` in the same files |

Main does **not** contain the CARLA end-to-end launcher: `scripts/v2-e2e-up.sh`,
`scripts/v2-e2e-down.sh`, `scripts/v2_e2e_gateway.py` and the demo dashboard buttons exist
only on the demo branch (39 files, +2,500 lines relative to main). The demo branch is 20
commits ahead of and 12 behind main. The 12 main commits since its base `61c7947` add the
CARLA-free synthetic demo (#96), the TDD skill evaluation (#94) and a Beam pipeline change.
None of them changes a file the CARLA chain runs, so the runtime was taken from the pushed
demo revision unchanged.

## Environment

Apple M5, 16 GiB, macOS 27.2.1; Docker 29.9.2 (10 CPUs, 7.7 GiB to the VM); CARLA 0.9.15
under Wine (Sikarugir), Town10HD_Opt, spawn points `1,88,105`, three cars on autopilot;
Python 3.12.16, paho-mqtt 2.1.0; Apache Beam 2.78.0 for the analytics attempt.
**Concurrent load:** when Docker started, the V1 Ditto stack (`qa-sdv-v1-ditto-*`) and an
unrelated `agones-check-control-plane` container (plus three short-lived unnamed containers: `beautiful_haibt`, `pedantic_curie`, `sweet_rosalind`; probably the launcher's `docker run --rm` CARLA client checks, not verified) restarted by their own restart policies
and ran throughout run 1 (agones median 69 % CPU, peak 390 %). They were not stopped
(not part of this task). Their samples are in `docker-stats.jsonl` and are listed in
`metrics.json` → `concurrentNonDemoContainers`. They inflate host load.

## Sessions

Every `v2-e2e-up.sh` start is a new isolated session with new credentials, a new V2
Ditto volume and new session IDs.

| Session | Runtime | Purpose | Outcome |
|---|---|---|---|
| Run 1 | `runtime-20261205T011832Z` | Scripted scenarios and measurements, no dashboard open | 30 s healthy baseline; 15 trials (12 passed, 3 failed); 3 min idle recording |
| Run 2 | `runtime-20261205T013228Z` | Dashboard capture | **Failed at start:** CARLA had just been restarted cold; producers reported source silence, the ingress rejected 107 status events with `C5_REPLAY_CAPACITY` and hit 3 `DITTO_TIMEOUT`s; all twins STALE. Stopped with `--keep-carla`. Log: [run2-coldstart-failed/ingress.log.gz](run2-coldstart-failed/ingress.log.gz) |
| Run 3 | `runtime-20261205T013455Z` | Dashboard capture (CARLA kept warm) | Screenshots of all four pages, obstruction and sensor failure from the dashboard |

Start: `bash scripts/v2-e2e-up.sh` (exit 0 each time). Stop:
`bash scripts/v2-e2e-down.sh --keep-carla` between runs 2 and 3, and
`bash scripts/v2-e2e-down.sh --close-carla` after run 3. Leftover publisher processes from an
earlier demo at 17:56Z were stopped with `v2-e2e-down.sh` before run 1.

## Run 1: scenarios ([run1-scenarios/](run1-scenarios/))

```sh
python evidence/v2/emmanuel/final-runtime-acceptance/run_scenarios.py \
  "$HOME/Library/Application Support/qa-sdv-v2-e2e/runtime-20261205T011832Z" <out> 5 180
```

Exit 0. [run_scenarios.py](run_scenarios.py) subscribes over TLS as `c5-ingress`
(read-only ACL, own client ID; a demo shortcut) to `sdv/vehicle-00N/v2/{health,status}` and
records every message with observer UTC and monotonic time
([capture.jsonl.gz](run1-scenarios/capture.jsonl.gz): 5,032 rows, 5,020 health, 12 status).
In parallel it samples each twin's `features/v2/properties` from Ditto every 5 s
([twin-readback.jsonl](run1-scenarios/twin-readback.jsonl)) and `docker stats` every 5 s
([docker-stats.jsonl](run1-scenarios/docker-stats.jsonl)). It also subscribed to
`…/v2/health/receipt`, but the broker ACL lets only each vehicle's producer read receipts,
so [receipts.jsonl](run1-scenarios/receipts.jsonl) is empty: that is a permission result,
not evidence that no receipts were sent. Commands and their HTTP results:
[actions.jsonl](run1-scenarios/actions.jsonl); per-trial results:
[trials.json](run1-scenarios/trials.json); console: [driver.log](run1-scenarios/driver.log).

Scenario commands:

- **Obstruction:** backend V2 action API `POST /api/v2/diagnostics/actions` with
  `LIDAR_OBSTRUCTION` (vehicle-002).
- **Sensor failure:** the demo-only provider route `POST :8191/api/v1/fault` with
  `SENSOR_FAILURE` (vehicle-001).
- **Dropout:** the same route with `SOURCE_PAUSE` (vehicle-003). The two demo routes are not
  in any contract.

Each trial waits for HEALTHY, injects, holds 5 s (8 s for dropout), clears, then waits for
HEALTHY with no faults and recovery `NONE`. Failed trials stay in the count; none was retried.

| Scenario (target) | Trials | Passed | Inject → CRITICAL (median, min–max) | Clear → recovery IN_PROGRESS | Clear → HEALTHY |
|---|---:|---:|---|---|---|
| Healthy baseline (all) | 30 s | — | 448 of 449 health messages HEALTHY; the other was vehicle-002 WARNING `LIDAR_OBSTRUCTION` (traffic within 10 m) | — | — |
| Sensor failure (vehicle-001) | 5 | **5** | **0.41 s** (0.09–2.37) | 0.33 s (0.24–0.44) | **2.22 s** (1.85–2.42) |
| Obstruction (vehicle-002) | 5 | **2** | 3.12 s (1.55–4.70) | 0.37 s (0.33–0.41) | 2.09 s (1.59–2.58) |
| Dropout (vehicle-003) | 5 | **5** | pause → status `sourceSilent=true`: **0.92 s** (0.52–1.33) | — | resume → fresh health: **0.23 s** (0.06–0.51) |

- **Sensor failure:** the first fault message was already CRITICAL `LIDAR_SENSOR_FAILURE`
  in every trial (missing sensor is CRITICAL in C4).
- **Dropout:** no health message was published for the target during any pause (0 in each
  trial); silence was reported on the status topic, and the last health was kept, as C4
  requires.
- **Obstruction failures** (recorded, not investigated further):
  - **Trial 3:** inject rejected, HTTP 503 (the same `PROVIDER_UNAVAILABLE` seen in
    earlier demo runs). The clear was still sent and vehicle-002 was HEALTHY 0.24 s later.
  - **Trial 4:** CRITICAL after 5.50 s. The clear returned 202, but vehicle-002 then stayed
    CRITICAL `LIDAR_OBSTRUCTION` at about 4 m, with only 14 health messages in the next
    3.5 min, until the end of the capture. The backend log of run 1 was overwritten by
    run 2, so the action outcome after 202 is not recorded.
  - **Trial 5:** not started, because the target was not HEALTHY within 45 s.
- **Isolation:** in every trial window the two peers carried **no** injected sensor
  failure. In 3 windows a peer showed WARNING `LIDAR_OBSTRUCTION` (dropout trials 1–2 and
  obstruction trial 3). These match the distance rule when traffic comes within 10 m; no
  command was sent to those vehicles. Per-window peer states: `trials.json` → `isolation`.

An earlier obstruction-only campaign on the same demo revision exists on a local branch
(`emmanuel/evidence/v2-demo-timing`) that is not pushed; it is not part of this evidence
and its numbers are not used here.

### Measurements ([metrics.json](run1-scenarios/metrics.json), [analyze.py](analyze.py))

Capture window 01:19:33.743Z–01:29:02.832Z (569 s).

| Metric | vehicle-001 | vehicle-002 | vehicle-003 |
|---|---:|---:|---:|
| Health messages (unique event IDs) | 1,779 (1,759) | 1,725 (1,704) | 1,516 (1,496) |
| Health throughput over the window | 3.13/s | 3.03/s | 2.66/s |
| Duplicate health deliveries (same event ID) | 20 | 21 | 20 |
| Source → MQTT observer, median / p95 | 371 / 3,413 ms | 377 / 3,456 ms | 452 / 3,967 ms |
| Ditto GET latency, median (max) | 65 ms (8,231) | 58 ms (4,693) | 47 ms (2,890) |
| v2 properties size, first → last | 1.7 → 128 KiB | 1.7 → 124 KiB | 1.7 → 110 KiB |
| Persisted source age at readback, median / p95 | 34.7 / 300.5 s | 33.5 / 300.7 s | 32.6 / 300.6 s |

- **Throughput and coverage:** the adapter forwards 5 Hz per vehicle. The observed 2.7–3.1
  health messages/s are below that because of CARLA stalls (catch-up bursts) and the target
  pauses and stops in the scenarios. Every vehicle was observed throughout (coverage 3/3).
- **Source → observer latency:** bimodal. The medians are a few hundred ms, but bursts
  after simulator stalls deliver frames up to about 212 s old (max), which is where the p95
  of several seconds comes from.
- **Persistence:** **observed MQTT is not confirmed persistence.** Receipts were not
  captured (see Limitations). Persistence is shown by Ditto readback only: `lastEventId` and
  the source timestamp of the twin.
  - The twins grew for about 6.8 min and then almost stopped growing; readback lagged the
    source by a median of about 34 s, rising to about 300 s.
  - This is the session degradation documented for the demo: each conditional write moves
    the whole twin, so writes slow as the C5 membership ledger grows.
  - Rollover is not in the live producer.
- **CPU and memory:** in [metrics.json](run1-scenarios/metrics.json) → `dockerStats`
  (median, min, max, p95 of 5 s samples per container). The figure shows V2 demo
  containers only.
- **Idle and the CARLA freeze:** the last 180 s were idle recording. At about 01:28:30Z a
  CARLA camera spawned for a screenshot ([carla_snapshot.py](carla_snapshot.py)) froze the
  simulator under Wine. The fleet runner timed out at 01:29:10Z (`carla-fleet.log`), so the
  last 10–30 s of idle data are affected. All trials ended before (last command
  01:25:34.806Z).

### Apache Beam

Command (from the main checkout, Beam 2.78.0 venv; capture decompressed first):

```sh
python -B -m analytics.beam.pipeline --manifest <run1>/beam-manifest.json \
  --capture <run1>/capture.jsonl --output-dir <run1>/beam
```

Exit 0. [beam/](run1-scenarios/beam/) holds main's pipeline (`analytics.beam.pipeline`, Beam
2.78.0, local DirectRunner) run on this capture with
[beam-manifest.json](run1-scenarios/beam-manifest.json). The manifest's `captureSha256`
is of the decompressed `capture.jsonl`, and it records health and status CAPTURED, receipts,
status readback and ingress dispositions NOT_CAPTURED.

**Result:** all 5,032 rows rejected (`PROVENANCE_MISMATCH` 5,020, `REFERENCE_MISMATCH` 11,
`OUTSIDE_CAPTURE_WINDOW` 1). The pipeline accepts only `provenance == "SYNTHETIC"`
(`analytics/beam/pipeline.py:143`), so it cannot analyse CARLA captures. This is a finding
for the Beam owner; the pipeline was not changed. The statistics above come from
[analyze.py](analyze.py), not from Beam. Beam analytics for V2 remain the synthetic runs
under `evidence/v2/ankit/`.

## Run 3: dashboard ([run3-dashboard/](run3-dashboard/))

The screenshots come from the in-app browser at a 1440×900 viewport, captured at 800×500.
The times are on-screen UTC.

| File | Shows |
|---|---|
| `01-fleet-three-vehicles-healthy.jpg` | Fleet: 3 vehicles AVAILABLE and HEALTHY (01:36:40Z) |
| `02-vehicle-telemetry-provenance.jpg` | Vehicles page for vehicle-001: speed 29 km/h and front LiDAR 50 m with provenance **CARLA**; battery 66 %, coolant 87 °C, front-left tire 224 kPa and coolant pressure 194 kPa with provenance **Synthetic**; event `vehicle-001-s1-384`, frame 4385 |
| `03-diagnostics-obstruction-critical-vehicle-002.jpg` | Dashboard Inject LiDAR obstruction on vehicle-002: SUCCEEDED, vehicle-002 CRITICAL `LIDAR_OBSTRUCTION`, vehicle-001 and vehicle-003 HEALTHY |
| `04-diagnostics-native-reads-unavailable.jpg` | uProtocol health RPC and OpenSOVD trouble-code reads: "Diagnostic service or vehicle data unavailable" (no native services in the demo stack) |
| `05-diagnostics-clear-accepted-stale-flicker.jpg` | Clear ACCEPTED; all three briefly STALE (backend 5 s threshold under load, reported to Ankit) |
| `06-diagnostics-recovered-action-history.jpg` | Clear SUCCEEDED; vehicle-002 HEALTHY, no faults; action history with both action and trace IDs |
| `07-fleet-sensor-failure-vehicle-001.jpg` | Dashboard Inject sensor fault on vehicle-001: CRITICAL `LIDAR_SENSOR_FAILURE`, LiDAR unknown, sensor unavailable; peers HEALTHY. All STALE (last known) by then |
| `08-fleet-sensor-cleared-stale-session-lag.jpg` | After Clear sensor fault: vehicle-001 HEALTHY (last known), all STALE about 5–7 s, the session lag |
| `09-performance-before-beam-config.jpg` | Performance page: V2 tiles pending; MVP/V1 historical comparison |
| `10-…`, `11-performance-beam-carla-capture-rejected/-counts.jpg` | Performance page with the run-1 Beam summary: 0 accepted, 5,032 validation rejects |

For 10 and 11 the summary was served by editing the runtime copy of
`performance.html` (adding `V2_BEAM_SUMMARY_URL`). No repository file changed.
`carla-vehicle-001-chase.png` (here and in run 1) is a frame from a temporary CARLA chase
camera. Only one camera per session succeeded: the second spawn froze the simulator both
times, so there is **no single CARLA frame showing all three cars**. The three cars are
shown by the three `role_name` actors, three independent event streams and the dashboard.

## Native diagnostics and lifecycle (not available in this stack)

| Item | Status |
|---|---|
| uProtocol health RPC | Unavailable: dashboard read returned "unavailable" (screenshot 04); no uProtocol service in the demo |
| OpenSOVD/CDA active faults and clearance | Unavailable: same |
| Kanto-managed Velocitas restart and health resumption | Not run: Kanto needs the Linux pilot; this stack is macOS |
| Session rollover and later twin updates | Not run: rollover is not wired into the live producer |
| Receipt-confirmed persistence | Not captured: the ACL lets only each vehicle's producer read `…/v2/health/receipt`; reusing producer logins was not authorized in this run |

## Limitations

- Demo stack, not acceptance: 5 Hz forwarding, synthetic sessions, demo capacity and
  Ditto overrides (see the demo branch notes). One host and one session per run.
- Five trials per scenario; obstruction has only 2 passed, so its medians are of n=2.
- Concurrent V1 Ditto and agones containers loaded the host during run 1.
- Observer credentials reuse the ingress login (read-only, separate client ID); this is a
  demo shortcut, to be raised with Ankit.
- Dashboard screenshots are 800×500 captures of the pane, not full-resolution.
