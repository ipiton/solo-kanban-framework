# Solo Kanban Workflow

This document defines the default Solo Kanban pipeline as the `solo-kanban` plugin implements it. Projects can adapt the validation commands, but should keep the state model and the artifacts stable.

**Version:** 2.0

Operational policies that apply across steps (refactoring, retries, agent boundaries, discovery cost, enforcement, honesty rules) live in [`agent-policies.md`](agent-policies.md). File formats live in [`artifact-contract.md`](artifact-contract.md).

Skills are invoked as `/solo-kanban:<name>`; the command-line tools ship in the plugin `bin/` directory as `sk-*`. Paths below use the plugin options `${user_config.planning_dir}` (default `docs/planning`), `${user_config.tasks_dir}` (default `tasks`) and `${user_config.integration_branch}` (default `main`).

## State Machine

Solo Kanban uses a four-phase pipeline:

```text
QUEUE
  -> DISCOVERY: start-task -> research [--grounded]
  -> DESIGN:    spec -> plan-task [--parallel] -> [plan-improve]
  -> EXECUTION: implement -> [deep-review -> review-fix] -> write-tests -> testing
  -> CLOSURE:   finalize -> merge-to-main
  -> DONE
```

| Kind | Skills |
|---|---|
| Core | `start-task`, `research`, `spec`, `plan-task`, `implement`, `write-tests`, `testing`, `finalize`, `merge-to-main` |
| Conditional | `deep-review`, `review-fix` (see the Step Matrix) |
| Utility | `plan-improve` (iterate `tasks.md` without a reset), `qa-check` (read-only Definition of Done check), `cleanup-planning` (remove closed entries from the catalog) |
| Mode flags | `research --grounded`, `plan-task --parallel` |

`plan-task` is not called `plan` because `/plan` collides with a built-in command of Claude Code.

