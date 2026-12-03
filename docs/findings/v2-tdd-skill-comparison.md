# V2 test-driven-development skill comparison

This paired exploratory case study compares Emmanuel's customized test-driven-development
skill with its original on one real CARLA runner task. Both runs started at `421606c`
(the PR #81 head before Ankit's fourth review) with the same prompt, model and tools, and
ran in parallel with no human intervention. One trial per skill cannot isolate a causal
skill effect. Full record: [evaluation README](../../evidence/v2/emmanuel/skill-evaluation/README.md).

[Customized skill](../../skills/v2/emmanuel/test-driven-development/SKILL.md) ·
[Diff](../../skills/v2/emmanuel/test-driven-development/v1.0.0.diff) ·
[Provenance](../../skills/v2/emmanuel/test-driven-development/PROVENANCE.md) ·
[Figure](../../report_items/skills/tdd-skill-evaluation.png)

## Customization

Review rounds on #76, #81 and #82 repeatedly found defects where a change is applied to
the simulator and confirmed only on a later tick. Version 1.0.0 adds one section to the
Superpowers 7.0.2 skill: a boundary-case table to work through before the first test, a
rule to prove each boundary test fails for the right reason, and a rule to trace findings
to tests and state what fakes cannot show. Course basis: ENGR5510G Topic 2, slides 38
(verification) and 40 (traceability), from the [course references](../../evidence/v2/task-1/course-references.md).

## Method

- **Task:** Ankit's review finding on partial obstruction injection, retries and
  confirmed-frame braking evidence.
- **Hidden checks:** three tests not shown to the agents, calibrated to fail at
  `421606c` and pass at the real fix `d6d51e1`.
- **Grading:** a fresh read-only reviewer graded the diffs as "A" and "B" against a fixed
  10-point rubric built from the defects reviewers actually found.

## Results

| Measure | Original | Customized |
|---|---:|---:|
| Hidden checks | 1/3 | 2/3 |
| Blind rubric (/10) | 6 | 8.5 |
| Own suite after the change | 215 passed | 217 passed |
| Elapsed time | 84.8 s | 140.8 s |
| Tool calls | 10 | 12 |
| Human corrections | 0 | 0 |

The customized run also fixed the retry after an unconfirmed inject tick, which the
original left as a no-op success. It took about 66 % longer. Neither run handled the
repeated CLEAR case, although the customized boundary table lists it. Neither commit
stated evidence limits, which the new section asks for (rubric: original 0, customized
0.5), and both left a defect the review found later: actuation in `control()` is not
undone on an unconfirmed frame.

## Limits

One trial per skill, one task and one model; the difference may partly be run-to-run
variation, and this is not a statistical result. The skill's author wrote the rubric;
blind grading reduces but does not remove that bias. The grader did not re-run the
agents' tests against `421606c`.
Agent reports, such as the customized run removing the fix path to confirm its tests,
are self-reported. Token counts are recorded in the evaluation README but are not a cost
comparison.
