# Final live CARLA runtime evidence: figures, captions and rubric coverage

Recorded 2026-12-05 UTC on the local demo stack (`DEMO_JOINED_CARLA`). Runtime
`emmanuel/integration/v2-e2e-demo` at `d1065698ce7aa969c25fd34297975d3ea5083bda`; report
baseline main `99187494258993ff093921e4c3720e54605576c1`. Test conditions, raw files,
failed trials and limitations:
[evidence/v2/emmanuel/final-runtime-acceptance](../evidence/v2/emmanuel/final-runtime-acceptance/README.md).
This is demo evidence (5 Hz forwarding, synthetic session IDs), not the V2 acceptance run.
Replace `X` with the figure number. This page adds to the figure list in
[README.md](README.md) and supplies the CARLA evidence for the [rubric index](evidence_index.md).

## Screenshots

| Figure | Suggested caption | Acceptance | Source |
|---|---|---|---|
| [00](screenshots/v2-carla/00-carla-vehicle-001-chase-camera.jpg) | Fig. X. Frame from a temporary CARLA chase camera behind vehicle-001 in Town10HD during the live three-vehicle session. | V2-01 | run 1 `carla-vehicle-001-chase.png` |
| [01](screenshots/v2-carla/01-fleet-three-vehicles-healthy.jpg) | Fig. X. Fleet overview with all three CARLA-backed vehicles available and healthy, evaluated at 01:36:40Z. | V2-01, V2-03 | run 3 |
| [02](screenshots/v2-carla/02-vehicle-telemetry-provenance.jpg) | Fig. X. Vehicle telemetry for vehicle-001: speed and front LiDAR distance from CARLA, battery, coolant temperature and pressure, and tire pressure labelled synthetic, with event, session, sequence and frame. | V2-01 | run 3 |
| [03](screenshots/v2-carla/03-diagnostics-obstruction-critical-vehicle-002.jpg) | Fig. X. Dashboard LiDAR obstruction on vehicle-002: the action succeeded and vehicle-002 is critical while vehicle-001 and vehicle-003 stay healthy. | V2-02, V2-03, V2-04 | run 3 |
| [06](screenshots/v2-carla/06-diagnostics-recovered-action-history.jpg) | Fig. X. After the clear, vehicle-002 is healthy with no faults; the action history correlates both actions with their action and trace IDs. | V2-02, V2-04 | run 3 |
| [07](screenshots/v2-carla/07-fleet-sensor-failure-vehicle-001.jpg) | Fig. X. Sensor failure injected on vehicle-001 from the demo controls: critical `LIDAR_SENSOR_FAILURE`, LiDAR unavailable, peers healthy. The views are last known because the twins lagged. | V2-02, V2-03 | run 3 |
| [04](screenshots/v2-carla/04-diagnostics-native-reads-unavailable.jpg) | Fig. X. uProtocol health and OpenSOVD trouble-code reads report the service as unavailable in the CARLA demo stack, which runs no native services. | V2-04 (unavailable handling); V2-06 not met here | run 3 |
| [10](screenshots/v2-carla/10-performance-beam-carla-capture-rejected.jpg) · [11](screenshots/v2-carla/11-performance-beam-rejection-counts.jpg) | Fig. X. Performance page with the Beam summary of the CARLA capture: all 5,032 rows were rejected. The pipeline logged 5,020 provenance mismatches, 11 reference mismatches and one row outside the capture window. | V2-08 (gap) | run 1 Beam output |

## Measurement figures

