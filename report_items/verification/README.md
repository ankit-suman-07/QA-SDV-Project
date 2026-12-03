# Testing and CI evidence

| Evidence | Tested revision or source | Recorded result and boundary |
|---|---|---|
| Current main | [`f52271e`](https://github.com/ankit-suman-07/QA-SDV-Project/commit/f52271e72a21b844b333adae697af0ea92bb228d) · [Core CI](https://github.com/ankit-suman-07/QA-SDV-Project/actions/runs/46967447291) · [V1 real core](https://github.com/ankit-suman-07/QA-SDV-Project/actions/runs/46967447177) · [Synthetic pipeline](https://github.com/ankit-suman-07/QA-SDV-Project/actions/runs/46967447321) · [Image publication](https://github.com/ankit-suman-07/QA-SDV-Project/actions/runs/46967760067) | Nine checks passed, including the real V1 core and synthetic pipeline. Provider and health-app images published. |
| V1 merged-main regression | [4afbbd8c11425a9e0e1701fea66b7ed13731abfe](../../evidence/v1/merged-main-20261115/README.md) | 541 Python tests and 386 subtests, 209 Java tests and 7 frontend tests passed. Two Python skips and nine integration deselections are recorded separately. |
| V1 live smoke and Kanto | [Merged-main evidence](../../evidence/v1/merged-main-20261115/README.md) | Four selected real-service gates passed, including clean initialization and a targeted fault/clear. Three actual Linux Kanto managed cycles passed with the V1 source. The evidence retains the wrapper exit and independent selected-gate review. |
| Session compatibility PR #77 | Head `34514625d7088698567e0596fd054ce46e95833d` · [Core CI](https://github.com/ankit-suman-07/QA-SDV-Project/actions/runs/46350321702) · [V1 real core](https://github.com/ankit-suman-07/QA-SDV-Project/actions/runs/46350321492) · [Synthetic pipeline](https://github.com/ankit-suman-07/QA-SDV-Project/actions/runs/46350321501) | Nine GitHub checks passed. The live CI job covered the V1 two-vehicle core. Separate checks covered offline assertions, synthetic integration, language tests, configuration, and image builds. |
| V2 infrastructure | [#73 runtime evidence](../../evidence/v2/ankit/integration-environment/README.md) | Real TLS MQTT grants, cross-vehicle denial and filtering, and real Ditto provisioning, scoped access, ETags and readback. |
| V2 native reads | [uProtocol](../../evidence/v2/ankit/uprotocol-integration/README.md) · [OpenSOVD](../../evidence/v2/ankit/opensovd-integration/README.md) | Real MQTT 5/TLS RPC and CDA/DoIP/UDS component runs used controlled upstream inputs. |
| Beam and dashboard | [Generated exports and browser evidence](../../evidence/v2/ankit/beam-dashboard-integration/README.md) | DirectRunner ran against synthetic captures. Chrome verified the observed and confirmed displays, unavailable values and existing views. |
| V2 rollover | [Rollover review follow-up](../../evidence/v2/ankit/durable-session-rollover-review/README.md) | 111 focused tests using a Ditto HTTP substitute. Live cutover and endurance remain pending. |
| Joined V2 | [C5 acceptance procedure](../../docs/v2-c5-acceptance.md) | Pending live verification for the joined three-vehicle run. |

The [CI slide](testing-and-ci.png) records the earlier V1 and #77 checkpoints.
Use the exact-main row above for current CI claims.
