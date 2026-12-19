---
name: plan-task
description: "Create the implementation plan tasks.md (phases, numbered steps, a verify command per step, waves) from Spec.md or requirements.md, with an adversarial review of the plan for risky tasks. Mandatory before implement on Standard and Full tier tasks."
argument-hint: "<task-slug> [--parallel] [--review-plan]"
allowed-tools: Bash(${CLAUDE_PLUGIN_ROOT}/bin/sk-addon:*)
---

Placeholders in files under `references/`: `<integration_branch>` = `${user_config.integration_branch}`, `<tasks_dir>` = `${user_config.tasks_dir}`.

# plan-task

Role: lead developer. Input: `${user_config.tasks_dir}/<slug>/Spec.md` (main input when present) or `requirements.md`. Output: `${user_config.tasks_dir}/<slug>/tasks.md`.

## Project add-on

!`"${CLAUDE_PLUGIN_ROOT}/bin/sk-addon" plan-task`

Steps in the project add-on extend this skill; where the add-on names a step, apply it at that step. If the line above is a literal command, shell execution is disabled: tell the user that the project add-on was not loaded.

Arguments: `$ARGUMENTS` is a task slug or task folder. If empty, take the slug from the WIP section of `${user_config.planning_dir}/NEXT.md`. Flags: `--parallel` (scaffold concurrent worktrees, see [references/parallel-and-plan-review.md](references/parallel-and-plan-review.md)), `--review-plan` (force the adversarial review in Step 3).

Pipeline: `start-task` -> `research` -> `spec` -> **`plan-task`** -> `implement`. To refine an existing plan after a new constraint, use `/solo-kanban:plan-improve`, not a reset.

Honesty rules: a plan is a claim about the repository. Verify every file, symbol, and command you name by opening or running it; label facts, inferences, and hypotheses; findings from a reviewing subagent are claims you verify yourself.

## Preconditions

1. **Branch guard.** `git branch --show-current` must not be `${user_config.integration_branch}`. If it is, STOP: "Work on the integration branch is forbidden. Run `/solo-kanban:start-task` to create a task branch."
2. `${user_config.tasks_dir}/<slug>/requirements.md` must exist. If not, tell the user to run `/solo-kanban:start-task` first.
3. Read `Spec.md` if it exists (main input), `research.md` if it exists, and the project's `AGENTS.md`/`CLAUDE.md` for the gate, test, and lint commands. Read architecture rules; load area-specific rules only when the task touches that area.
4. Quick discovery: search current code for the module and constraints (repo truth), then history (project memory if available, decisions log, similar archived tasks in `${user_config.tasks_dir}/archive/`). If `start-task` or `spec` already gathered this in the same session, do not repeat it.

## Step 1: Scope scan

Find **what is touched**, without reading the whole code base: grep for keywords from the requirements, glob the module paths. The result is a list of files to change (usually 5-15).

- More than 20 files: warn the user that the task is large and recommend `/solo-kanban:spec` (or slicing) before planning.
- **Parallelism check.** If the change spans layers or languages (for example data model and client types), note wave candidates: independent files can run in parallel in one phase; consumers of a new interface run strictly after the producer. If every step depends on the previous one, skip wave markup.

## Step 2: Write `tasks.md`

Create it from `${CLAUDE_PLUGIN_ROOT}/templates/task/tasks.md`. Required sections: frontmatter, Touched Files, Phase N, numbered checklist steps, per-phase verification, Definition of Done.

Inline metadata (HTML comments, invisible when rendered):

- `<!-- verify: <cmd> -->` is **mandatory on every step**: a command that finishes in under 60 seconds and shows the step is done.
- `<!-- depends: 1.1, 1.2 -->` is optional; no `depends` means an independent step.
- Combine with a pipe: `<!-- depends: 1.1 | verify: <cmd> -->`.
- `> **Wave N**` blockquote marker before each group of steps that can run together.

Step rules:

- **Concrete**: "add field `status` to type `Order`", not "update the model". One step is one change; do not mix layers in a step.
- **Order**: data model -> storage -> service -> handler/API -> client types -> client components. Consumers after producers.
- **At most 3 phases and at most 10 steps.** More means the task needs `/solo-kanban:spec` or slicing (slice rule: more than 2 days gets cut into vertical slices, each with its own plan).
- **Numbering** `<phase>.<step>` (1.1, 1.2, 2.1) so `depends` can refer to it.
- A step that cannot be verified by a command or by reading a file is rewritten. "Do it well" is not a step.

