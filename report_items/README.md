# V2 final report figures and evidence

Use SVG for scalable figures and PNG for slides. The
[evidence index](evidence_index.md) maps the rubric to artifacts, PRs and open
gates. The [baseline audit](baseline-audit.md) pins the implementation revision.
Original evidence remains at its recorded revision. Replace `X` in the
suggested IEEE-style captions with the figure sequence number.

## Architecture figures

| Figure | Suggested caption | Source |
|---|---|---|
| [Original project](architecture/original-project.svg) · [PNG](architecture/original-project.png) | Fig. X. Original single-vehicle proposal with backend health rules, twin persistence and diagnostic interfaces. | [Project proposal](../docs/Version_1/01-project-proposal.md) |
| [MVP](architecture/mvp.svg) · [PNG](architecture/mvp.png) | Fig. X. Recorded single-vehicle obstruction and clearance path from simulator to MQTT observation. | [MVP baseline and provenance](../evidence/v1/baseline.md) |
| [Phase V1](architecture/v1.svg) · [PNG](architecture/v1.png) | Fig. X. Two independent synthetic vehicle paths into individual twins and a fleet dashboard, with a separate Linux lifecycle pilot. | [V1 architecture](../docs/09-architecture-diagrams.md) · [V1 merged-main evidence](../evidence/v1/merged-main-20261115/README.md) |
| [Phase V2](architecture/v2.svg) · [PNG](architecture/v2.png) | Fig. X. Three-vehicle design with CARLA and synthetic source options, native diagnostic reads, managed lifecycle and offline analytics. The live CARLA demo omitted the native and Kanto services. The seven Eclipse projects are KUKSA, Velocitas, Mosquitto, Ditto, uProtocol, OpenSOVD and Kanto. | [V2 contracts](../docs/v2-interface-contracts.md) · [C5 runtime](../integration/v2/README.md) · [Synthetic fallback](../evidence/v2/ankit/synthetic-demo/README.md) |
| [Fleet enhancement proposal](architecture/previous-proposal.svg) · [PNG](architecture/previous-proposal.png) | Fig. X. Historical multi-vehicle enhancement proposal with optional CANought translation. | [Earlier proposal](../docs/04-proposed-architecture.md) |

### Detailed diagrams

