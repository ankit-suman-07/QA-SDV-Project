# V2 Fleet frontend skill comparison

This paired exploratory case study compares the same Fleet task starting at `700fc22a8f546b5159056242d95d85b6f0ba4388`. Run A used the original Anthropic skill. Run B used the SDV customization, which was informed by Run A's review findings. Run B read Run A's frozen checklist and reused its final browser harness before implementation. Run A's code, screenshots and review findings were opened after Run B froze its implementation and initial results. The runs were sequential, with one implementation per skill. These observations cannot isolate a causal skill effect.

[Fleet reference](../../frontend-design-sample/fleet.png) · [Run A PR](https://github.com/ankit-suman-07/QA-SDV-Project/pull/69) · [Run B baseline and field mapping](../../evidence/v2/skill-evaluation/frontend-design/run-b-customized/baseline.md) · [Run B verification and screenshots](../../evidence/v2/skill-evaluation/frontend-design/run-b-customized/README.md)

## Selection and merge

Run A was selected for the Fleet implementation. GitHub records PR #69 as merged on November 26, 2026 at 18:45:12 UTC. The merge commit `d81fe141585eae84d9af240dccffb45e4e7bfeb2` was verified on fetched `main`. PR #70 retains the Run B evaluation and adopts the merged frontend tree. The customized skill remains available on `main`. [Run A merge](https://github.com/ankit-suman-07/QA-SDV-Project/commit/d81fe141585eae84d9af240dccffb45e4e7bfeb2) · [Run B evidence PR](https://github.com/ankit-suman-07/QA-SDV-Project/pull/70)

PR #70's pre-alignment head was `c0f373c7be743b6754b1171d8921ae12284d6fdc`. The backup branch `ankit/backup/v2-fleet-ui-run-b-c0f373c` preserves the original Run B frontend and its experimental commits. The results below describe the historical revisions tested in the experiment. [Backup branch](https://github.com/ankit-suman-07/QA-SDV-Project/tree/ankit/backup/v2-fleet-ui-run-b-c0f373c)

## Revisions and provenance

| | Run A, original | Run B, customized |
| --- | --- | --- |
| Baseline checkpoint | `ea409dc3aff3d2ede826d32b17f69cc06d0299ba` | `244079f` |
| First completed implementation | `d3cb0699ad2136f67680c0a1e1d90e304574baf3` | `798ed94723b74d00a020e383d1d86f91224f2e50` |
| Corrected implementation | `ca1cdb4ab6d6bd2f12144ba1d5b382b0a640bd2b` | `126999e75c232e99423603269bcbe8465aa04db0` |
| Evidence | [Run A verification at `880be3e`](https://github.com/ankit-suman-07/QA-SDV-Project/blob/880be3eb4e008645e92fa806037e845faee2a706/evidence/v2/skill-evaluation/frontend-design/run-a-original/verification.md) | [Run B verification](../../evidence/v2/skill-evaluation/frontend-design/run-b-customized/README.md) |

The original skill SHA-256 is `d91970639e9f5c37682ac7ab60094d35f1c7c1f38d731bd56396563aee10c1d3`. Its Git blob matches the pinned upstream revision `41bbe19d1a1a7eaab5e7bb9050a417e5c6cffc8f`. Run B copied the SDV derivative version 1.0.0 from main `7c5db37f601e49a58f9281f88e730e0d279fb25d`. The baseline records its hash and confirms that the reference, starting frontend and fixtures match Run A. Both local skill files and the original license are preserved. [Pinned original](https://github.com/anthropics/skills/blob/41bbe19d1a1a7eaab5e7bb9050a417e5c6cffc8f/skills/frontend-design/SKILL.md) · [Customized skill](../../skills/sdv-frontend-design/SKILL.md) · [Original license](../../skills/frontend-design/LICENSE.txt)

## Side-by-side results

| Criterion | Run A initial → final | Run B initial → final |
| --- | --- | --- |
| Reference similarity | Both revisions capture the navigation, counts, roster and split panels. The final amber selection, compact header and aligned observation strip are closer to the reference. | Both revisions use the same layout hierarchy and muted surfaces. The taller summary, equal action and recovery columns, sage selection and larger typography differ from the reference. Review added selected status badges. |
| Requirements and data | Both revisions show the three IDs, API counts, LiDAR, observed recovery and action execution. Review extended last-known labels to V1 values. Final metadata includes explicit last-known labels and links identify their legacy destinations. | Those core requirements were present initially. Review added a stale V1 distance label and corrected roster ID casing. The renderer masks invalid V2 distance and current roster availability when a fleet request fails. The selected telemetry panel groups provenance with LiDAR. Observation metadata relies on the selected vehicle's stale banner for context. Both implementations use existing legacy destinations and expose only the supported telemetry. |
| Responsive layout | Initial 390 px table fit without page overflow but broke identifiers and status words across lines. Final stacked two-column vehicle cards are readable and compact. | Initial 390 px roster already reflowed into labeled rows. Final preserves the layout. Its two-column count strip and wrapping navigation take more vertical space than A. Supplemental 768 px checks passed. |
| Accessibility | Initial keyboard selection and visible focus worked. The matched harness found no explicit current-row marker. Final exposes row semantics and the current row when reflowed. | Keyboard selection, solid focus and explicit current-row semantics passed from the initial revision. Review restored case-sensitive display of vehicle IDs. No screen reader session or automated contrast audit was run for either implementation. |
| First defects and rework | Matched initial harness stopped at line 151 (current row assertion). Review added row roles and selection state, reflowed the roster and made stale values consistent across V1 and V2. | Matched initial harness passed all V2 assertions and stopped at line 157 (V1 stale distance). Review added the V1 label, fixed inherited uppercase roster IDs and styled selected badges. |
| Reuse and CSS | Reuses shared tokens and controls, with a Fleet override and roster labels from CSS-generated content. Rebuilds roster rows on render. Final Fleet CSS is 149 added and 11 removed lines from baseline. | Reuses shared controls, cards, typography and the freshness utility. Builds three stable roster rows and uses explicit responsive labels. Final Fleet CSS is 160 added and 11 removed lines from baseline. Both preserve the API clients and state models. |
| Elapsed time and tokens | Commit-clock intervals were 5:11 from baseline to implementation and 1:20 from implementation to correction. Full active elapsed time and token usage are unavailable. | The same commit-clock intervals were 2:10 and 2:21. Full active elapsed time and token usage are unavailable. Commit intervals include tooling and approval waits and do not measure agent performance. |
| Tests and boundaries | Initial and final 12/12 unit tests. Original initial synthetic V2 harness passed, while the matched final harness stopped on the initial current-row assertion. Final matched harness passed. | Initial and final 12/12 unit tests. Matched browser result changed from V1 stale-distance failure to pass. A supplemental synthetic run confirmed 768 px width, roster semantics and diagnostics link visibility. No joined live verification in either run. |

The common harness is the exact file from `ca1cdb4`. Matched reruns use Node 24.18.0, Chrome 157.0.8103.50 and Playwright Core 1.65.1 at 1100 × 850 and 390 × 844. The first Run B captures used Playwright Core 1.56.1 and were preserved before corrections. The matched initial reruns stop at the first failed assertion, so later assertions in those runs are unexecuted. The recovering fixture actually renders 20 m with a valid sensor and a retained fault in both archived screenshots. This corrects the statement about missing distance in Run A's verification notes. The unavailable fixture separately exercises an unknown distance. [A initial log](../../evidence/v2/skill-evaluation/frontend-design/run-b-customized/matched/run-a-initial.txt) · [A final log](../../evidence/v2/skill-evaluation/frontend-design/run-b-customized/matched/run-a-final.txt) · [B initial log](../../evidence/v2/skill-evaluation/frontend-design/run-b-customized/matched/run-b-initial.txt) · [B final log](../../evidence/v2/skill-evaluation/frontend-design/run-b-customized/matched/run-b-final.txt)

## Paired captures

Full-page captures from the specified viewport sizes. The fixture and reference depict different operational states, so visual review compares layout and hierarchy.

| State | Run A initial | Run B initial | Run A final | Run B final |
| --- | --- | --- | --- | --- |
| 1100 px recovering | [Capture](https://github.com/ankit-suman-07/QA-SDV-Project/blob/880be3eb4e008645e92fa806037e845faee2a706/evidence/v2/skill-evaluation/frontend-design/run-a-original/initial/desktop-recovering.png) | [Capture](../../evidence/v2/skill-evaluation/frontend-design/run-b-customized/initial/desktop-recovering.png) | [Capture](https://github.com/ankit-suman-07/QA-SDV-Project/blob/880be3eb4e008645e92fa806037e845faee2a706/evidence/v2/skill-evaluation/frontend-design/run-a-original/screenshots/desktop-recovering.png) | [Capture](../../evidence/v2/skill-evaluation/frontend-design/run-b-customized/final/desktop-recovering.png) |
| 390 px stale | [Capture](https://github.com/ankit-suman-07/QA-SDV-Project/blob/880be3eb4e008645e92fa806037e845faee2a706/evidence/v2/skill-evaluation/frontend-design/run-a-original/initial/narrow-stale.png) | [Capture](../../evidence/v2/skill-evaluation/frontend-design/run-b-customized/initial/narrow-stale.png) | [Capture](https://github.com/ankit-suman-07/QA-SDV-Project/blob/880be3eb4e008645e92fa806037e845faee2a706/evidence/v2/skill-evaluation/frontend-design/run-a-original/screenshots/narrow-stale.png) | [Capture](../../evidence/v2/skill-evaluation/frontend-design/run-b-customized/final/narrow-stale.png) |

## Skill changes and recommendation

The original skill calls for deliberate typography and composition, careful restraint and visual critique. The SDV derivative adds contract-to-UI mapping, sector-specific state semantics, shared muted tokens, component reuse and a narrow layout plan. It also requires selection-isolation checks, explicit synthetic boundaries and preserved initial evidence. These additions apply contract-first development and acceptance verification to a real operator view. Run B's mapping made the source clock and evaluation clock distinction explicit. Planning the narrow roster before coding removed the readability rework observed in A and led to a supplemental intermediate-width check. Both runs already omitted unsupported telemetry and separated execution from recovery, so those outcomes do not distinguish the skills.

Run B incurred additional planning and evidence work, and its initial V1 labelling failure shows that a stronger checklist does not guarantee compatibility. The reuse guidance did not yield a smaller stylesheet, and the muted palette alone did not produce a closer visual match. Driver setup and the matched reruns added verification work. Comparable token costs were unavailable. The derivative had the benefit of known Run A findings, and the final shared harness includes assertions added during Run A's review. The visual judgment is based on operator readability and the reference rather than a numerical image score.

Retain **Run A for the Fleet implementation**. Its corrected layout is closer to the reference, its narrow roster is more compact, and it labels stale metadata and legacy destinations more explicitly. Both final revisions passed the same synthetic harness. Retain the **customized skill for future dashboard work** for its contract mapping, preplanned narrow layout and reproducible evidence workflow. This recommendation concerns the frontend implementation and skill. Live acceptance and owner review remain separate.

## Merged usage follow-up — December 2, 2026

Main `f52271e` contains the Fleet implementation and subsequent Vehicles,
Diagnostics, and Performance & Testing pages. The Beam integration records
actual SDV frontend-design use, including contract mapping, a missing card
mount caught by browser verification, and a successful rerun on generated
synthetic summaries. These later changes are usage examples outside the
paired Fleet experiment. The study's original revisions, harness outcomes,
and limits on causal or productivity claims still apply.

[Vehicles](../../evidence/v2/ankit/vehicles-dashboard/README.md) ·
[Diagnostics](../../evidence/v2/ankit/diagnostics-dashboard/README.md) ·
[Performance](../../evidence/v2/ankit/performance-dashboard/README.md) ·
[Beam integration](../../evidence/v2/ankit/beam-dashboard-integration/README.md)
