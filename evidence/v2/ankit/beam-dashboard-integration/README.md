# V2 Performance Beam integration

December 2, 2026. Base `5588ffc2092e63252599f268842d73f5379ff60f` includes #86 and #87. Browser-tested UI revision `ac8fc2a0c0f2644ee2abcc61e3ea6f3ef0389a2a`. The verification commit adds this record, screenshots, the browser assertions used for this run, and setup instructions.

## Design and contract

Applied the customized [SDV Frontend Design skill](../../../../skills/sdv-frontend-design/SKILL.md) v1.0.0. The design pass kept Beam capture metrics together inside the existing V2 view and preserved the collector's source/ground-truth boundary and the V1 default. The implementation reuses the card, bar, table and panel styles. At narrower widths the charts stack and tables keep field labels in each row.

| Operator question | Beam summary 1.0.0 source and UI |
|---|---|
| How many qualifying vehicles and events were seen? | Observed and confirmed coverage and rates in separate cards. The count charts share one scale and preserve measured zero and Unknown. |
| Which deliveries were duplicates or rejects? | Delivery table keeps parser, validation and ingress counts distinct. Conflicts are identified within validation rejects. |
| Did a fault recover? | Episode state, vehicle/session, source endpoints, observed and confirmed recovery durations, and clear-to-recovery in seconds. Empty history and unknown history have distinct messages. |
| Where did this data come from? | Capture badge, run and schema, original UTC window, evidence flags, hashes and reported limitations. Capture scope is reported by the file. |

The browser first exposed a missing append in the shared card helper. Restoring the append recovered the legacy cards and mounted the Beam cards. The final desktop and mobile screenshots were inspected for ordered hierarchy, readable text, wrapped identifiers and visible unknown states.

## Reproduction and results

Python 3.12.16, Apache Beam 2.78.0, Node 24.22.3, Playwright Core 1.65.2 and Chrome 158.0.8127.88. With the [Beam CLI dependencies](../../../../analytics/beam/README.md) and existing Playwright Core test dependency installed, run from the repository root:

```sh
for fixture in three-vehicle-baseline confirmed-recovery; do
  python -B -m analytics.beam.pipeline \
    --manifest "tests/fixtures/v2/beam/$fixture/manifest.json" \
    --capture "tests/fixtures/v2/beam/$fixture/capture.jsonl" \
    --output-dir "/tmp/qa-beam-dashboard-$fixture"
done

node --test --test-isolation=none frontend/tests/performance.test.js
PLAYWRIGHT_MODULE=/tmp/qa-beam-dashboard-browser/node_modules/playwright-core/index.mjs \
  BEAM_BASELINE_PATH=/tmp/qa-beam-dashboard-three-vehicle-baseline/summary.json \
  BEAM_RECOVERY_PATH=/tmp/qa-beam-dashboard-confirmed-recovery/summary.json \
  BEAM_SCREENSHOTS=evidence/v2/ankit/beam-dashboard-integration \
  node frontend/tests/performance-browser.mjs
git diff --check
```

Both CLI runs exited 0. Summary SHA-256 values are `334d3e95fbbaf221b89d4859f7fa294181b8f409c865bf6edacc8248b4202ed7` (baseline, matches the checked-in export) and `0008ff401ac580f4efa67279a34cdfe984e3db19492a11359ed640f6db244aba` (recovery). The focused Node suite exited 0 with 5 passes. Chrome exited 0 with requests intercepted by the test harness. It exercised the generated summaries, V1 historical selection, V2 collector preservation, missing/malformed/unsupported Beam input, zero versus Unknown, and no horizontal overflow at 1440, 820 and 375 px. The sandbox initially rejected Chrome's crashpad socket. The passing run used authorized Chrome execution with the same test command. `git diff --check` exited 0.

- [Desktop synthetic baseline](desktop-synthetic-baseline.png) shows 0.75 observed events/s, 3/3 observed vehicles, and Unknown persistence.
- [Desktop synthetic recovery](desktop-synthetic-recovery.png) shows 2.5 observed events/s versus 2.0 receipt-confirmed events/s, 1/3 confirmed vehicles, and a 2.1 s observed episode with Unknown confirmed duration.
- [Mobile synthetic recovery](mobile-synthetic-recovery.png) shows the same run with stacked fields and capture provenance.

The screenshots use **synthetic generated exports**. Browser requests served those unchanged JSON bytes. Receipt-confirmed counts describe the synthetic input evidence, and confirmed episode duration remains Unknown. Deployed static hosting, recorded MQTT inputs and joined live three-vehicle acceptance remain pending. The scope is read-only display of one configured summary URL.