Wave rules: Wave 1 is steps with no in-phase dependencies (models, types, interfaces); Wave 2 depends on Wave 1 (storage, hooks); Wave 3 depends on Wave 2 (services, handlers, components). Two steps that modify the same file never share a wave. Linear plans need no waves.

Verify commands: use the project's own build, type-check, lint, or targeted test commands from `AGENTS.md`/`CLAUDE.md` (for example "the project's type-check command on the changed package"). A test command is allowed only if that test already exists.

### Where tests are written

A step is proven by its own `verify:` command. **Test files are written in `/solo-kanban:write-tests`, after `deep-review`.** Do not mark steps "test first": the review gate hook rejects creating a test file (a new file, or an edit adding test declarations) until `${user_config.tasks_dir}/<slug>/review-verdict.json` has `gate: pass`, and that verdict is produced by `deep-review`, which runs after `implement`. Editing an existing test without adding declarations (for example syncing an import during `implement`) is allowed. If the task will write tests, its path must include `deep-review`; if `requirements.md` says otherwise, fix the tier (Full path) before planning.

## Step 3: Adversarial review of the plan (before `implement`)

Why: the later gates check consistency and are blind to a wrong premise. Review will confirm that code matches the plan, tests that code does what it claims, and testing will be green. A wrong plan yields a coherent implementation of the wrong thing. Catching it here costs no code.

**Mandatory** if any applies: API or wire contract change; schema or data migration; auth, security, or permissions; cross-service or cross-package integration; 5 or more steps; 2 or more services in the plan. Skip for small tasks (the step costs real time and money). `--review-plan` forces it.

Mechanics: one read-only reviewer (a subagent without Edit/Write tools, so it cannot mutate the shared tree; if your environment has no such agent type, instruct it read-only and review `git status` afterwards). Input: `tasks.md`, `Spec.md` (or `requirements.md`), and the repository path. It must read the code, not reason from common sense.

The reviewer's task is **not** "what could be better" but **"on which premise will this plan collapse"**. Asking for a better plan yields polite step reshuffles; asking where the plan lies about reality yields findings. Objections are the yield, not alternatives. What the reviewer must check against the repository:

| Axis | Question |
|---|---|
| Plan already executed | Check **first**: checkboxes, `git log` for the named files, closure journal (`sk-planning-source closures grep "<subject>"`). Reviewing an executed plan yields counterfactual objections |
| Step premise | Does the named file, symbol, or package exist, with the shape the plan assumes? |
| Module boundaries | Will the "pure move" really build? Measure coupling in both directions |
| Vacuous step | Is the step already satisfied in the current state (it would be counted for nothing)? |
| Donor | Does the plan write from scratch what a working pattern in the repository already does? |
| Order | Does step N need something step N-1 does not produce? |
| Rollback | What happens on partial failure in the middle of the plan? |

An independent engine or model family gives stronger independence than another instance of the same model; use that for tasks where an error is expensive.

Handling the result (you verify, the reviewer only claims):

- Objection **confirmed in code**: fix `tasks.md` now, before `implement`.
- Objection **disputed**: record it in `tasks.md` as an explicit risk, with what becomes false if the premise is false.
- **No objections**: demand a "could not check" block. An empty report is indistinguishable from "did not look". Zero objections at 5 or more steps is a sign the reviewer did not engage, not that the plan is right.

## Step 4: Report

```
# Plan - <slug>

## tasks.md created
- Phases: N / Steps: N / Waves: N (max parallelism: M)
- Touched files: N
- Similar tasks: <list or "not found">

## Adversarial plan review
- Ran: yes / no (<reason: Step 3 condition / small task>)
- Objections confirmed in code: N - <what was changed in tasks.md>
- Recorded as risk: N
- Could not check: <axes left outside the review; never empty>

## Pipeline
start-task -> [research] -> [spec] -> plan-task (done) -> implement -> [deep-review] -> write-tests -> testing -> finalize -> merge-to-main

## Next
-> /solo-kanban:implement <slug>   (or --wave when waves >= 2)
```

## Done when (observable)

- The plan has steps, each with a check that shows completion; no step is unverifiable.
- Dependencies are named; only independent steps are declared parallel.
- Estimated size is matched to the slice rule: more than 2 days leads to slicing, not optimism.
- With `--parallel`, the constraint checks ran before any worktree was created.
- If the task writes tests, the plan's path includes `deep-review`.