| Figure | Suggested caption | Source |
|---|---|---|
| [Observation flow](diagrams/observation-data-flow.svg) · [PNG](diagrams/observation-data-flow.png) | Fig. X. Source observations, MQTT delivery, conditional twin writes and persistence receipts. | [C2–C5 contracts](../docs/v2-interface-contracts.md) |
| [Diagnostic bindings](diagrams/diagnostic-bindings.svg) · [PNG](diagrams/diagnostic-bindings.png) | Fig. X. Native read bindings and session rollover boundaries. Rollover verification used offline controls. | [uProtocol](../docs/v2-uprotocol-health-rpc.md) · [OpenSOVD](../docs/v2-opensovd-faults.md) · [Rollover](../docs/v2-rollover-authorization.md) |
| [Fleet read classes](diagrams/fleet-read-classes.svg) · [PNG](diagrams/fleet-read-classes.png) | Fig. X. Historical V1 fleet read and materializer class collaboration. | [V1 read path](../docs/09-architecture-diagrams.md#implemented-phase-v1-read-path) |
| [Diagnostic sequence](diagrams/diagnostic-sequence.svg) · [PNG](diagrams/diagnostic-sequence.png) | Fig. X. Targeted scenario dispatch, execution evidence and tracked outcomes. | [Action tracking](../evidence/v2/ankit/diagnostic-action-tracking/README.md) |
| [Recovery activity](diagrams/recovery-activity.svg) · [PNG](diagrams/recovery-activity.png) | Fig. X. Retained fault and recovery after continuous valid healthy input. | [C4 health and recovery](../docs/v2-interface-contracts.md#v2-c4-signals-health-and-recovery) |

## Measurement figures

| Figure | Suggested caption | Source |
|---|---|---|
| [Command to MQTT](performance/command-to-mqtt.svg) · [PNG](performance/command-to-mqtt.png) | Fig. X. Command-to-observed-MQTT median and observed range in historical MVP and V1 campaigns, in seconds. Each point summarizes five trials. The campaigns used different workloads. | [MVP CSV](../evidence/v1/mvp-timings-20261108T010116457743Z.csv) · [V1 statistics](../evidence/v1/verification-20261115T024001Z/statistics.json) |
| [V1 twin readback](performance/v1-twin-readback.svg) · [PNG](performance/v1-twin-readback.png) | Fig. X. V1 command completion, in seconds, at MQTT receipt and observed Ditto twin readback. Five trials per action and endpoint include scenario and polling delays. | [V1 measurements](../evidence/v1/verification-20261115T024001Z/measurements.json) · [Campaign statistics](../evidence/v1/verification-20261115T024001Z/statistics.json) |
| [V2 source to MQTT](performance/v2-mqtt-latency.svg) · [PNG](performance/v2-mqtt-latency.png) | Fig. X. Same-host source-to-MQTT observer latency in milliseconds during the 4 Hz per vehicle synthetic rehearsal. The 65, 44 and 65 events had medians of 78, 82 and 79 ms and maxima of 131, 136 and 138 ms. | [Rehearsal evidence](../evidence/v2/ankit/synthetic-demo/README.md) · [API and capture results](../evidence/v2/ankit/synthetic-demo/results.json) |
| [Ditto CPU](performance/ditto-cpu.svg) · [PNG](performance/ditto-cpu.png) | Fig. X. Docker CPU utilization in the V1 prepared campaign and a bounded V2 synthetic rehearsal. The V1 connectivity point and range represent 35 samples. Each V2 bar represents one snapshot. | [V1 resource summary](../evidence/v1/verification-20261115T024001Z/resource-summary.json) · [V2 resource snapshot](../evidence/v2/ankit/synthetic-demo/container-resources.txt) |
| [V2 Ditto memory](performance/v2-ditto-memory.svg) · [PNG](performance/v2-ditto-memory.png) | Fig. X. Used memory in MiB for selected Ditto containers from one Docker snapshot during the synthetic rehearsal. Configured limits are given in Table II. | [Docker statistics](../evidence/v2/ankit/synthetic-demo/container-resources.txt) · [Resource table](tables/README.md) |
| [Beam MQTT coverage](performance/v2-mqtt-coverage.svg) · [PNG](performance/v2-mqtt-coverage.png) | Fig. X. Unique MQTT health records observed by Beam in one 16.366 s synthetic-source run. All three vehicles were observed. The 174 health records exclude the one captured status revision. | [Beam summary](../evidence/v2/ankit/synthetic-demo/summary.json) |
| [Historical MVP timing](performance/mvp-observed-completion.png) | Fig. X. Single-vehicle command-to-MQTT completion median and range for five inject and five clear trials. | [MVP provenance](../evidence/v1/baseline.md) |
| [Historical V1 timing](performance/v1-observed-completion.png) | Fig. X. V1 command completion median and range across observed endpoints for five inject and five clear trials. | [V1 trials](../evidence/v1/verification-20261115T024001Z/README.md) |
| [Earlier stage comparison](performance/stage-evidence-comparison.svg) · [PNG](performance/stage-evidence-comparison.png) | Fig. X. Historical stage comparison from the pre-fallback report checkpoint. | [Updated comparison](../docs/findings/mvp-v1-v2-comparison.md) · [Current functionality table](tables/README.md) |

## Skill figures

| Figure | Suggested caption | Source |
|---|---|---|
| [Paired scores](skills/paired-rubric-scores.svg) · [PNG](skills/paired-rubric-scores.png) | Fig. X. Original and customized performance on the separate debugging and TDD rubrics, out of ten points. One run per condition. | [Debugging evidence](../evidence/v2/task-1/skill-evaluation.md) · [TDD evidence](../evidence/v2/emmanuel/skill-evaluation/README.md) |
| [Fleet side-by-side](skills/fleet-frontend-side-by-side.png) | Fig. X. Matched stale-state screenshots from the original and customized frontend-design skill runs. | [Selection and qualitative comparison](../docs/findings/v2-frontend-skill-comparison.md) |
| [TDD evaluation](skills/tdd-skill-evaluation.svg) · [PNG](skills/tdd-skill-evaluation.png) | Fig. X. Hidden-check coverage, blind rubric scores and agent elapsed time for the TDD skill pair. | [TDD finding and limitations](../docs/findings/v2-tdd-skill-comparison.md) |
| [Earlier workflow evaluation](skills/workflow-evaluation.png) | Fig. X. Historical overview of paired debugging, verification and frontend-design studies. | [Debugging](../evidence/v2/task-1/skill-evaluation.md) · [Verification](../evidence/v2/ankit/measurements-comparison/README.md#dated-verification-skill-comparison) · [Frontend](../docs/findings/v2-frontend-skill-comparison.md) |

## Live CARLA demo evidence

The [CARLA figure and caption index](final-runtime-evidence.md) covers the live
Fleet, Vehicles, Diagnostics and Performance captures, the CARLA chase view,
and four measurement figures. The 5 Hz demo ran from a separate runtime branch.
It recorded 12 of 15 passing scenario trials, sampled Ditto readback and a Beam
run that rejected all CARLA rows. The [rubric index](evidence_index.md) tracks
the remaining formal acceptance gaps.

[Dashboard and demo screenshots](screenshots/README.md) ·
[Comparative tables](tables/README.md) ·
[Pinned CI and verification](verification/README.md)