`finalize` has two logical phases: Phase 1 updates docs and knowledge artifacts; Phase 2 closes the task, captures follow-ups, archives the workspace, and writes the closure records. `merge-to-main` is pure mechanics — see [Closure Model](#closure-model).

Research is mandatory for every non-docs task, and so is the spec. A docs-only task may skip `Spec.md` if it changes no process, contract, architecture, or runtime behavior. For small tasks both can be light (a mini research section, a short spec) — but they are not skipped: "obvious" tasks in a large codebase regularly hide dependencies.

## States

| State | Source of truth | Transition |
|---|---|---|
| `queued` | `NEXT.md` Queue | `start-task` |
| `active` | `NEXT.md` WIP plus `tasks/<slug>/` and a task branch | work through the pipeline |
| `blocked` | `NEXT.md` WIP with a blocker note | unblock, or replace |
| `done` | archived workspace plus a `DONE.md` closure line, both on the task branch | `merge-to-main` |
| `merged` | task branch merged into the integration branch and deleted | — |

## Step Matrix

The required steps come from the task's **type** and **size**. Brackets mean "not required by themselves", **not** "at your discretion": see the two rules under the table.

| Type \ Size | Small (< 1 day) | Medium (1-2 days) | Large (> 2 days) |
|---|---|---|---|
| **bug** | research → spec → plan → implement → [deep-review] → [write-tests] → testing → finalize | research → spec → plan → implement → **deep-review** → write-tests → testing → finalize | same as Medium (slice it first, see below) |
| **feature** | research → spec → plan → implement → **deep-review** → write-tests → testing → finalize | same as Small | same as Small |
| **refactor** | research → spec → plan → implement → [deep-review] → [write-tests] → testing → finalize | research → spec → plan → implement → **deep-review** → write-tests → testing → finalize | same as Medium |
| **tech-debt** | research → spec → plan → implement → [deep-review] → [write-tests] → testing → finalize | research → spec → plan → implement → **deep-review** → [write-tests] → testing → finalize | same as Medium |
| **docs** | research → implement → testing → finalize | research → plan → implement → testing → finalize | same as Medium |

(`plan` is the skill `plan-task`; every row ends with `merge-to-main`.)

**Rule 1: writing a test file means `deep-review` is required for the task.** The verdict gate (below) refuses to write a test until `review-verdict.json` says `gate: pass`; a row without `deep-review` would have no producer of that verdict, and the test could not be written at all. The matrix would otherwise contradict itself: `write-tests` prescribed, no verdict to unlock it. `docs` tasks write no tests, so they carry neither step; if a docs task needs a test, it is not a docs task.

**Rule 2: a verdict is never more optional than the tests.** A cell where `write-tests` is unconditional and `deep-review` is in brackets is forbidden: read literally, it says "always write tests, review if you feel like it", and an agent that follows it hits the gate's refusal. The reverse (`deep-review` unconditional, `[write-tests]` bracketed) is legitimate: the verdict is stronger than what it unlocks.

**Risk signals raise a cell, they never lower it.** Profile each task against five signals and record them in `requirements.md` as one line (`Risk: C R`, or `Risk: none`):

| Signal | Code | Examples |
|---|---|---|
| Contract change | `C` | public API, wire format, DB schema, event payload, exported signature |
| Security or permissions | `S` | auth, ownership checks, PII, secrets, supply chain |
| Migration or data integrity | `M` | destructive migration, backfill, irreversible operation |
| Cross-domain | `X` | spans more than one service, screen, package, or boundary |
| Runtime impact | `R` | behavior change that needs a release, observability, a hot path |

Any `S` or `M`, or three or more signals, makes `deep-review` required even in a bracketed cell, and rules out the lightweight path. New signals discovered mid-task are added to the profile; a signal is removed only after an explicit reassessment.

**Lightweight path.** A task with no risk signal whose change cannot break behavior (typo, comment, dead-code removal, mechanical rename covered by the type checker) may use `requirements.md` only and run `implement → testing → finalize → merge-to-main`; a trivial comment-only change may skip the workspace and live as one `DONE.md` line plus the commit. See `method.md`.

### Vertical Slicing

A task estimated above two days is sliced into vertical slices before it starts. Each slice gets its own entry and workspace and passes the pipeline for its own cell: a feature with three slices is three slices going through the feature pipeline, not one bundle.

### Bundles

Several small catalog entries that touch the same subsystem may be closed in one pass as a bundle (one branch, one `testing`, one `finalize`) — see `artifact-contract.md` § Bundles.

## Research Policy

Research answers questions that cannot be safely decided from memory.

| Trigger | Examples |
|---|---|
| T1 External integration | OAuth provider, payment API, storage SDK |
| T2 Multiple viable options | REST vs async queue, rewrite vs adapter |
| T3 Security or permissions | auth, ownership, PII |
| T4 Performance uncertainty | cache, batch job, SLO-sensitive path |
| T5 Infrastructure or release process | CI/CD, packaging, deployment config |
| T6 Data or migration risk | schema change, backfill, destructive migration |
| T7 Subjective uncertainty | the right approach is not obvious |

| Level | Condition | Artifact | Limit |
|---|---|---|---|
| 0 | no trigger | none | n/a |
| 1 | one obvious trigger | `Research (mini)` section in `requirements.md` | 5 lines |
| 2 | one or two triggers needing digging | `research.md` from `research-light.md` | 30 lines |
| 3 | three or more triggers, or T1+T2, or T3+T6 | full `research.md` | 120 lines |

**Stop rule:** a research file above 120 lines is already a specification — split the task or move the content into `Spec.md`.

`research --grounded` is a stricter mode: claims are tied to code, docs, logs, specs, or cited external sources, and guesses are labeled as open questions.

### Parallel Options

When a wrong choice would be expensive (level 3 research, security or data decisions, cross-service integration, or a decision that costs more to roll back than to build), generate options with several independent agents instead of one pass. Each agent receives the same findings and one **lens**, and does not see the others' output:

| Lens | Question the agent answers |
|---|---|
| `minimal-diff` | What is the smallest change that satisfies the requirements? |
| `reuse-first` | Is there a working donor pattern in the repository for this class of problem? |
| `reversibility` | What is cheapest to roll back, and what happens on a partial failure midway? |
| `operational` | What does it cost to run: observability, diagnosis, who learns about a failure and how? |

`minimal-diff` and `reuse-first` often collapse into one answer in a mature repository — the smallest change *is* the donor; if the donor is obvious up front, replace one of them with `operational`. The main session merges the options, not an agent. Convergence is data, not confirmation: record "3/3 lenses converged on A" as a fact, and read it as "the solution space is narrow", not as proof that A is right. The most valuable output is often a lens's objection rather than its option. Option generators run without write access.

### Evidence

`tasks/<slug>/evidence/` holds only what cannot be re-obtained from the repository: live measurements, production responses, excerpts of external pages, evaluation output. Create it only when `research.md` or the Spec's Design Premises contain a `measured` premise. Do not copy repository files into it — git already holds them.

## Plan Iteration

`plan-task --parallel` is for independent work that can safely run in separate worktrees or agent lanes — only when write scopes are disjoint and verification can run per lane.

`plan-improve` updates an existing `tasks.md` without resetting the task: better sequencing, clearer verification, or narrower steps after implementation or review revealed a problem.

## Per-Step Gates

| Gate | When | Expected check |
|---|---|---|
| Branch/workspace exists | after `start-task` | the branch is not the integration branch; `tasks/<slug>/requirements.md` exists |
| Requirements exist | before `spec` | problem, scope, success criteria, non-goals are defined |
| Research complete | before `spec` | open unknowns are resolved or explicitly carried forward |
| Spec exists | before `plan-task` | target design, design premises, risks, contracts, validation are defined |
| Plan exists | before `implement` | `tasks.md` has concrete steps with `verify:` commands |
| Review verdict `pass` | before `write-tests` | `tasks/<slug>/review-verdict.json` has `"gate": "pass"` for this branch |
| Tests and checks pass | before `finalize` Phase 2 | the project's gate command and the tests of the affected area pass |
| Docs updated | `finalize` Phase 1 | docs match changed behavior |
| Planning updated | `finalize` Phase 2 | `NEXT.md`, `DONE.md`, the catalog, and follow-up entries reflect reality on the task branch |
| Up to date | end of `finalize` | the task branch contains the latest integration branch |
| Conventional commits | before `merge-to-main` | commit messages follow the project's convention |

"The project's gate command" is whatever the project documents in its `AGENTS.md` or `CLAUDE.md` (lint, type-check, tests, build). `qa-check` is a read-only utility that reports pass, warn, or fail per Definition of Done item without mutating task state.

## Deep Review

`deep-review` is an independent multi-perspective review. It exists because the author and the tests they wrote share one mental model: `testing` checks that the pieces are consistent, but tests written under a wrong premise confirm it instead of refuting it. Deep review brings an anchor from outside the artifact: the Spec's Design Premises, the git history of the touched code, and domain checklists built from past incidents.

### Position: After Implement, Before Write-Tests

`deep-review` is a separate step, not a part of `testing`.

- **Why before `write-tests`:** a design defect found after tests exist forces rewriting both the code and the tests written for it.
- **Maturity threshold:** every implementation step in `tasks.md` is checked. Reviewing half-built code produces findings that go stale with the code.
- **What to expect there:** normative and design findings — ownership, fail-open paths, layering, wrong premises. Behavioral findings that need a run to confirm are deferred to `testing`, where runs exist.

### What Happens To The Findings

`review-fix` works through the findings in the same task, on the same branch. `fix` and `defer` findings are fixed by default; a behavioral deferred finding is first reproduced, and a refuted one is closed as `refuted`. Only heavy findings go to the catalog (`entries/bugs/`, `entries/tech-debt/`): those needing an Ask-First decision, an API or cross-service change, work outside the task perimeter, more than about three hours, production data, a decision of the owner, or two failed attempts. Everything else is fixed or rejected, not filed.

### The Verdict Is An Artifact, Not A Line In A Report

The review input (findings with severity, a judge score, and for the severe ones a verbatim quote of the line the judge read) is passed to the gate **from the tree of the branch under review**:

```bash
sk-review-gate --findings findings.json --slug <slug>
```

It runs `sk-review-triage` (a deterministic matrix: `CRITICAL`/`HIGH` with a high score are `FIX`, medium are `DEFER`, low are `DROP`; a behavioral claim backed only by reading code is capped at 50), checks the quotes (`sk-judge-quote`), checks that the branch named in the input equals `HEAD` of the tree the gate runs in, and writes `tasks/<slug>/review-verdict.json`. The gate **always** writes the file — also on a crash or a timeout — so that "blocked" is distinguishable from "not run yet". Exit code mirrors the verdict: 0 `pass`, 1 `fix_required`, 2 `blocked`.

| `gate` | Meaning | Next action |
|---|---|---|
| `pass` | no `FIX` finding left open; the review itself is trustworthy | proceed to `write-tests` |
| `fix_required` | at least one `FIX` finding | fix it (`review-fix`), re-run the gate |
| `blocked` | the review itself cannot be trusted | see below |

`blocked` has different natures, and the remedies differ:

| `reason` | What happened | Remedy |
|---|---|---|
| `triage_suspicious`, `triage_no_verdict`, `triage_timeout`, `triage_unusable` | the pipeline degenerated: the judge equals the reviewer, an abnormal drop rate, a crash or timeout | re-run with guaranteed independence of reviewer and judge |
| `tree_mismatch`, `tree_unverifiable` | the verdict was produced for the wrong branch, or `HEAD` could not be read | do **not** "re-run from the main session": the mismatch comes from there. Re-run from the tree of the branch under review |
| `quote_failed`, `quote_unavailable` | the judge's reading is not confirmed: the quoted line does not match the tree, or a severe finding has no quote | re-run the judges for those findings; the orchestrator does not edit quotes |

None of the outcomes means "the code is clean". Call the gate by a relative path, from the tree of the branch: the repository root is computed from the working directory, and a call from the main checkout puts the artifact where its consumer does not look.

### The Gate Sits On The Seam

The plugin ships a PreToolUse hook (`guard-review-verdict.py`) that refuses to write a test file — a new file, or an edit that adds test declarations — until the artifact says `gate: pass`. The decision is the harness's, made from an artifact, not the review model's reading of its own exit code (where "the pipeline degenerated" used to be read as "clean").

- **Arming:** the hook acts only in a tree that has `tasks/<slug>/` for the current task. The task is identified by a marker file in the git directory of the tree (written by `sk-task-marker` at `start-task`, removed at archive time), with the branch and directory names as fallback. An ad-hoc test edit on a branch with no task is not subject to the gate. Weak spot, stated plainly: deleting the task directory disarms it. A second way to disarm, on purpose: a project may list worktree directories in `review_gate.exempt_worktree_dirs` of `.claude/solo-kanban/config.json` (read from the main tree only); a linked worktree directly inside such a directory is not armed unless it carries a confirmed task marker. Intended for pipelines without `/deep-review`; list only directories your tooling owns.
- **Fail-closed:** an armed task with a missing, unreadable, corrupt, foreign, or out-of-contract verdict is denied.
- **Test files** are recognized by name (`*_test.go`, `test_*.py`, `*_test.py`, `*.test.ts[x]`, `*.test.js[x]`, `*.spec.ts[x]`, `*.spec.js[x]`, `*_test.sh`). An edit to an existing test that adds no declarations (an import fixed after a move) is allowed.
- **Residual gap:** an editor hook does not see a file written by a shell command (`sed -i`, a heredoc). The hook has a `--staged` mode that judges the git index and can be called from a pre-commit hook; the pre-commit installed by `sk-install-git-hooks` runs it on every commit, together with `guard-main-branch.py --staged`. Both read the project config from git, not from disk, so an uncommitted `config.json` does not weaken the commit check. See `agent-policies.md` § Enforcement Hierarchy.

A sibling hook (`guard-main-branch.py`) refuses code edits on the integration branch except the planning directory, the task archive, the extra paths from the `main_branch_extra_paths` option, and `main_branch.extra_dirs` / `main_branch.extra_files` (exact files) of `.claude/solo-kanban/config.json`.

### When Review Is Skipped

Where a cell brackets `deep-review` and the task writes no tests, a skip is allowed and is recorded with a reason in `Spec.md` § Deep Review or `tasks.md`, so future readers see a deliberate choice rather than an omission. Discretionary reasons to run it anyway: a diff above about 200 changed lines, combined `C` and `X` signals, a novel pattern, or a reasoned doubt of the author.

### Anti-Pattern: Self-Audit As Substitute

A self-review by the implementer at the end of `implement` is useful — it catches incidental green paths, missing edges, and dead code — but it is *additive*, not *substitutive*. The same mind that wrote the code cannot reliably challenge the assumption it stands on.

## Closure Model

Closure records are written on the **task branch**, not directly on the integration branch.

```text
claim:  start-task     -> NEXT.md WIP line, committed on the integration branch (the only direct write)
close:  finalize       -> DONE.md closure line, NEXT.md, ROADMAP.md, catalog changes, archive move,
                          all on the task branch
        finalize       -> sync the task branch with the integration branch as its last step
merge:  merge-to-main  -> mechanical: merge, push, delete the branch; writes no planning files
```

Why: with worktrees, several tasks are in flight at once. Planning edits made during a task belong to that task and arrive in the integration branch with its merge, where they can be reviewed and reverted together. The claim is the exception because other sessions must see that the WIP slot is taken before the branch merges.

Because `merge-to-main` only moves commits, a cheaper model or a script can run it. Judgment — what goes into `DONE.md`, which follow-ups to open — stays in `finalize`.

The closure line has a fixed form (`closes: <slugs> — epic: <epic> — <outcome>`; see `artifact-contract.md`), and `sk-closure check` verifies it on commit and in the merge pre-flight. For parallel closures there is an optional merge driver for `DONE.md` (`sk-done-merge-driver`, registered per clone, see `templates/git/done.gitattributes`) that merges opposing insertions of closure lines and leaves every other conflict to a human.

**Invariant worth checking by script:** a slug that appears in the closure journal (current file plus archives) must have its workspace in `tasks/archive/<slug>/`, not in `tasks/<slug>/`. A violation means closure skipped the archive move.

## Record = Action

Every planning record must lead to something. "Look at", "keep an eye on", "monitor" is not a record but a step inside one: a measurement after which nothing changes costs the time to take it and the space in a file read at every task start.

A record that waits on a measurement, an observation window, or a verification (a `⏰` line in `NEXT.md`, a pending-registry item, a verify task, a spike in the backlog) carries four things:

| What | Question | Example |
|---|---|---|
| **Why** | which decision waits on this | "whether to keep the fast path" |
| **Criterion** | what is measured, and where the threshold is | `count(errors) over 14 days`, `0` vs `> 0` |
| **Fork** | `<outcome> ⟹ <action>` for **every** outcome | `0 ⟹ remove the entry`; `> 0 ⟹ file bug EXPORT-ERRORS` |
| **Executor** | who or what picks it up, on which trigger | a date, a release, the weekly review — not "remember" |

The action is concrete: remove the entry, file a slug in the queue or the catalog, roll back, flip a flag, write a decision. "Look into it" and "discuss" are not actions. **Test for emptiness:** if every outcome answers "do nothing", the record is not created. "Extend the observation" is a legitimate branch only with a new date and a reason why the current data is not enough.

`sk-check-record-action` checks the form on commit (`--staged`): a new or touched `⏰` item in `NEXT.md` (and an item of the optional pending file `PENDING.md`) without an arrow `⟹` (or `=>`) blocks the commit. It checks the form, not the meaning — "⟹ look into it" passes, which is why the table above stays in force. Without a flag it judges all records on disk.

## Queue Policy

`NEXT.md` holds the Queue and WIP. **Selection and replenishment rules live in this section only**; skills (`start-task`, `finalize`, the periodic review) refer to it and keep no rules of their own. A rule that changed is changed here; a copy elsewhere is a defect.

### Severity Ladder

Close the most critical first. Within a level the order of categories is **bugs → tech debt → backlog**. The first rung with an eligible candidate is the source of the next task.

| # | Rung | Registry |
|---|---|---|
| 1 | Bug `S1` | `entries/bugs/` |
| 2 | Tech debt `P1` | `entries/tech-debt/`, tag `[P1]` |
| 3 | Backlog `Critical` | `entries/backlog/` |
| 4 | Bug `S2` | `entries/bugs/` |
| 5 | Tech debt `P2` | `entries/tech-debt/` |
| 6 | Backlog `High` | `entries/backlog/` |
| 7 | Bug `S3` | `entries/bugs/` |
| 8 | Tech debt `P3` | `entries/tech-debt/` |
| 9 | Backlog `Medium` | `entries/backlog/` |
| 10 | Tech debt `P4` | `entries/tech-debt/` |
| 11 | Backlog `Low` | `entries/backlog/` |
| 12 | Tech debt `P5` (icebox) | `entries/tech-debt/` |

- The level is the first bracket tag of the entry header. Work with no catalog entry (a roadmap item, an epic story) is not queued: first an entry with a level is filed, then it travels the ladder like the rest.
- **Within a rung:** the oldest by `Created` first; entries without a date after the dated ones, in `sk-plan list` order (by slug). A project may add a tie-breaker (a priority stream); write it here.
- A level changes by promoting or demoting the entry in the catalog (a recurrence raises it one rung), not by a decision at selection time. `sk-plan list --kind bugs --live --tag S2` selects a rung.

### Eligibility

Skip a candidate (and name it with the reason in the report) when:

1. **Not executable now:** `Status` is not `open`; it waits on an event or date; its `Trigger:` has not fired; it waits on the owner's hands or decision; `sk-plan blockers <SLUG>` lists open blockers. A `Trigger:` is lifted if and only if its value opens with the word `ready`; whoever sees the condition met sets it to `ready`.
2. **Frozen:** the project froze the direction (a decision of record). Severe findings (`S1`, `P1`) are taken regardless.
3. **Already done or withdrawn:** a closure line in the journal (read through `sk-planning-source closures grep`, which covers `DONE.md` **and** the archives) or a withdrawal in `DECISIONS.md`; or it is held by WIP or by another worktree (`git worktree list`).

### Slicing The Top Of The Ladder

A live `P1` or `Critical` entry estimated above one day, or with no estimate, is not taken whole: first it is cut into slices of at most one day, each with its own `Parent`, files, and `Verify` command. The slices go to the Queue; the parent stays in the catalog. A slice that cannot name a file and a command is not a slice — so the cut also tests the estimate.

### Taking The Next Task

One algorithm for a full and an empty queue:

1. Take the highest rung that has an eligible candidate in the catalog.
2. If the Queue has an eligible entry of that rung, take the first one.
3. Otherwise take the candidate straight from the catalog, and replenish the Queue.

The Queue is a cache of the top of the ladder, not a separate priority: a Queue entry below the rung found waits. A batch of N tasks is the same algorithm N times, each taken one counting as already removed. **A direct instruction of the owner** ("take X", "put it next") goes outside the ladder and ahead of it; the claim note says that it was an instruction and which rung it bypassed.

### Replenishing The Queue

- **Threshold:** fewer than 3 live Queue entries ⟹ replenish.
- **Ceiling:** Queue plus WIP is at most **7**.
- **With what:** eligible candidates from the top of the ladder, up to the ceiling.
- **Revision:** at every replenishment, remove Queue entries that became ineligible or sit below an available rung (they stay in the catalog).
- The replenishment note names the rung of each added entry and the rejected candidates with reasons.

### WIP

The WIP limit is a number in the Flow Rules of `NEXT.md` (default 2: one primary task and one urgent fix; 3 is a common ceiling with one worktree and one session per task). It is changed only there. More parallel work than you can review creates stale context and ambiguous ownership.

## Owner Inbox

What waits for the **owner's** hands (not an agent's) is a view over marker lines, not a separate file; the format and lifecycle are in `artifact-contract.md` § Owner Inbox. Two rules of the pipeline:

