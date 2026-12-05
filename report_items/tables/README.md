# Report tables

**TABLE I. Functionality and vehicle coverage by delivery stage.**

| Stage | Input and vehicle coverage | Demonstrated behavior | Evidence boundary |
|---|---|---|---|
| MVP | One synthetic vehicle | Direct obstruction injection and clearance through KUKSA, Velocitas and MQTT | Historical record with missing console corroboration. Five passing timings per action. |
| V1 | Two synthetic vehicles on independent edge paths | Targeted fault and clear, peers isolated, individual Ditto twins, fleet Thing, API and browser. Three separate same-device Linux Kanto cycles. | Prepared live services with synthetic inputs. Five inject and five clear trials in the timing campaign. |
| V2 CARLA | Three real CARLA actors with front LiDAR | Live source capture and replay with distinct per-vehicle sessions. In the dropout run, vehicles 001 and 002 each produced 299 observations, while targeted 003 produced 249. | The joined 5 Hz demo adds Fleet and Diagnostics captures and 12 passing trials of 15. Formal 10 Hz acceptance remains open. [CARLA demo](../final-runtime-evidence.md) |
| V2 fallback | Three synthetic sources alongside real services | Six telemetry fields per vehicle, targeted inject and clear, sensor failure, dropout and recovery, peer isolation, sampled MQTT-to-Ditto correlation, native diagnostics and Beam | Bounded prepared-host rehearsal and two wrapper restarts. Managed Kanto restart, live rollover and persistence endurance remain open. |

Sources [MVP](../../evidence/v1/baseline.md) · [V1 trials](../../evidence/v1/verification-20261115T024001Z/README.md) · [V1 Kanto](../../evidence/v1/merged-main-20261115/README.md) · [CARLA sessions](../../evidence/v2/emmanuel/carla-per-vehicle-sessions/README.md) · [V2 fallback](../../evidence/v2/ankit/synthetic-demo/README.md)

**TABLE II. Recorded Docker CPU and used-memory samples.**

| Workload and component | Samples | CPU (%) | Used memory (MiB) | Configured memory limit |
|---|---:|---|---|---:|
| V1 prepared timing campaign, Ditto connectivity | 35 | Median 7.75, observed range 3.62–26.12 | 573.3–594.5 | 768 MiB |
| V2 bounded synthetic rehearsal, Ditto connectivity | 1 | 20.95 | 577.3 | 1 GiB |
| Same V2 snapshot, Ditto gateway | 1 | 18.51 | 512.7 | 1.5 GiB |
| Same V2 snapshot, Ditto Things | 1 | 24.92 | 524.1 | 1.5 GiB |
| Same V2 snapshot, Mosquitto | 1 | 0.05 | 2.129 | 12.66 GiB |

Docker CPU can reach 100% per fully used core. Workloads and limits differ.
One V2 snapshot provides no trend or whole-host utilization. MVP resource
samples are unavailable. Sources [V1 resource summary](../../evidence/v1/verification-20261115T024001Z/resource-summary.json) · [V2 container snapshot](../../evidence/v2/ankit/synthetic-demo/container-resources.txt)

**TABLE III. Ditto readback and persistence measurement limits.**

| Run | Observed measurement | Boundary and unresolved information |
|---|---|---|
| V1 prepared campaign | Command-to-twin readback medians 4.138 s inject and 2.552 s clear, n = 5 per action | Command, scenario and readback polling all contribute. No direct Ditto service latency is derived. |
| V2 prepared synthetic rehearsal | Sampled API results and all three sampled Ditto twin IDs matched recorded MQTT events. Source configured at 4 Hz per vehicle. | Tuned Ditto 3.8.4 with increased memory and Thing size and search disabled. The capture has no receipt latency distribution or confirmed write-throughput estimate. |
| V2 CARLA demo | Per-vehicle median GET latency was 65, 58 and 47 ms. Median persisted source ages were 34.7, 33.5 and 32.6 s. | GET latency measures the read. Source age measures freshness at readback. The run captured no write receipts. Sustained 10 Hz readiness, live cutover and 30-minute endurance remain open. [5 Hz demo metrics](../../evidence/v2/emmanuel/final-runtime-acceptance/run1-scenarios/metrics.json) |

Sources [V1 statistics](../../evidence/v1/verification-20261115T024001Z/statistics.json) · [V2 rehearsal](../../evidence/v2/ankit/synthetic-demo/README.md) · [C5 probes and limitations](../../evidence/v2/ankit/integration-environment/README.md)

**TABLE IV. Matched-task original and customized skill evaluations.**

| Study | Original | Customized | Conditions and limitations |
|---|---|---|---|
| Systematic debugging | 9/10, 2 private checks passed, 118.77 s agent elapsed | 9/10, 2 private checks passed, 296.22 s agent elapsed | One run per skill. Both passed 85 tests and 119 subtests, with the same reproducibility score. |
| Frontend design | 12/12 unit tests. Initial matched browser run failed the current-row assertion. Corrected browser run passed and was selected for adoption. | 12/12 unit tests. Initial matched browser run passed V2 assertions and failed V1 stale-distance labelling. Corrected run passed. | One sequential implementation per skill, with prior findings informing the derivative. Qualitative design judgment and commit-clock intervals only. |
| Test-driven development | 1/3 hidden checks, 6/10 blind rubric, 215 suite passes, 84.8 s | 2/3 hidden checks, 8.5/10 blind rubric, 217 suite passes, 140.8 s | One run each from `421606c`. Both missed repeated CLEAR and unconfirmed actuation behavior. |

Sources [Debugging primary evidence](../../evidence/v2/task-1/skill-evaluation.md) · [Frontend findings](../../docs/findings/v2-frontend-skill-comparison.md) · [TDD run evidence](../../evidence/v2/emmanuel/skill-evaluation/README.md)

**TABLE V. Beam observations and fault episodes in the recorded V2 synthetic-source capture.**

| Measure | Result | Boundary |
|---|---|---|
| Vehicle coverage and volume | 3/3 vehicles, 174 unique health events and one status revision in 16.366 s | 65, 44 and 65 health events in vehicle order. |
| Observed health-event rate | 10.632 events/s | Observed MQTT input across the three vehicles. Confirmed persistence throughput unavailable. |
| Recovery episodes | Obstruction 4.75 s, sensor failure 2.50 s, both vehicle-002 | Two completed intervals on the source clock. Mean 3.625 s. Clear-to-recovery and receipt-confirmed durations unavailable. |
| Capture quality | 0 parser rejects, 0 semantic rejects, 0 duplicates and 0 conflicts | Ingress dispositions and status readback were absent. |

Sources [Beam summary](../../evidence/v2/ankit/synthetic-demo/summary.json) · [Recovery accounting](../../evidence/v2/ankit/synthetic-demo/analytics-details.json) · [Capture manifest](../../evidence/v2/ankit/synthetic-demo/manifest.json)
