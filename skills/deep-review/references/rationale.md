# `/solo-kanban:deep-review`: rationale and reference

This file holds what explains the rules of `SKILL.md` but is not needed to execute a run. Read it
when editing the pipeline, when arguing about a rule, and when diagnosing a strange verdict.

## Perspective-diverse verification

A review panel exists for **independent** voices. Independence is produced by **changing the model
and changing the lens**, and by nothing else. Three prohibitions, each closing a cheap way to fake it:

1. **Diversity is not obtained by temperature.** Temperature spread of ONE model exposes far fewer
   independent error dimensions than an ensemble of DIFFERENT models, and noise can push a panel
   toward a shared (collective) error rather than away from it. Do not use temperature for this.
2. **N runs of one judge are NOT a panel.** However many runs, it is one voice. If a report says
   "N reviewers", there must be N differing model+lens combinations behind them.
3. **Formally different models are not N independent errors.** Diversity metrics track shared
   capability, not diversity of errors, and independence can break for a reason unrelated to the
   property being checked, unobservably from inside the chain. "N independent verifiers" is a
   statement that is proven, not assumed.

**Where diversity actually exists, by stage rather than within the panel:**

| Stage | Model | Source of diversity |
|---|---|---|
| Step 2: domain panel | mid-tier x N | only the **lens** (competency): the weakest end of the scale |
| Step 2.7: architectural pass | strongest model | different model + different level (design, not competency) |
| Step 2.5: judge | cheapest model | different model + different role; guarded by a loud warning when it coincides with the reviewer |

Cross-stage orthogonality is enforced; within-panel orthogonality is not. That is a deliberate
current state: changing the model for some competencies has a cost, and the decision should be made
by measurement, not by eye.

Caveat: the literature on this concerns general LLM tasks, debate and QA, not code review. Prohibitions
1-2 hold without any transfer (they are about what diversity certainly does not give); the positive
question "how many models are enough" is not answered here.

## Gate blocking point and the test-only exception

**Blocking point:** the plugin's PreToolUse hook (`guard-review-verdict`) does not let a test file be
created, nor a test declaration added (editing an existing test without increasing their count passes),
until the artifact `${user_config.tasks_dir}/<slug>/review-verdict.json` has `gate: pass`. The order
`/solo-kanban:deep-review` -> `/solo-kanban:write-tests` is held by a tool refusal, not by the
session's good will. On `fix_required`/`blocked`, fix the findings and rerun the gate; the artifact is
overwritten.

**Exception:** if `gate: fix_required` and **all** paths in the artifact's `fix_paths` are test
files, writing tests is **allowed**. Reason: the gate's premise ("FIX => the world model in code is
wrong => writing tests is premature") is right for findings about production code and **impossible
to satisfy** for a finding about a test file itself: its fix is an edit of a test, which the same gate
forbids. The circle could not be broken from inside without bypassing the hook.

Limits: `blocked` is never unblocked (the pipeline itself is degenerate, a different axis); a missing
`fix_paths` key (old-schema artifact) => forbidden ("don't know" behaves like "there are blockers").
`fix_paths` is computed by `triage.py` with the same `classify` as the whole triage and handed over
through a side file, not an import: an import executes the module and, in abnormal runs, would crash
the gate before the artifact is written, breaking invariant W1.

If `/solo-kanban:deep-review` is embedded in a task plan, the step's verification predicate is:

```
file contains ${user_config.tasks_dir}/<slug>/review-verdict.json  "gate": "pass"
```

## Triage matrix (reference; computed by `sk-review-triage`)

The script is the authority. A discrepancy between its output and this table is a script bug.

| Severity \ Judge | score >= 75 | score 50 | score <= 25 |
|------------------|-------------|----------|-------------|
| **CRITICAL**     | **FIX**     | **FIX**  | DEFER (re-check) |
| **HIGH**         | **FIX**     | DEFER    | DROP        |
| **MEDIUM**       | DEFER       | DEFER    | DROP        |
| **LOW**          | DEFER       | DROP     | DROP        |

Score bins: `high` = score >= 75, `mid` = 26..74, `low` = score <= 25.

## Drop-rate sanity check (judge over-deference guard)

Before writing the final report, check the distribution of `judge_score`:

- **drop_rate > 40%**: domain agents are noisy; tighten the reviewer prompts (a known sloppy-reviewer signal).
- **zeroed by the judge > 85%** (share of findings with `judge_score <= 25`) **and at least 3 zeroed**, on a diff > 500 LOC with >= 3 competencies: do NOT report a clean PASS (the gate writes `blocked`).
  - The absolute floor of 3 exists because a share alone cannot tell 2 of 2 from 50 of 50: on a pure deletion with two LOW findings a live judge zeroing noise is an ordinary outcome, while the measured degeneration signature was 9 of 9.
  - It is computed NOT from `drop_rate`: DROP has two kinds: the judge zeroed the finding (a degeneration signature) and the matrix dropped LOW x mid by construction (normal). Using the overall share made the gate block more reliably the cleaner the diff was.
  - CRITICAL <= 25 goes to DEFER by the matrix but still counts in the zeroed share.
  - An abnormally high zeroed share on a large multi-domain diff means one of two things: (a) judge over-deference (same-model bias, see the orthogonality guard in Step 2.5), or (b) the pipeline collapsed into a single-actor simulation (subagent context, see the top of `SKILL.md`). Action: **re-run from the main session** with a guaranteed independent judge, or explicitly flag "potential judge over-deference, drop rate {X}% suspicious"; never present it as a clean PASS.

Rationale: a clean PASS at 100% drop is the signature of a broken pipeline, not of good code. The
check catches degraded execution before the report misleads the operator.

## Why a script classifies, not the model

Applying the matrix, computing drop_rate and deciding whether the pipeline degenerated used to be
done by the same model that ran the pipeline, including the guard "if the judge matches the reviewer,
say so": a degenerate run had to report its own degeneration. Now arithmetic counts, and the verdict
is a file the harness reads. Exit code `2` ("pipeline degenerated") was regularly read as "clean"
when only the session saw it; the gate removes that decision from the model and writes the artifact
in ALL outcomes, including a triage timeout or crash (then `gate: blocked`), because a silent file
would be indistinguishable from "not run yet".
