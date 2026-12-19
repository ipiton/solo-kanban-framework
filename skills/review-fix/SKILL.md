---
name: review-fix
description: "Fix the findings of /solo-kanban:deep-review inside the task branch itself; only heavy findings go to the tech-debt catalog. Use after deep-review returns FIX, DEFER or UNKNOWN-BLOCKING, before write-tests."
argument-hint: "<task-slug>"
allowed-tools: Bash(${CLAUDE_PLUGIN_ROOT}/bin/sk-addon:*)
---

# Review Fix

Close the findings of `/solo-kanban:deep-review` **in this same task**, instead of parking them in the tech-debt catalog (`${user_config.planning_dir}/entries/tech-debt/`).

## Project add-on

!`"${CLAUDE_PLUGIN_ROOT}/bin/sk-addon" review-fix`

Steps in the project add-on extend this skill; where the add-on names a step, apply it at that step. If the line above is a literal command, shell execution is disabled: tell the user that the project add-on was not loaded.

Pipeline position: `implement` -> `deep-review` -> **`review-fix`** -> `write-tests` -> `testing`. Run it when the verdict contains FIX, DEFER or UNKNOWN-BLOCKING. A clean PASS with no DEFER means: skip this step.

`$ARGUMENTS` is the task slug. Default: the content of `<git_dir>/task-slug` (the task marker), else the branch name without its prefix.

**Why fix by default.** A small fix is cheaper while the context is fresh than a catalog entry someone has to re-read and re-derive later. The default flips from "debt unless proven otherwise" to "fix unless proven heavy".

**Invariant: no orphan findings.** Every FIX/DEFER finding ends with **exactly one** outcome from the table in Step 6. Only the default destination changed.

## Step 0: Pre-flight

```bash
ROOT=$(git rev-parse --show-toplevel)
BRANCH=$(git -C "$ROOT" branch --show-current)
SLUG="${ARGUMENTS:-$(cat "$(git -C "$ROOT" rev-parse --absolute-git-dir)/task-slug" 2>/dev/null)}"
SLUG="${SLUG:-${BRANCH#*/}}"
cat "$ROOT/${user_config.tasks_dir}/$SLUG/review-verdict.json"
```

Stop conditions:

| State of the artifact | Action |
|---|---|
| file missing | run `/solo-kanban:deep-review` first: nothing to fix without a verdict |
| `gate: blocked`, `reason: triage_*` | the review pipeline degenerated; its findings cannot be trusted. Re-run `/solo-kanban:deep-review` |
| `gate: blocked`, `reason: tree_*`, or `tree_branch` differs from the current branch | the verdict belongs to another tree. Re-run `deep-review` in this tree |
| `gate: blocked`, `reason: quote_*` | the judge's reading was not confirmed. Re-run the judges of the findings listed in `quote_failures` and the gate. Never edit a quote by hand |
| current branch is `${user_config.integration_branch}` | stop: code edits on the integration branch are forbidden (the main-branch hook enforces it) |

Findings input is the file named in the artifact's `findings` field (usually `${user_config.tasks_dir}/<slug>/review-input.json`). The FIX / DEFER / DROP classes and UNKNOWN-BLOCKING zones are already computed and stored in the artifact's `triage_stdout` (sections `## FIX`, `## DEFER`, `## UNKNOWN-BLOCKING`). Take the classes from there and match findings to `findings[]` by `path:line`. **Do not recompute classes yourself.**

```bash
python3 -c 'import json,sys;v=json.load(open(sys.argv[1]));print(v["findings"]);print(v["triage_stdout"])' "$ROOT/${user_config.tasks_dir}/$SLUG/review-verdict.json"
```

Never run `sk-review-triage` directly to obtain a verdict: it refuses outside the gate on purpose, and the verdict must come from `sk-review-gate`.

## Step 1: Inventory

Build the work list from the triage output and the input JSON:

- **FIX**: all findings.
- **DEFER**: all findings, sorted by severity, then judge score.
- **CRITICAL with judge score <= 25**: the matrix puts them in DEFER with a re-check note. First decide who was wrong, the judge or the reviewer, then fix.
- **UNKNOWN-BLOCKING**: zones nobody verified.
- **DROP**: do not touch. The judge found them false or nitpicks with no project rule behind them; fixing one is a diff without a reason.

Before touching a finding, **re-read the code at `path:line`**. The code may have changed since the review; a finding that no longer applies gets outcome `stale` with a note on what changed.