| Figure | Suggested caption | Acceptance | Source |
|---|---|---|---|
| [CARLA scenario timing](performance/v2-carla-scenario-timing.svg) · [PNG](performance/v2-carla-scenario-timing.png) | Fig. X. Live CARLA command to first matching MQTT health or status message, median and range of passed trials. Sensor failure 5/5 passed, obstruction 2/5, dropout 5/5. Clear times include the 2 s C4 recovery window. | V2-02 | [trials.json](../evidence/v2/emmanuel/final-runtime-acceptance/run1-scenarios/trials.json) · [metrics.json](../evidence/v2/emmanuel/final-runtime-acceptance/run1-scenarios/metrics.json) |
| [Source to MQTT](performance/v2-carla-source-to-mqtt.svg) · [PNG](performance/v2-carla-source-to-mqtt.png) | Fig. X. CARLA source timestamp to MQTT observer latency per vehicle (medians 371, 377 and 452 ms; 1,779, 1,725 and 1,516 messages). Outliers from simulator stalls are hidden; maxima are about 212 s. | V2-01, V2-08 | [metrics.json](../evidence/v2/emmanuel/final-runtime-acceptance/run1-scenarios/metrics.json) |
| [Ditto readback](performance/v2-carla-ditto-readback.svg) · [PNG](performance/v2-carla-ditto-readback.png) | Fig. X. Ditto twin GET latency and v2 property size over the session: twins grow to 110–128 KiB, and persisted data lags the source by a median of about 34 s. Session degradation without rollover. | V2-03, V2-08 | [twin-readback.jsonl](../evidence/v2/emmanuel/final-runtime-acceptance/run1-scenarios/twin-readback.jsonl) |
| [Container CPU](performance/v2-carla-container-cpu.svg) · [PNG](performance/v2-carla-container-cpu.png) | Fig. X. Median and peak Docker CPU of the V2 demo containers in 5 s samples. V1 Ditto and an unrelated cluster ran concurrently. | V2-08 | [docker-stats.jsonl](../evidence/v2/emmanuel/final-runtime-acceptance/run1-scenarios/docker-stats.jsonl) |

## Table: live CARLA scenario results (run 1)

| Scenario | Passed | Inject → CRITICAL | Clear → HEALTHY | Isolation |
|---|---:|---|---|---|
| Sensor failure (vehicle-001) | 5/5 | 0.41 s (0.09–2.37) | 2.22 s (1.85–2.42) | Peers never carried the injected fault |
| Obstruction (vehicle-002) | 2/5 | 3.12 s (1.55–4.70) | 2.09 s (1.59–2.58) | Peers never received a command; a WARNING appeared in one window from traffic within 10 m |
| Dropout (vehicle-003) | 5/5 | pause → status silent 0.92 s (0.52–1.33) | resume → fresh health 0.23 s (0.06–0.51) | Peers kept publishing |

Obstruction failures: one 503 `PROVIDER_UNAVAILABLE` on inject; one clear that returned
202 but left the vehicle CRITICAL until the end of the capture; one trial not started.

## Rubric evidence coverage

| Criterion | Evidence (new in bold) | Remaining gaps |
|---|---|---|
| A. Product functionality and SDV integration (35) | **Live CARLA screenshots 00–07; scenario table; isolation per trial**; [V2 architecture](architecture/v2.svg); [diagrams](diagrams/); [scope and V2-01–08](../docs/08-project-scope-and-acceptance.md); [contracts](../docs/v2-interface-contracts.md) | No CARLA frame with all three cars; obstruction 2/5; demo-only fault routes for sensor failure and dropout (not in the action contract) |
| B. Data platform and pipeline (10) | **Recorded MQTT capture, Ditto readback, Beam run on CARLA capture (rejected)**; [observation flow](diagrams/observation-data-flow.svg); [contracts](../docs/v2-interface-contracts.md); [Beam README](../analytics/beam/README.md) | Beam rejects CARLA provenance (`pipeline.py:143`); receipts not captured; persistence confirmed by readback only |
| C. Vendor skills (10) | [Verification summary](verification/README.md); `skills/` originals and provenance | No new evidence in this run |
| D. Skill customization (20) | [TDD comparison](../docs/findings/v2-tdd-skill-comparison.md); [TDD skill v1.0.0](../skills/v2/emmanuel/test-driven-development/README.md); [debugging study](../evidence/v2/task-1/skill-evaluation.md); [frontend comparison](../docs/findings/v2-frontend-skill-comparison.md) | No new evidence in this run |
| E. Verification, validation and quality (10) | **Negative cases live: 503 provider failure, clear without recovery, native services unavailable, cold-start capacity failure (run 2)**; [CI summary](verification/README.md) | Mocked vs integrated is labelled per artifact; no full V2 acceptance run |
| F. DevOps, measurement, stage comparison (10) | **Repeated CARLA detection and recovery (n=5 per scenario), source-to-MQTT, Ditto readback, CPU and memory, session degradation, rerun scripts**; [stage comparison](../docs/findings/mvp-v1-v2-comparison.md) | 5 Hz demo, not C2 10 Hz; concurrent containers; obstruction n=2 passed |
| G. Portfolio and accountability (5) | Evidence owner and revisions recorded; PR history | Final release reference and demonstration video not in this branch |

Not available in this stack: Kanto restart (Linux pilot only), live uProtocol/OpenSOVD
reads, session rollover, receipt-confirmed persistence.
