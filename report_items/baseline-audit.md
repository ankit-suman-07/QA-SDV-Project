# V2 report baseline audit

Implementation baseline on December 4, 2026 is
[99187494258993ff093921e4c3720e54605576c1](https://github.com/ankit-suman-07/QA-SDV-Project/commit/99187494258993ff093921e4c3720e54605576c1).
The merged report inputs include [#94 TDD evaluation](https://github.com/ankit-suman-07/QA-SDV-Project/pull/94),
[#95 supporting telemetry](https://github.com/ankit-suman-07/QA-SDV-Project/pull/95)
and [#96 synthetic demo](https://github.com/ankit-suman-07/QA-SDV-Project/pull/96).
Each run retains its own tested revision.

| Existing material | Audit finding | Report treatment |
|---|---|---|
| Architecture and detailed diagrams | Earlier proposal and original single-vehicle concept are distinct. The V2 overview predates the joined synthetic fallback and supporting telemetry. | Use a consistent four-stage set. Retain the earlier multi-vehicle proposal and detailed diagrams as historical or technical references. |
| Dashboard and demonstration images | Several V2 images use browser fixtures. Four newer dashboards show real services with synthetic inputs. | Cite the original captures in place. Identify the source and runtime boundary in each caption. |
| Stage charts and CI slide | Existing timing charts use different workloads. The CI slide describes an earlier revision. | Keep historical figures with their boundaries and pin current CI separately. |
| Skills | The three-study overview predates the merged TDD study. | Show the required debugging, frontend and TDD pairings with their original score scales. Preserve the verification study alongside them. |
| Measurement and acceptance claims | Older findings predate joined synthetic evidence. CARLA source captures, synthetic joined runs and persistence receipts cover different boundaries. | Update current findings and map the remaining gates explicitly. |

Authority follows the [source index](../docs/SOURCE-OF-TRUTH.md),
[objective](../docs/02-project_objective.md),
[scope and rubric](../docs/08-project-scope-and-acceptance.md),
[V2 responsibilities](../docs/13-FINAL-phase-v2-tasks-and-acceptance.md)
and [interface contracts](../docs/v2-interface-contracts.md).
The report verification applies the [V2 verification skill](../skills/v2/ankit/verification-before-completion/SKILL.md)
by checking captions against primary evidence, resolving links and validating rendered figures.