## Step 2: Heavy or fix now

**Default: fix.** A finding goes to the debt catalog only if at least one heavy sign holds. Check the sign against the code or the rules, not against a feeling of "this is long".

| # | Heavy sign | How to check |
|---|---|---|
| T1 | The fix needs an action the project's rules put under "ask first": DB migration, new package/service/interface, auth or security logic change, deleting files or features | by the content of the fix |
| T2 | The fix changes an API contract or needs cross-service integration (a separate spec is warranted) | handler/DTO changes and has a consumer outside the diff |
| T3 | The fix leaves the task's perimeter: touches a module or service absent from `git diff ${user_config.integration_branch}...HEAD --name-only` | compare file lists |
| T4 | Estimate above ~3 hours, or it touches several modules/screens | rough estimate, labelled as an estimate |
| T5 | Proof needs production data, a load measurement or an observation window unavailable in the session | the finding becomes an entry whose follow-up record states the check and its outcome fork (see `finalize` Step 7, record = action) |
| T6 | A fork whose choice belongs to the user (product trade-off, price, UX) | ask the user. "Works as intended" gives outcome `accepted` |
| T7 | Two consecutive fix attempts fail verification | write down what the attempts revealed; it is worth more than the original finding |

**"Not my area" and "code predates this task" are not heavy signs on their own.** A pre-existing finding whose fix fits within the files of the diff and touches none of T1-T6 must be fixed. A pre-existing finding in **other** files is covered by T3.

Print the plan as a table `id | class | severity/score | decision (fix | heavy:T<n> | re-check) | one line about the fix`, then go straight to Step 3. No plan confirmation is needed: invoking the skill authorises the fixes. Exceptions: T1 and T6 are decided by the user.

## Step 3: Fix

Order: FIX first, then DEFER; inside each group from CRITICAL to LOW. For each finding:

1. **Behavioural claim with `evidence_class: code-read`** ("will crash", "returns the wrong value") was not confirmed by the judge above 50. Reproduce it before fixing: run an existing test, a scratch script, or read production logs. If reproduction refutes the finding, set outcome `refuted` and record exactly how. Fixing a bug that does not exist is the same error with the opposite sign.
2. **Minimal fix** following the finding's `Fix` field, but not blindly: `Fix` is a reviewer's suggestion, a claim, not a specification. The project's rules (as documented in its AGENTS.md or CLAUDE.md) apply in full.
3. **Verify right after the edit**, run by the orchestrator: the project's type-check/vet/lint command for the touched package plus its tests; for scripts, a syntax check plus the test if one exists.
4. **One commit per finding or tight group**: `fix: <what was fixed> (review <id>)`. Separate commits populate `resolved_findings[].commit` and allow reverting one fix.

**Delegation.** A mechanical fix with an unambiguous `Fix` and a verify command may go to a cheaper subagent. Coupled multi-file fixes and architecture findings stay with the orchestrator. A subagent's report is a claim: the orchestrator runs the verify command before saying "done".

**Test files.** The review-verdict hook refuses to create test files until the verdict is `gate: pass`. If a finding needs a new test as part of its fix, fix the production code first, move the gate (Step 5), and write the test later in `/solo-kanban:write-tests`; record it in `review-findings.md` as "test for <id> -- in write-tests" so the test debt is not lost. If the hook blocks you: run the missing step; never bypass it.

**UNKNOWN-BLOCKING** zones are closed by a targeted check: grep the consumers, run a test, inspect production rows. The result is either a finding (which enters this same cycle) or a note "closed: <by what>". If it cannot be closed, record `ACCEPT` with a justification. Sign T5 applies as to any finding.

## Step 4: Independent verification of the fixes

The one who fixed cannot confirm the fix. Launch **one** read-only reviewer subagent on a **different model** than the one that did the fixing (cross-check, same logic as model rotation between `deep-review` stages). Prompt skeleton:

```
You are checking whether code-review findings are closed by fixes on branch {BRANCH}.

Tree: {ABS_WORKTREE}. Use the absolute path in EVERY command (git -C {ABS_WORKTREE} ...).
Control: `git -C {ABS_WORKTREE} branch --show-current` must equal {BRANCH}; if not, stop.

Findings and their fixes: {per finding: id | path:line | severity | description | evidence | fix commit}
Fix diff: `git -C {ABS_WORKTREE} show <commit>`.

For each finding report:
- closed: yes | no | partial
- regression: describe if the fix broke adjacent behaviour or violates a project rule, else "none"
- evidence: file:line or command output the verdict rests on
- evidence_class: code-read | call-path-traced | test-executed

Do not re-evaluate the finding and do not hunt for new problems outside the fixed lines.
```

