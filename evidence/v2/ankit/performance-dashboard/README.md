# V2 Performance & Testing dashboard verification

- Date: 2026-12-01. Branch: `ankit/feature/v2-performance-ui`.
- Base: `a0783d0e8249488af506d6c5e54233fc44f16112` (origin/main, including Diagnostics #85).
- Data binding checkpoint: `722e56142fe0b079eb3716217fa24829ba47b59a`.
- Responsive design and tested frontend revision: `2fffa5a3d46d8ff822aaca58ad7f7c353e08425c`.

## Sources and boundaries

| Dashboard section | Source and interpretation |
|---|---|
| Average, P95, throughput, success, experiment runs | Existing V1 fixture and original [experiment CSV](../../../../experiments/results/experiment-summary.csv). The legacy test summary preserves the fixture's recorded verification flags. |
| MVP and V1 comparison | Frontend static projection of the [MVP timing CSV](../../../v1/mvp-timings-20261108T010116457743Z.csv) and [V1 campaign statistics](../../../v1/verification-20261115T024001Z/statistics.json). The chart plots the historical command-to-observed-MQTT medians for each run. The table identifies the distinct V1 Ditto observation and V2 ground-truth/source boundaries. Workloads differ and the dashboard does not compute a speedup. |
| CPU and memory | V1 shows the scoped Ditto connectivity container's reported CPU median and observed used-memory range from [Docker stats](../../../v1/verification-20261115T024001Z/resource-summary.json). V2 shows collector medians by measured target. Unmeasured hosts and containers have no inferred values. |
| V2 detection, recovery, trial outcomes and coverage | Existing `scripts.v2_acceptance.measure` summary. Scope labels distinguish a recorded joined CARLA capture from a synthetic check. MQTT, confirmed Ditto writes, API observations and browser observations remain separate selectable capture boundaries. A captured zero with a positive denominator shows 0%, and an omitted boundary or empty denominator shows Unknown. |
| Apache Beam | Pending. No Beam implementation, approved summary schema, or synthetic Beam fixture was available in the fetched branches or open pull requests. The page uses the existing acceptance collector output and does not interpret it as Beam data. |

## Serve a V2 measurement summary

Follow the [V2 measurement procedure](../measurements-comparison/README.md) for an approved capture. Write the collector output with `python -m scripts.v2_acceptance.measure capture.json > summary.json`. Serve that file with the dashboard or through an existing permitted static endpoint. Before the page module loads, set `SDV_CONFIG.V2_MEASUREMENT_SUMMARY_URL` to the served summary URL. The existing V2 API configuration also makes the page open on V2. A V1 deployment without either setting opens with the historical V1 experiments. The summary request is read-only and uses the existing frontend client.

The collector supplies medians, sample counts, clock uncertainty and run outcomes. It does not supply an average or P95 propagation latency, throughput, or an experiment success-rate metric. Those V2 cards display Unknown. Without a configured V2 result, measurement fields awaiting the capture show Pending. The dashboard does not substitute synthetic measurements when a configured source fails.

## Verification

| Check | Result |
|---|---|
| `npm --prefix frontend test` | Exit 0, 17 passed. The new cases first failed with missing data adapter exports. Verified zero and missing coverage, collector shape and provenance, and failed versus unconfigured fetch. |
| `python -B -m unittest tests.test_v2_measure -q` | Exit 0, 3 passed. The [synthetic browser payload](synthetic-collector-summary.json) was generated using the existing Python measurement test input plus a time-out trial with the twin capture omitted, through the unchanged `summarize()` function. |
| `PLAYWRIGHT_MODULE=/tmp/sdv-vehicles-browser/node_modules/playwright-core/index.mjs PERFORMANCE_SCREENSHOTS=evidence/v2/ankit/performance-dashboard node frontend/tests/performance-browser.mjs` | Exit 0. Chrome via intercepted HTTP and actual V1 static fixtures. Covered V1 experiment selection, historic data and navigation, V2 pending and source failure, synthetic scope and timed-out runs, separate MQTT/Ditto captures, measured zeros, absent boundaries, and horizontal fit at 820 and 375 px. The first browser run exposed incorrect decimal expectations in the test. The assertions now use the existing legacy formatters' precision. |
| `git diff --check origin/main...HEAD` | Exit 0. |

Applied [SDV Frontend Design v1.0.0](../../../../skills/sdv-frontend-design/SKILL.md) and the repository's test-driven development and verification skills. Matched the [Performance reference](../../../../frontend-design-sample/performance.png) with Fleet navigation, muted summary cards, responsive comparison and coverage charts, and traceable run details. Tablet screenshot review identified wrapping in narrow table columns. The final tablet layout stacks the panels so the tables have more room. This records the existing customization in use.

Screenshots show [desktop historical](desktop-historical.png), [desktop synthetic](desktop-synthetic.png), [tablet timeout](tablet-timeout.png), and [mobile timeout](mobile-timeout.png). The V2 screenshots are synthetic component evidence. A joined live V2 capture and Bayan's approved Beam publication contract and endpoint remain pending.
