# Final report and presentation assets

Use the PNGs in slides and the SVGs to edit diagrams. The index records the
evidence boundary for each asset.

| File | Purpose | Source | Phase | Status |
|---|---|---|---|---|
| [previous-proposal.png](architecture/previous-proposal.png) · [SVG](architecture/previous-proposal.svg) | Earlier multi-vehicle architecture proposal | [Historical architecture](../docs/04-proposed-architecture.md) | Pre-V2 proposal | Illustrative |
| [mvp.png](architecture/mvp.png) · [SVG](architecture/mvp.svg) | Recorded single-vehicle demo path to MQTT | [MVP baseline](../evidence/v1/baseline.md) | MVP | Verified |
| [v1.png](architecture/v1.png) · [SVG](architecture/v1.svg) | Two-vehicle fleet and separate Kanto pilot | [Architecture](../docs/09-architecture-diagrams.md) · [Merged-main evidence](../evidence/v1/merged-main-20261115/README.md) | V1 | Verified |
| [v2.png](architecture/v2.png) · [SVG](architecture/v2.svg) | Three-vehicle telemetry and fleet architecture | [Technical decisions](../docs/12-FINAL-phase-v2-technical-decisions.md) · [Runtime guide](../integration/v2/README.md) | V2 | Pending live verification |
| [observation-data-flow.png](diagrams/observation-data-flow.png) · [SVG](diagrams/observation-data-flow.svg) | Observation, persistence and receipt boundaries | [C2–C5 contract](../docs/v2-interface-contracts.md) · [C5 launcher](../docs/v2-c5-acceptance.md) | V2 | Illustrative |
| [fleet-read-classes.png](diagrams/fleet-read-classes.png) · [SVG](diagrams/fleet-read-classes.svg) | Fleet read and materializer class collaboration | [Implemented read path at f33e7cb](../docs/09-architecture-diagrams.md#implemented-phase-v1-read-path) | V1 | Illustrative |
| [diagnostic-sequence.png](diagrams/diagnostic-sequence.png) · [SVG](diagrams/diagnostic-sequence.svg) | Targeted action acceptance and execution sequence | [Action tracking evidence](../evidence/v2/ankit/diagnostic-action-tracking/README.md) · [CARLA scenario execution](../evidence/v2/emmanuel/carla-scenarios/README.md) | V2 | Illustrative |
| [recovery-activity.png](diagrams/recovery-activity.png) · [SVG](diagrams/recovery-activity.svg) | Retained fault and continuous-valid recovery decision | [C4 health and recovery](../docs/v2-interface-contracts.md#v2-c4-signals-health-and-recovery) | V2 | Illustrative |
| [v1-live-healthy.png](dashboard/v1-live-healthy.png) | Two-vehicle healthy view on merged main | [Original capture](../evidence/v1/merged-main-live-20261115T191503Z/healthy.png) · [4afbbd8](../evidence/v1/merged-main-20261115/README.md) | V1 | Verified |
| [v2-synthetic-recovering.png](dashboard/v2-synthetic-recovering.png) | Fleet recovery state with synthetic inputs | [Run A](../evidence/v2/skill-evaluation/frontend-design/run-a-original/verification.md), corrected implementation `ca1cdb4` | V2 | Verified |
| [v2-synthetic-unavailable.png](dashboard/v2-synthetic-unavailable.png) | Fleet unavailable state with synthetic inputs | [Run A](../evidence/v2/skill-evaluation/frontend-design/run-a-original/verification.md), corrected implementation `ca1cdb4` | V2 | Verified |
| [v1-live-targeted-fault.png](demonstration/v1-live-targeted-fault.png) | Targeted vehicle-002 fault on merged main | [Original capture](../evidence/v1/merged-main-live-20261115T191503Z/trial-1-inject_scenario.png) | V1 | Verified |
| [v1-live-targeted-clear.png](demonstration/v1-live-targeted-clear.png) | Recovery after clear on merged main | [Original capture](../evidence/v1/merged-main-live-20261115T191503Z/trial-1-clear_scenario.png) | V1 | Verified |
