---
name: implement
description: Implement a task step by step from tasks.md and Spec.md with per-step verification, deviation rules and a quality gate. Use after /solo-kanban:plan-task when the plan exists and code must be written.
argument-hint: "<task-slug> [--continue | --full | --wave]"
allowed-tools: Bash(${CLAUDE_PLUGIN_ROOT}/bin/sk-addon:*)
---

# Implement

Role: senior developer. Input: `${user_config.tasks_dir}/<slug>/tasks.md` (from `/solo-kanban:plan-task`), `Spec.md` (from `/solo-kanban:spec`), `requirements.md`. Output: working code on the task branch plus `tasks.md` with progress marks.

## Project add-on

!`"${CLAUDE_PLUGIN_ROOT}/bin/sk-addon" implement`

Steps in the project add-on extend this skill; where the add-on names a step, apply it at that step. If the line above is a literal command, shell execution is disabled: tell the user that the project add-on was not loaded.

Arguments (`$ARGUMENTS`): task slug, a specific phase or step, or empty (auto-detect from work in progress).
- default: one step, then stop and ask "continue?"
- `--continue`: run to the end of the current phase without pausing
- `--full`: run all remaining steps of all phases; stop only on a failure
- `--wave`: run independent steps in parallel via subagents (needs wave markup in `tasks.md`); combines with `--continue` / `--full`

## 0. Branch guard (mandatory)

Run `git branch --show-current`. If it is `${user_config.integration_branch}`, STOP and tell the user: work on the integration branch is forbidden, run `/solo-kanban:start-task` to create a task branch. Never bypass the main-branch hook; it blocks edits on the integration branch except planning-only paths.

## 1. Load context

1. Read ALL task documents in `${user_config.tasks_dir}/<slug>/`: `requirements.md` (why), `tasks.md` (plan, required), `Spec.md` (contracts). If `tasks.md` is missing, tell the user to run `/solo-kanban:plan-task` first and stop.
2. Read the project's coding rules (AGENTS.md, CLAUDE.md, contributing or architecture docs) relevant to the files you will touch.
3. Discovery, current state first: open the code you will change (Read, Grep, Glob). Then look for history and rationale: search project memory if available (memory MCP, notes, past task archive under `${user_config.tasks_dir}/archive/`), else grep. For external libraries use the library documentation tool if one is available; do not rely on recollection of API signatures.
4. If the context was already gathered earlier in this session (for example during plan-task), do not reload it.

## 2. Plan assessment

Parse `tasks.md`: current phase, next unchecked item (`- [ ]`), dependencies and blockers. If `$ARGUMENTS` names a step, use it. Report:

```
Implementation Plan
- Phase: N/M - <name>
- Next step: <description>
- Dependencies: met / blocked by X
- Estimated scope: N files, ~N lines
```

If blocked, report the blocker and a proposed resolution.

## 3. Wave detection (only with `--wave`)

Read the inline metadata of each step: `<!-- depends: N.M, N.K -->` and `<!-- verify: <command> -->`, plus `> **Wave N**` markers. Steps without `depends` are wave 1; steps depending on wave-1 steps are wave 2; and so on. Validate: no cycles, all referenced step ids exist, and two steps that modify the same file never share a wave (run them sequentially). If there is no wave markup, say so and fall back to sequential mode. Report the wave plan (which steps per wave, file conflicts).

## 4. Pre-implementation check

Before writing any code: read every file you will modify, check whether another task touches the same files, check that `Spec.md` defines the interface clearly. If something is unclear, ask the user; do not guess implementation details.

## 5. Implementation loop (per step)

Rules: follow existing patterns and style of the file; minimal diff, only what the step needs; no premature abstraction (three similar lines beat a helper; a new interface needs two implementations or a real test double); no stubs, TODO or FIXME (every step ships working; no skeletons for functionality not needed now).

1. Write the code for the step.
2. Run the step's `verify:` command from its inline metadata; it is the completion oracle for the step. A step is marked done only after verify passed.
3. Self-review: re-read what you wrote against the project rules.
4. Fix violations immediately.
5. Mark the step in `tasks.md`: `- [x] **1.1** Description <!-- verify: ... -->`.

Test files are NOT written in `/implement`. The review-verdict hook blocks creating test files until `${user_config.tasks_dir}/<slug>/review-verdict.json` has `gate: pass`, and that verdict comes from `/solo-kanban:deep-review`, which runs AFTER implement. Tests are written in `/solo-kanban:write-tests`. Editing an existing test without adding new test declarations (fixing an import after a rename) is allowed. If the hook blocks you, do not look for a workaround: leave the test for the later step.