- `closed: no|partial`: go back to Step 3. A second failure triggers T7 and the finding goes to debt.
- `regression` other than none: fix it in the same cycle; the regression is itself a new finding with `source: review-fix`.

## Step 5: Re-gate

Build `${user_config.tasks_dir}/<slug>/review-input-after-fix.json` as a copy of the original input in which:

- `findings[]` **no longer contains** findings with outcome `fixed` (only after `closed: yes` in Step 4), `refuted` or `stale`;
- a top-level `resolved_findings[]` is added: `{id, outcome, commit?, evidence}` for every removed finding. The triage does not read it as input; it leaves a git trail so that removing a finding from the gate input does not look like tampering;
- `coverage_unknown[]` has the closed zones removed; the rest keep `intersects_findings`;
- the judge quotes (`judge_quote*`) of remaining findings stay untouched. Fixes shift lines; with `resolved_findings` present the gate skips quote matching (`quote_check: skipped_after_fix`) **only if** the previous verdict's `quote_check` was `match`, `not_required` or `skipped_after_fix`. Otherwise remaining CRITICAL/HIGH findings are matched as usual and shifted lines give `blocked`: that is a signal to re-run their judges, not to adjust a quote.

```bash
sk-review-gate --findings ${user_config.tasks_dir}/<slug>/review-input-after-fix.json --slug <slug>
```

Expected: `gate: pass`. `fix_required` means a FIX finding is still unfixed: do not leave it that way. `blocked` means the input itself is broken: repair the JSON, not the verdict.

## Step 6: Outcomes

Each FIX/DEFER finding receives exactly one outcome, recorded in `${user_config.tasks_dir}/<slug>/review-findings.md`:

| Outcome | What to record |
|---|---|
| `fixed` | id, commit, the Step 4 verdict |
| `refuted` | how it was refuted (command and output) |
| `stale` | what changed in the code |
| `accepted` | section ACCEPT: justification and whose decision |
| `heavy:T<n>` | `review-findings.md` **and** a catalog entry: `${user_config.planning_dir}/entries/tech-debt/<SLUG>.md` or `entries/bugs/<SLUG>.md` (a reproducible defect in code is a bug; a structural weakness is debt). Use `${CLAUDE_PLUGIN_ROOT}/templates/entries/{tech-debt,bug}.md`, set `Refs: ${user_config.tasks_dir}/<slug>/review-findings.md (<id>)` and name the sign T<n> in the problem statement |

Heavy entries are written **on the task branch**, not on the integration branch; they reach it with the merge. Before creating one, search for a duplicate by meaning, not only by slug; if one exists, extend it (this finding is a new independent instance, which raises its priority).

The line of every `heavy:T<n>` finding must **name the slug** of the live entry it was transferred to; a reference to an outcome in another section is repeated with the target slug. If the entry was created under a different name, write the actual slug on that line. `finalize` checks this.

**Orphan check before the report:** each id from FIX and DEFER of the original input must appear in `review-findings.md` exactly once with one of the five outcomes. A mismatch means the step is not finished.

## Step 7: Report

```
# Review Fix -- {branch}
- Findings in: FIX N / DEFER N / UNKNOWN-BLOCKING N
- fixed N | refuted N | stale N | accepted N | heavy N (T1 a, T2 b, ...)
- Sent to debt: {entry slugs or "nothing"}
- Tests deferred to write-tests: {ids or "none"}
- Gate: {gate} ({verdict})
```

Commit the accounting: `review-findings.md`, `review-input-after-fix.json`, `review-verdict.json` and any new debt entries. Next step: `/solo-kanban:write-tests`.

## Done when

- only findings with outcome `heavy:T<n>` reached the tech-debt or bug catalog from this run, and each names its sign;
- every `fixed` finding has a commit and a `closed: yes` verdict from an agent that did not fix it;
- no finding vanished from the gate input without a `resolved_findings` line;
- the final `review-verdict.json` was produced by running `sk-review-gate` on `review-input-after-fix.json`, not edited by hand;
- DROP findings are untouched.

## Session boundary

This step edits code and belongs to the same session as `deep-review`: the findings are already in context. After `gate: pass` is a natural point to break the session before `write-tests`.