- `start-task` reads the inbox **before** choosing from the Queue: an unblocked owner action outranks Queue position 1, because it blocks someone's downstream work.
- More than **5** unblocked items ⟹ **no new roadmap pulls** until the inbox is back to 5 or fewer. `Waiting-on:` items are alive but not counted as unblocked.

## Truth Sources

| Question | Primary source | Fallback |
|---|---|---|
| What does the code do now? | the repository: search and read the files | grep, file reads |
| Why was it built this way? | `DECISIONS.md` and archives, `DONE.md`, `git log` of the file, project memory if available | grep |
| What is the task's state? | `tasks/<slug>/tasks.md` | `NEXT.md` WIP |
| Was this slug closed? | the closure journal, current file plus archives (`sk-planning-source closures grep`) | `git log` of the planning dir |
| What rules apply? | the project's `AGENTS.md` / `CLAUDE.md` | this plugin's docs |

If sources disagree about the current state: running reality > the code on the integration branch > the code in a worktree > documentation > memory.

## Definition Of Done

A task is done when:

1. Success criteria in `requirements.md` are satisfied or explicitly descoped.
2. Spec decisions are implemented, or deviations are recorded.
3. Every `assumed` design premise is resolved, or carried as a risk in `Open Questions` or `Rollout / Rollback`.
4. The review verdict is `pass` (when `deep-review` ran).
5. Tests and the project's gate command pass, or skipped checks have a concrete reason.
6. Documentation is updated when behavior, contracts, or process changed.
7. Follow-ups are filed in the catalog (`entries/bugs/`, `entries/tech-debt/`, `entries/backlog/`).
8. The task workspace is archived (not applicable to sub-lightweight changes without a workspace).
9. `DONE.md` has a closure line and `NEXT.md` no longer lists the task, on the task branch.

`finalize` should deduplicate expensive checks when docs and closure phases run together. Rebuilding a search index over docs belongs after the merge, on the integration branch, so that it indexes what actually landed.

## Stop Conditions

Stop and ask for direction when:

- requirements are ambiguous enough to change the solution;
- a task above two days is not sliced;
- a quality gate fails twice in a row — diagnose instead of retrying;
- a security, data, or API contract change was not in scope;
- merge conflicts with the integration branch cannot be resolved safely;
- a required tool is unavailable after one reasonable fallback.

Stop conditions describe when the **agent** waits for the owner. When the **owner** has to act, the item goes to the owner inbox.