### Wave execution (`--wave`)

For each wave: if it has one step, run it as above. If it has two or more, launch subagents in parallel (max 3 at once; split bigger waves into sub-waves). Each subagent prompt must be self-contained: the step text, the files to read, relevant project rules, relevant contracts from `Spec.md`, the verify command, and the rules (one step = one change, no test files, self-review, no stubs, match style, max 3 verify attempts then describe the problem). Subagent output is a claim: re-run each step's verify command yourself before marking it done. After each wave run the project's build or type-check command; if it fails, STOP and apply the deviation rules before the next wave. Then mark the wave's steps `[x]`.

## 6. Deviation rules

| # | Trigger | Action |
|---|---|---|
| D1 | A bug in existing code blocks the current step (compile error, broken import) | Auto-fix, log it, continue |
| D2 | Missing validation, auth or ownership check | Auto-fix by adding the check, log it |
| D3 | Missing dependency (method, type, package) | Try a minimal implementation; if impossible, STOP |
| D4 | Architectural change needed (new package, migration, interface change) | STOP and tell the user; never change architecture alone |

3-attempt limit: if a step (including verify) fails three times, STOP. Record `**BLOCKED:** <step> - 3 attempts, cause: <description>` and report to the user. No creative hacks.

Log deviations under the step in `tasks.md`:

```markdown
- [x] **1.3** Add status field <!-- verify: <cmd> -->
  - **Deviation D1:** fixed missing import in model file
```

## 7. Quality gate

After a phase, run the project's checks for what changed, as documented in AGENTS.md or CLAUDE.md: static analysis or vet, type-check, lint, build, and the existing tests of the touched modules. Report each check with its real exit status:

```
Quality Gate
- static analysis: pass/fail
- type-check: pass/fail
- lint: pass/fail
- existing tests: pass/fail (N passed, N failed)
```

On failure: fix (max 3 attempts), re-run ONLY the failing check after each attempt. After three failures STOP and report: the exact error, what was tried, a hypothesis for the cause. No brute force, no workarounds. Never mark a step done, or report a check green, without having run it.

## 8. Commit phase progress (mandatory)

After the gate passes, commit that phase so an interrupted session loses nothing. Stage specific files (never `git add .`). Use a conventional commit: `feat:` on `feature/` branches, `fix:` on `bugfix/`, `refactor:` on `refactor/`. Commit after EACH phase, not only at the end.

## 9. Progress, context budget, continue or pause

Update `tasks.md` and report: phase N done M/K, overall X/Y, next step, blockers.

Context budget, evaluated after each phase: under about 50% (up to 5 steps, 15 files read): continue. 50-70% (6-8 steps, 15-25 files): economy mode (do not re-read loaded files, short reports, at most 2 subagents). Over 70% (more than 8 steps, 25 files, or any sign of degradation): finish the current step and STOP; progress lives in the `[x]` marks, tell the user to continue in a new session with `/solo-kanban:implement <slug> --continue`. Print `Context: ~XX% | Steps: N/M | Mode: normal/economy/finish` after each phase.

Pause behaviour: default asks after every step and phase; `--continue` asks only at phase boundaries; `--full` stops only on gate failure or error; `--wave` asks between phases.

## 10. Finish

When all phases are done, print: phases and steps completed, deviations by type, commits made, last quality gate result, and the next step: `/solo-kanban:deep-review` (when the Step Matrix requires it for this type and size) and then `/solo-kanban:write-tests <slug>`.

Session boundary: `/implement` ends here and the review must start in a fresh session. A review run in the context that wrote the code inherits its model of the world and confirms a wrong premise instead of refuting it. State lives in the `tasks.md` marks and the diff, not in the context.

## Record knowledge (only when real)

If you solved a non-trivial problem or made an architectural choice (alternatives weighed), record it: an entry in `${user_config.planning_dir}/DECISIONS.md`, or the project's memory tool if available. Skip when nothing was decided.

## Exit criteria (observable)

- Branch checked before the first edit; work on the integration branch aborted, not rolled back later.
- Each `tasks.md` step marked `[x]` only after its verify command passed.
- Static analysis / type-check run after code changes; no mark without a run.
- Plan deviations are written into `tasks.md`, not left in your head.
