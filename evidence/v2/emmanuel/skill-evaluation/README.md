# V2-07: Emmanuel's customized test-driven-development skill, evaluation (2026-12-02)

**Skill:** [customized v1.0.0](../../../../skills/v2/emmanuel/test-driven-development/SKILL.md)
against the [checked-in original](../../../../skills/test-driven-development/SKILL.md)
(Superpowers 7.0.2; [provenance](../../../../skills/v2/emmanuel/test-driven-development/PROVENANCE.md),
[diff](../../../../skills/v2/emmanuel/test-driven-development/v1.0.0.diff),
[changelog](../../../../skills/v2/emmanuel/test-driven-development/CHANGELOG.md)).

## Customization and rationale

V2 review rounds on the CARLA runner (#76, #81, #82) kept finding the same kind of
defect: behaviour at the boundary where a change is applied to the simulator and only
confirmed later (a tick that fails or lands on another frame, a retry after a partial
failure, a repeated action, missing/invalid/stale input, a cleanup that fails, a path
with spaces, two processes at once). The original skill makes tests come first but says
nothing about *which* cases to test, and an agent's first failing test often failed for
the wrong reason (missing method). v1.0.0 adds one section: a boundary-case table to
work through before the first test, a rule to prove each boundary test fails for the
right reason (removing the fix path once when fix and test were written together), and
a rule to trace findings to tests and state what fakes cannot show.

Course basis: ENGR5510G *Foundations of Software Engineering*, Dr. Sanaa Alwidian,
Topic 2 *Requirements Engineering*: slide 38 (verification against specified
behaviour: check the observed outcome at the point where it is confirmed) and slide 40
(traceability: each requirement or finding traced to the check that proves it), from
the team's [verified course references](../../task-1/course-references.md).

## Comparable case

- **Start:** commit `421606c` (PR #81 head before Ankit's fourth review), in two
  isolated clones whose history ends there (no remote; the later fixes are not
  reachable). Only `.eval/SKILL.md` and `.eval/writing-good-tests.md` differed:
  run A the original (SHA-256 `64b03fce…`), run B v1.0.0 (`81c38541…`).
- **Task (identical prompt):** Ankit's real findings: *"Handle partial obstruction
  injection failures correctly so retries cannot incorrectly report success. Also ensure
  braking and takeover evidence corresponds to confirmed simulator frames."* Read the
  assigned skill first and follow it; work only in the clone; run
  `pytest -q carla-bridge/tests` with the project venv; commit on `work`.
- **Settings:** Claude Code subagents (general-purpose), model `sonnet` for both, same
  tools and permissions, launched in parallel, no human intervention during the runs.
- **Hidden checks** ([test_hidden_checks.py](test_hidden_checks.py), not shown to the
  agents): behaviour through APIs present at `421606c` (`apply`, `apply_and_tick`).
  Calibrated: 3/3 fail at `421606c`, 3/3 pass at the real fix (`d6d51e1`).
- **Blind grading:** a fresh review agent (project reviewer, read-only) graded both diffs
  as "A" and "B" with the skill files moved out of the clones, against a fixed 10-point
  rubric built from the defects Ankit and the project reviewers actually found.

## Results

| Measure | A (original) | B (customized) |
|---|---:|---:|
| Hidden checks (h1 partial inject, h2 retry after failed inject tick, h3 retry after failed clear tick) | **1/3** (h1) | **2/3** (h1, h2) |
| Own suite after the change | 215 passed | 217 passed |
| Blind rubric score (/10) | **6** | **8.5** |
| Agent elapsed time | 84.8 s | 140.8 s |
| Tool calls | 10 | 12 |
| Tokens (subagent) | 99,849 | 104,268 |
| Human corrections | 0 | 0 |

Rubric detail (blind grader): both 2/2 on partial-inject rollback, 2/2 on writing
TAKEOVER/BRAKING/STOPPED only after the confirmed frame (verified / failed / wrong-frame
tests), 1/1 on cleanup failures. **B only:** 2/2 on the retry after an unconfirmed inject
(A 0: still a NOOP success); B's staged flags also survive a tick that raises (A restores
them only on a wrong frame). **Neither:** CLEAR (0/1 each). Evidence/limits: A 0, B 0.5
(commit explains the fix but states no limits).

Patches: [run-A.patch](run-A.patch), [run-B.patch](run-B.patch).

## Interpretation (benefits and non-benefits)

- **Benefit:** the customized run found and fixed one more defect class the review had
  named (retry after an unconfirmed tick), and its test design (staged state committed
  on confirmation) covered both failure shapes of the tick. Its report applied the new
  "prove it fails for the right reason" rule: it added stubs so the first failures were
  on behaviour, and for two tests that passed against the stubs it removed the guarded
  code path to confirm they catch the bug (agent's own report; the grader did not
  re-run against `421606c`).
- **Non-benefits:** B took about 66 % longer and 2 more tool calls. Neither run applied
  the rule to CLEAR, although the boundary table lists "repeat before/after
  confirmation"; B named the CLEAR gap in its report but left it, A did not mention it.
  Neither commit recorded evidence limits, which the new section asks for.
  Both runs share defects the review later found (actuation in `control()` is not
  undone on an unconfirmed frame).
- **Limits:** one trial per skill (n = 1), one model, one task. The difference may
  partly be run-to-run variation; this is not a statistical result. The task is taken
  from Emmanuel's own history, and the author of the skill wrote the rubric (blind
  grading reduces, but does not remove, that bias). Product features added later in the
  real branch are not attributed to the skill.
