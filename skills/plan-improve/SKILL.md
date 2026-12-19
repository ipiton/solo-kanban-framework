---
name: plan-improve
description: "Refine an existing tasks.md after a new constraint, feedback, or finding, using a targeted diff with user approval instead of a rewrite. Use when the plan already exists and something changed; not for tiny edits or a changed spec."
argument-hint: "[<task-slug>] [<new constraint or finding>]"
allowed-tools: Bash(${CLAUDE_PLUGIN_ROOT}/bin/sk-addon:*)
---

# plan-improve

Role: plan refiner. Input: the existing `${user_config.tasks_dir}/<slug>/tasks.md` plus a new constraint, feedback, or context shift. Output: an updated `tasks.md` produced by a **targeted diff**, never a full rewrite.

## Project add-on

!`"${CLAUDE_PLUGIN_ROOT}/bin/sk-addon" plan-improve`

Steps in the project add-on extend this skill; where the add-on names a step, apply it at that step. If the line above is a literal command, shell execution is disabled: tell the user that the project add-on was not loaded.

`$ARGUMENTS`: optional slug and a description of the trigger. If empty, take the slug from the current branch or from the WIP section of `${user_config.planning_dir}/NEXT.md`, and ask the user what triggered the refinement.

Honesty rules: label each statement in the proposal as fact (verified in code or docs), inference, or hypothesis. Verify any file or symbol you cite before proposing a step that depends on it.

## When to use

Use it when: `spec` revealed a constraint after `plan-task` ran; recent feedback contradicts an assumption in `tasks.md`; a related backlog entry created a cross-task dependency; the user added an acceptance criterion mid-task; an existing pattern was discovered that changes the plan's structure.

Do **not** use it when: the change is small (edit `tasks.md` directly); `research` findings were invalidated (re-run `research` -> `spec` -> `plan-task`); no plan exists yet (`/solo-kanban:plan-task`); the spec fundamentally changed (re-run `/solo-kanban:spec` first, then align the plan); or 80% or more of the steps would change (that is a reset in disguise: re-plan from the earlier step).

## Context loading

1. Find the slug, then read `tasks.md` (the plan to refine), `Spec.md`, `requirements.md`, and `research.md` if present.
2. Capture the trigger from `$ARGUMENTS`, else ask: "What new constraint or finding triggers plan refinement?"
3. Scan recent context: `git log --oneline -- ${user_config.tasks_dir}/<slug>/`, recent decisions in `${user_config.planning_dir}/DECISIONS.md`, recently added backlog entries (`git log --name-only -5 -- ${user_config.planning_dir}/entries/backlog/`), and project memory if available.

## Step 1: Trigger analysis

Classify the trigger: constraint added (user input or spec resolution), assumption invalidated (feedback or incident), cross-task dependency (backlog entry), acceptance criterion (spec update), or pattern discovery (existing donor pattern). Report type, source, and impact: scope-affecting, step-reordering, step-adding, or step-removing.

## Step 2: Affected steps

Re-read `tasks.md` through the trigger. Mark each step: MUST CHANGE (direct contradiction), MAY ADJUST (depends on a changed step), or NO CHANGE (independent).

## Step 3: Propose a diff (not a rewrite)

Preserve: completed steps (`[x]`, never changed retroactively), the phase structure unless the trigger restructures it, and wave parallelism unless a dependency changed. Notation:

| Type | Notation |
|---|---|
| Add | `+ N.X NEW: ...` |
| Remove | `- N.X REMOVED: <reason>` |
| Modify | `~ N.X <old> -> <new>` |
| Reorder | `^v N.X -> M.Y` with the dependency note |
| Split | `N.X -> N.Xa + N.Xb` when a step is too big |
| Merge | `N.X + N.Y -> N.X` when redundant |

Output: affected phase, the numbered diff lines, the rationale for each (tie it to the trigger), and a "Preserved (no change)" list. Every new or modified step keeps a `<!-- verify: ... -->` command.

## Step 4: User approval (mandatory)

Show the proposal and ask: apply all (`yes`), apply some (`yes-partial` with the numbers), discard (`no`), or counter-propose (`modify`). **Never apply a diff without explicit confirmation.**

## Step 5: Apply

1. Edit `tasks.md` with targeted edits (not a full overwrite; keep formatting and done-state).
2. Append to a `## Plan Evolution` section at the bottom: `### <ISO date> - plan-improve`, the trigger (type and source), the applied diff lines, and 2-3 sentences of rationale.
3. Check integrity: every `[x]` item still present, phase structure intact, numbering consistent, `depends` references still resolve.

Report: diff items applied N/M, new step count (was L), completed steps preserved P, change-log entry added, file path.

## Step 6: Re-validate

Phase coherence (each phase keeps a meaningful boundary); wave parallelism (independent steps grouped, dependent ones serialized, no two steps in a wave editing the same file); acceptance criteria still tied to specific steps; step granularity (not over a day, not under 15 minutes). If any check fails, flag it for the user; do not auto-fix.

## Step 7: Next action

- Before `implement`: go to `/solo-kanban:implement` with the updated plan.
- During `implement`: continue with the new steps.
- After a phase of a multi-phase task: start the next phase (or the reordered one).

If the refinement adds a security, contract, or migration concern that raises the task's required path (see the Risk line in `requirements.md`), update the path and add the now-mandatory steps (for example `deep-review`) before continuing.

## Anti-patterns

1. Overuse for tiny edits: just edit the file.
2. Reset in disguise: 80% or more of steps changing means re-run the earlier steps.
3. Applying a diff without approval.
4. Editing completed (`[x]`) steps retroactively.

If the trigger belongs to a recurring class (for example "always check the existing middleware before adding logic"), record it as a decision or a project memory note so later plans benefit.
