# MVP, V1 and V2 stage comparison

Updated against main
`015fe6a6501af02796a14e5ed97db3126f4887ce`. Earlier comparisons used
`99187494258993ff093921e4c3720e54605576c1` (December 4),
`f52271e72a21b844b333adae697af0ea92bb228d` (December 2) and
`c5b358f824ce6230342c12a99a35cbf3b84eb3e5` (November 21). Historical
measurements retain their original revisions and observation boundaries.

| Stage | Features and architecture | Verification and measurements |
|---|---|---|
| MVP | One synthetic vehicle. Simulator → KUKSA → Velocitas → MQTT status, direct obstruction inject and clear. | Historical single-vehicle functional record with missing console corroboration. Separate CSV has five passing command-to-observed-MQTT trials for vehicle-001, median **12.075 s** inject (8.035–42.427 s), **10.063 s** clear (10.043–16.097 s). Timing SHA, full run configuration and resource samples were not recorded. [Baseline](../../evidence/v1/baseline.md) · [Raw timings](../../evidence/v1/mvp-timings-20261108T010116457743Z.csv) · [Qualifications](mvp-to-v1-comparison.md#mvp-baseline-and-revision-discrepancy) |
| V1 | Two synthetic vehicles, independent brokers/edge instances, MQTT ingress into individual Ditto Things, Spring state/fleet and dashboard. Same-device Kanto managed restart evidenced separately. | Exact-main engineering evidence exists at `4afbbd8c11425a9e0e1701fea66b7ed13731abfe`. An earlier prepared-stack campaign recorded five inject and five clear trials, zero failed, with command-to-observed-MQTT medians **3.688 s** inject, **2.409 s** clear, and separate twin/API/fleet/browser completion samples. Docker stats are workload observations. The campaign includes scenario and polling delays and has no measured UTC error budget. [Verified main](../../evidence/v1/merged-main-20261115/README.md) · [Campaign statistics](../../evidence/v1/verification-20261115T024001Z/statistics.json) · [Raw measurements](../../evidence/v1/verification-20261115T024001Z/measurements.json) · [Limits](../../evidence/v1/verification-20261115T024001Z/measurement-limitations.json) |
| V2 | Three CARLA front-LiDAR sources with per-vehicle KUKSA, Velocitas and C5 ingress. Spring owns fleet materialization and targeted action tracking. Fleet, Vehicles, Diagnostics and Performance & Testing are on main. Native diagnostics, Beam and rollover are summarized below. | Real CARLA source runs and component checks. The joined synthetic fallback captured per-vehicle timing, observed MQTT coverage, sampled Ditto event identity, native reads and a Docker snapshot. The [5 Hz joined CARLA demo](../../report_items/final-runtime-evidence.md) adds repeated timings, Ditto GET samples and container resource observations. Formal acceptance remains open. [Runtime procedure](../../integration/v2/README.md) · [Measurement procedure](../../evidence/v2/ankit/measurements-comparison/README.md) |

The historical MQTT runs use different workloads, progression, endpoints and
trial environments. Their medians describe each recorded campaign. There is
no matched performance delta or percentile estimate. V2 reports source
detection, each observed propagation boundary and the separate recovery
window. Its resource series has a specific workload and scope. Preserve
older stage evidence as recorded when comparing features or coverage.


## V2 implementation and evidence boundaries

| Merged work | Recorded verification | Remaining joined proof |
|---|---|---|
| CARLA extraction and distinct generation-1 sessions [#76](https://github.com/ankit-suman-07/QA-SDV-Project/pull/76), publisher compatibility [#77](https://github.com/ankit-suman-07/QA-SDV-Project/pull/77), C5 ingress [#68](https://github.com/ankit-suman-07/QA-SDV-Project/pull/68) | [Real actor/source runs](../../evidence/v2/emmanuel/carla-per-vehicle-sessions/README.md), replay and [real TLS/ACL and Ditto probes](../../evidence/v2/ankit/integration-environment/README.md) | The live demo shows all three vehicles in Fleet and sampled twin readback. Formal 10 Hz trace correlation through receipts, twins, fleet API and browser remains open. |
| uProtocol [#79](https://github.com/ankit-suman-07/QA-SDV-Project/pull/79) and OpenSOVD [#83](https://github.com/ankit-suman-07/QA-SDV-Project/pull/83) | [Native MQTT 5/TLS health RPC](../../evidence/v2/ankit/uprotocol-integration/README.md) and [CDA/DoIP/UDS fault read](../../evidence/v2/ankit/opensovd-integration/README.md) with controlled inputs | Correlate each native response with the selected live Spring snapshot and source observation. |
| Apache Beam [#87](https://github.com/ankit-suman-07/QA-SDV-Project/pull/87) and dashboard integration [#89](https://github.com/ankit-suman-07/QA-SDV-Project/pull/89) | [Generated synthetic summaries and browser captures](../../evidence/v2/ankit/beam-dashboard-integration/README.md) show observed and receipt-confirmed metrics separately | The fallback adds recorded MQTT input from synthetic sources. The [CARLA demo attempt](../../evidence/v2/emmanuel/final-runtime-acceptance/README.md#apache-beam) rejected all 5,032 rows. CARLA analytics and receipt-confirmed coverage remain open. |
| Durable session rollover [#74](https://github.com/ankit-suman-07/QA-SDV-Project/pull/74), [#88](https://github.com/ankit-suman-07/QA-SDV-Project/pull/88) | [Offline authorization, capacity and fence reconciliation checks](../../evidence/v2/ankit/durable-session-rollover-review/README.md) | Actual authorization/control wiring, producer cutover and multi-rollover endurance. The current C5 acceptance launcher supports generation 1. |
| Supporting telemetry [#95](https://github.com/ankit-suman-07/QA-SDV-Project/pull/95) | [Enriched CARLA replay and contract checks](../../evidence/v2/ankit/supporting-telemetry/README.md) preserve source identity and timing. [Joined synthetic rehearsal](../../evidence/v2/ankit/synthetic-demo/README.md) checks all six fields and provenance on real services. | Live Vehicles capture shows CARLA speed and LiDAR with synthetic supporting fields. Full identity correlation remains part of formal acceptance. |
| CARLA-free demo [#96](https://github.com/ankit-suman-07/QA-SDV-Project/pull/96) | [Prepared-host restart evidence](../../evidence/v2/ankit/synthetic-demo/README.md#pr-96-root-launcher-review) records two fresh sessions per vehicle across two launches, both native interfaces and Beam captures of 177 and 184 unique health events. The earlier 174-event campaign remains the source of the published timing figure. | Live CARLA acceptance, Kanto, rollover and long-duration persistence remain open. |
| Dashboard actions and Kanto [#92](https://github.com/ankit-suman-07/QA-SDV-Project/pull/92) | [Action tracking](../../evidence/v2/ankit/diagnostic-action-tracking/README.md) verified with HTTP substitutes. V2 has an offline pilot preflight. The V1 Linux Kanto run remains separate. | The live CARLA dashboard shows correlated obstruction inject and clear outcomes. A CARLA-backed managed restart with a fresh accepted observation remains open. |

The [earlier readiness checkpoint](../../evidence/v2/ankit/three-vehicle-integration/README.md)
records the dependencies missing at its tested revision. Later merges close
several implementation prerequisites. Joined live CARLA acceptance, final release
and submission evidence remain open. The open CARLA consolidation [#91](https://github.com/ankit-suman-07/QA-SDV-Project/pull/91)
and macOS launcher [#82](https://github.com/ankit-suman-07/QA-SDV-Project/pull/82)
are separate from this main snapshot.

For the report, use the completed MVP and V1 timing series as historical
measurements. V2's source-frame captures and native request timings describe
individual components. Beam's event rates and recovery intervals describe the
supplied capture, while the collector measures separate source, persistence,
API and browser boundaries. Report the chosen boundary, workload, sample count
and clock assumptions with each number. The merged [#94 TDD study](https://github.com/ankit-suman-07/QA-SDV-Project/pull/94) adds a separate paired evaluation. The report index records each skill study and its conditions.

[Report evidence index](../../report_items/evidence_index.md) ·
[Stage figures](../../report_items/README.md) ·
[Frontend skill comparison](v2-frontend-skill-comparison.md) ·
[Debugging skill evaluation](../../evidence/v2/task-1/skill-evaluation.md) ·
[TDD skill comparison](v2-tdd-skill-comparison.md) ·
[Verification and CI](../../report_items/verification/README.md)
