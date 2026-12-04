# Screenshot and visual evidence

The links point to the original evidence or the existing report copy. Use the
linked capture at its original resolution.

| Asset | Suggested IEEE-style caption | Source and boundary |
|---|---|---|
| [Fleet](../../evidence/v2/ankit/synthetic-demo/fleet.png) | Fig. X. Three independently monitored vehicles in the CARLA-free V2 Fleet view. | Real application services with synthetic observations. [Browser record](../../evidence/v2/ankit/synthetic-demo/browser-check.txt) |
| [Vehicles](../../evidence/v2/ankit/synthetic-demo/vehicles.png) | Fig. X. Selected-vehicle telemetry with synthetic provenance in the V2 Vehicles view. | Six fields checked for every vehicle after bootstrap. [Browser and API evidence](../../evidence/v2/ankit/synthetic-demo/README.md#restart-and-browser) |
| [Diagnostics](../../evidence/v2/ankit/synthetic-demo/diagnostics.png) | Fig. X. Selected-vehicle Diagnostics view from the joined synthetic rehearsal with native reads and correlated action history. | Native uProtocol and OpenSOVD responses are also recorded in the [API evidence](../../evidence/v2/ankit/synthetic-demo/results.json). |
| [Performance](../../evidence/v2/ankit/synthetic-demo/performance.png) | Fig. X. Beam summary for recorded MQTT traffic generated from synthetic vehicle observations. | Persistence receipt and status-readback sidecars were absent. [Capture summary](../../evidence/v2/ankit/synthetic-demo/summary.json) |
| [V2 recovering](../dashboard/v2-synthetic-recovering.png) · [V2 unavailable](../dashboard/v2-synthetic-unavailable.png) | Fig. X. Fleet recovery and unavailable-state presentation in controlled browser fixtures. | Original-skill implementation at corrected revision `ca1cdb4`. [Matched evaluation](../../docs/findings/v2-frontend-skill-comparison.md) |
| [V1 healthy](../dashboard/v1-live-healthy.png) · [Fault](../demonstration/v1-live-targeted-fault.png) · [Clear](../demonstration/v1-live-targeted-clear.png) | Fig. X. Live V1 dashboard before injection, during the targeted vehicle-002 fault, and after clearance. | Prepared two-vehicle deployment on merged revision `4afbbd8`. [Historical source captures](../../evidence/v1/merged-main-live-20261115T191503Z) |
| [Matched Fleet skill captures](../skills/fleet-frontend-side-by-side.png) | Fig. X. Original and customized frontend skill outputs with identical stale-state fixtures. | One implementation per skill with review follow-up. [Selection and comparative evidence](../../docs/findings/v2-frontend-skill-comparison.md) |
| [CI and testing slide](../verification/testing-and-ci.png) | Fig. X. Historical verification gates for V1 and the V2 session-compatibility checkpoint. | Use the [verification index](../verification/README.md) for pinned main CI. |

For V2 isolation and recovery, use the [scenario log](../../evidence/v2/ankit/synthetic-demo/scenario-ground-truth.jsonl)
with the [matched responses](../../evidence/v2/ankit/synthetic-demo/results.json)
and [captured MQTT events](../../evidence/v2/ankit/synthetic-demo/capture.jsonl).
They cover inject, clear, sensor failure, dropout, the selected vehicle's fresh
recovery, and healthy peers.

The tracked baseline has no confirmed three-vehicle CARLA screenshot. The
[real CARLA actor manifest](../../evidence/v2/emmanuel/carla-fleet-runner/live-2/manifest.json)
and [run summary](../../evidence/v2/emmanuel/carla-fleet-runner/live-2/summary.json)
are the available source-run evidence. A three-actor capture with visible IDs
and a joined CARLA dashboard capture remain open visual evidence.
