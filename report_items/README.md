# Final report and presentation assets

Use the PNGs in slides and the SVGs to edit diagrams. The index records the
evidence boundary for each asset. Implementation snapshot
[`f52271e`](https://github.com/ankit-suman-07/QA-SDV-Project/commit/f52271e72a21b844b333adae697af0ea92bb228d).
Historical captures retain their own tested revisions.

| File | Purpose | Source | Phase | Status |
|---|---|---|---|---|
| [previous-proposal.png](architecture/previous-proposal.png) · [SVG](architecture/previous-proposal.svg) | Earlier multi-vehicle architecture proposal | [Historical architecture](../docs/04-proposed-architecture.md) | Pre-V2 proposal | Illustrative |
| [mvp.png](architecture/mvp.png) · [SVG](architecture/mvp.svg) | Recorded single-vehicle demo path to MQTT | [MVP baseline and provenance limits](../evidence/v1/baseline.md) | MVP | Historical rerun record |
| [v1.png](architecture/v1.png) · [SVG](architecture/v1.svg) | Two-vehicle fleet and separate Kanto pilot | [Architecture](../docs/09-architecture-diagrams.md) · [Merged-main evidence](../evidence/v1/merged-main-20261115/README.md) | V1 | Verified |
| [v2.png](architecture/v2.png) · [SVG](architecture/v2.svg) | Three-vehicle telemetry, all seven Eclipse components, diagnostic and lifecycle paths, rollover, dashboard and Beam | [Technical decisions](../docs/12-FINAL-phase-v2-technical-decisions.md) · [Runtime guide](../integration/v2/README.md) | V2 | Merged design, joined acceptance pending |
| [observation-data-flow.png](diagrams/observation-data-flow.png) · [SVG](diagrams/observation-data-flow.svg) | Observation, persistence and receipt boundaries | [C2–C5 contract](../docs/v2-interface-contracts.md) · [C5 launcher](../docs/v2-c5-acceptance.md) | V2 | Illustrative |
| [diagnostic-bindings.png](diagrams/diagnostic-bindings.png) · [SVG](diagrams/diagnostic-bindings.svg) | Read-only native bindings and durable rollover | [uProtocol](../docs/v2-uprotocol-health-rpc.md) · [OpenSOVD](../docs/v2-opensovd-faults.md) · [Rollover](../docs/v2-rollover-authorization.md) | V2 | Native component checks and offline rollover checks |
| [fleet-read-classes.png](diagrams/fleet-read-classes.png) · [SVG](diagrams/fleet-read-classes.svg) | Fleet read and materializer class collaboration | [Implemented read path at f33e7cb](../docs/09-architecture-diagrams.md#implemented-phase-v1-read-path) | V1 | Illustrative |
| [diagnostic-sequence.png](diagrams/diagnostic-sequence.png) · [SVG](diagrams/diagnostic-sequence.svg) | Targeted action acceptance and execution sequence | [Action tracking evidence](../evidence/v2/ankit/diagnostic-action-tracking/README.md) · [CARLA scenario execution](../evidence/v2/emmanuel/carla-scenarios/README.md) | V2 | Illustrative |
| [recovery-activity.png](diagrams/recovery-activity.png) · [SVG](diagrams/recovery-activity.svg) | Retained fault and continuous-valid recovery decision | [C4 health and recovery](../docs/v2-interface-contracts.md#v2-c4-signals-health-and-recovery) | V2 | Illustrative |
| [v1-live-healthy.png](dashboard/v1-live-healthy.png) | Two-vehicle healthy view on merged main | [Original capture](../evidence/v1/merged-main-live-20261115T191503Z/healthy.png) · [4afbbd8](../evidence/v1/merged-main-20261115/README.md) | V1 | Verified |
| [v2-synthetic-recovering.png](dashboard/v2-synthetic-recovering.png) | Fleet recovery state with synthetic inputs | [Run A](../evidence/v2/skill-evaluation/frontend-design/run-a-original/verification.md), corrected implementation `ca1cdb4` | V2 | Verified |
| [v2-synthetic-unavailable.png](dashboard/v2-synthetic-unavailable.png) | Fleet unavailable state with synthetic inputs | [Run A](../evidence/v2/skill-evaluation/frontend-design/run-a-original/verification.md), corrected implementation `ca1cdb4` | V2 | Verified |
| [Vehicles](../evidence/v2/ankit/vehicles-dashboard/desktop-recovering.png) · [Diagnostics](../evidence/v2/ankit/diagnostics-dashboard/desktop-recovering.png) | Per-vehicle telemetry, recovery and correlated actions | [#84](../evidence/v2/ankit/vehicles-dashboard/README.md) · [#85](../evidence/v2/ankit/diagnostics-dashboard/README.md) | V2 | Browser fixtures |
| [Performance & Testing](../evidence/v2/ankit/performance-dashboard/desktop-synthetic.png) · [Beam recovery](../evidence/v2/ankit/beam-dashboard-integration/desktop-synthetic-recovery.png) | Collector trials and Beam observed versus confirmed evidence | [#86](../evidence/v2/ankit/performance-dashboard/README.md) · [#89](../evidence/v2/ankit/beam-dashboard-integration/README.md) | V2 | Synthetic inputs |
| [v1-live-targeted-fault.png](demonstration/v1-live-targeted-fault.png) | Targeted vehicle-002 fault on merged main | [Original capture](../evidence/v1/merged-main-live-20261115T191503Z/trial-1-inject_scenario.png) | V1 | Verified |
| [v1-live-targeted-clear.png](demonstration/v1-live-targeted-clear.png) | Recovery after clear on merged main | [Original capture](../evidence/v1/merged-main-live-20261115T191503Z/trial-1-clear_scenario.png) | V1 | Verified |
| [mvp-observed-completion.png](performance/mvp-observed-completion.png) | Median and range of five fault and five clear timings to MQTT | [Raw timing CSV](../evidence/v1/mvp-timings-20261108T010116457743Z.csv) · [Boundary and revision limits](../evidence/v1/baseline.md#mvp-timing-results) | MVP | Verified |
| [v1-observed-completion.png](performance/v1-observed-completion.png) | Median and range for live command completion by observation boundary | [Raw trial JSON](../evidence/v1/verification-20261115T024001Z/measurements.json) · [Prepared deployment at 2118300](../evidence/v1/verification-20261115T024001Z/README.md) | V1 | Verified |
| [stage-evidence-comparison.png](performance/stage-evidence-comparison.png) · [SVG](performance/stage-evidence-comparison.svg) | Compare fleet sizes, timing boundaries, and evidence gaps | [MVP baseline](../evidence/v1/baseline.md) · [V1 live trials](../evidence/v1/verification-20261115T024001Z/README.md) · [V2 measurement plan](../evidence/v2/ankit/measurements-comparison/README.md) | MVP–V2 | Illustrative |
| [fleet-frontend-side-by-side.png](skills/fleet-frontend-side-by-side.png) | Original and customized Fleet designs with matched synthetic stale-state data | [Comparison and capture revisions](../docs/findings/v2-frontend-skill-comparison.md), Run A `ca1cdb4` and Run B `126999e` | V2 | Verified |
| [workflow-evaluation.png](skills/workflow-evaluation.png) | Scores, checks and limits of the three paired skill studies | [Debugging study](../evidence/v2/task-1/skill-evaluation.md) · [Verification study](../evidence/v2/ankit/measurements-comparison/README.md#dated-verification-skill-comparison) · [Frontend study](../docs/findings/v2-frontend-skill-comparison.md) | V2 | Verified |
| [tdd-skill-evaluation.png](skills/tdd-skill-evaluation.png) · [SVG](skills/tdd-skill-evaluation.svg) | Hidden checks, blind score, time and limits of the paired TDD skill run | [TDD comparison](../docs/findings/v2-tdd-skill-comparison.md) · [Evaluation and patches](../evidence/v2/emmanuel/skill-evaluation/README.md), start `421606c` | V2 | Verified |
| [testing-and-ci.png](verification/testing-and-ci.png) | Historical V1 and #77 verification snapshot | [Evidence summary](verification/README.md) | V1–V2 | Verified |
| [verification/README.md](verification/README.md) | Current and historical verification boundaries | [V1 merged-main evidence](../evidence/v1/merged-main-20261115/README.md) · [PR #77](https://github.com/ankit-suman-07/QA-SDV-Project/pull/77) · [V2 isolated runtime evidence](../evidence/v2/ankit/integration-environment/README.md) | V1–V2 | Verified |

Verified applies to the cited observation boundary, including synthetic component
checks where labeled. Timing charts use recorded samples and display seconds
rounded to two decimals. The stages use different workloads and measurement
boundaries. Keep the charts separate when interpreting latency.

## Historical architecture checks

The earlier architecture slide represents the [multi-vehicle proposal](../docs/04-proposed-architecture.md).
The [original single-vehicle proposal](../docs/Version_1/01-project-proposal.md)
is an additional historical source. The MVP slide covers the recorded
simulator-to-MQTT path and its published provenance limits. The V1 slide
covers the real two-vehicle twin and fleet flow and the separately verified
Linux Kanto pilot. Their original diagrams and timing charts are retained.

## Assets pending live verification

- Joined V2 dashboard and demo captures with matched CARLA ground truth,
  individual twins, fleet state, and correlated action outcomes.
- V2 detection, propagation, and recovery charts with repeated trials,
  observed update coverage, resource samples, and endurance results.
- CARLA-backed Kanto restart, joined native reads, and live rollover,
  including producer cutover and endurance evidence.
- Final release reference and any remaining owner skill evaluation assets.
  Main CI, native component checks and synthetic Beam results are already
  indexed in the [verification summary](verification/README.md).

## Final live CARLA runtime evidence

Live three-vehicle CARLA screenshots, repeated fault/recovery timing, source-to-MQTT
latency, Ditto readback, container resources, the Beam attempt on a CARLA capture and the
rubric coverage are indexed in [final-runtime-evidence.md](final-runtime-evidence.md)
(2026-12-05, demo stack, with failed trials and gaps).
