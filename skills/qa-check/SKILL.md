---
name: qa-check
description: "Read-only Definition of Done check of the current task branch: reports pass/warn/fail/skipped per item without changing any state. Use before /solo-kanban:finalize or merge, or as a quick mid-task health check."
argument-hint: "[--strict] [--json] [--scope=quality|process|quick]"
allowed-tools: Bash(${CLAUDE_PLUGIN_ROOT}/bin/sk-addon:*)
---

# qa-check - Definition of Done verification (read-only)

**Role:** QA gatekeeper. **Input:** the working state of the current branch (uncommitted changes plus commits since `${user_config.integration_branch}`). **Output:** one verdict per DoD item. **Arguments:** `$ARGUMENTS`.

## Project add-on

!`"${CLAUDE_PLUGIN_ROOT}/bin/sk-addon" qa-check`

Steps in the project add-on extend this skill; where the add-on names a step, apply it at that step. If the line above is a literal command, shell execution is disabled: tell the user that the project add-on was not loaded.

This skill **verifies state; it creates none**. It never edits files, commits, stages, closes planning entries or writes markers. Running the project's own build/test/lint commands is allowed (they are the evidence), but nothing else is mutated. It does not replace `/solo-kanban:testing` (which produces the evidence by running the full gate and review); it reads what is true now.

## Modes

| Flag | Behaviour |
|---|---|
| (default) | All checks, report only, never blocks |
| `--strict` | Stop at the first WARN or FAIL and report it as blocking (for pre-finalize / pre-merge) |
| `--json` | Emit the report as JSON (shape below) instead of markdown |
| `--scope=quality` | Checks 1-5 only (build, tests, code hygiene) |
| `--scope=process` | Checks 6-9 only (commits, planning, debt, verdict) |
| `--scope=quick` | Checks 1, 2, 5 only: fast mid-task health check without the full test suite |

## Honesty rules (read first)

- A check is **PASS** only on evidence you produced in this run: a command exit code, or a file you opened. Remembering that it "was green earlier" is not evidence.
- Distinguish **FAIL** ("the check ran and did not pass") from **SKIPPED** ("the check did not run or does not apply") and say why. Never fold "did not run" into PASS.
- The scope of each check is derived from the **diff**, not from the task type.
- A report is a point-in-time snapshot. If files changed since the run, re-run.

## Context loading

1. Task slug: parse the branch name; if a marker exists it is the git-dir file written by `sk-task-marker`. Read `${user_config.planning_dir}/NEXT.md` only if checks 7-8 need it.
2. State: `git diff ${user_config.integration_branch} --stat`, `git diff ${user_config.integration_branch} --name-only`, `git log --oneline ${user_config.integration_branch}..HEAD`, `git status --short`.
3. DoD source of truth: the project's workflow document (e.g. `WORKFLOW.md`, `AGENTS.md` or `CLAUDE.md`, "Definition of Done" section). If the project defines more items than the nine below, run those too; if it defines fewer, mark the extras SKIPPED with the reason.
4. The project's gate commands (build, type-check, lint, test) are documented in `AGENTS.md` / `CLAUDE.md` / `Makefile`. Do not guess them; if they cannot be found, report the affected checks as SKIPPED ("command not documented") and say so.

## The nine checks

Each emits **PASS / WARN / FAIL / SKIPPED** plus a one-line reason.

1. **Static analysis / compile** - run the project's static-check command (vet, compile, `tsc --noEmit`, equivalent) when source files of that language changed. PASS on exit 0; FAIL otherwise with the first 3 lines of output. SKIPPED when no matching files changed.
2. **Type check / lint** - run the project's type-check and lint commands when typed source changed. Same grading.
3. **Build** - run the project's build command when buildable sources changed. Run it only if check 2 passed; otherwise SKIPPED ("blocked by check 2").
4. **Tests** - run the tests of the affected packages/modules (derive them from the diff paths). PASS: all pass. FAIL: any failure. WARN: tests timed out or were partly skipped; say which.
5. **Ignored-error / unsafe-pattern scan** - apply the project's own lint rule for swallowed errors or other banned patterns to added lines only (`git diff ${user_config.integration_branch}`, lines starting with `+`). Use the project's allowlist and suppression form if it has one; do not invent a pattern. SKIPPED when the project defines none.
6. **Conventional commits** - every subject in `git log ${user_config.integration_branch}..HEAD` matches `^(feat|fix|docs|perf|refactor|test|chore|style|build|ci|revert)(\(.+\))?: .+`. FAIL lists the offending commits. If the project documents a different commit convention, use that.
7. **Planning files** - for the active slug: is it in the WIP section of `NEXT.md`, or does a closure line exist in the closure journal (`DONE.md` and its archives)? Search with `sk-closure closed | grep -x <SLUG>` (it reads the whole window, including archives) rather than grepping `DONE.md` alone: a task closed last month lives in an archive. PASS: either is true. WARN: neither (task not started cleanly or finalize incomplete). Informational: a task still in progress legitimately has no closure line.
8. **Tech debt captured** - did the branch add debt or bug entries (`git diff ${user_config.integration_branch} --name-only` under `${user_config.planning_dir}/entries/tech-debt/` or `entries/bugs/`), or does `${user_config.tasks_dir}/<slug>/review-findings.md` exist? Use `sk-plan validate` to confirm the catalog is intact before trusting an empty answer. PASS: either present. WARN: neither - confirm that no debt was discovered; usually something was.
9. **Review verdict** - if the diff adds or changes test files or the task type requires review (see the Step Matrix in the workflow document), `${user_config.tasks_dir}/<slug>/review-verdict.json` must exist with `gate: pass`. Read it; do not infer it. FAIL when the verdict is missing or `gate` is not `pass` while tests were written. SKIPPED when the matrix does not require review for this task type/size. (The plugin's review-gate hook enforces this when creating test files; this check catches branches that predate it or bypassed it.)

## Report format

Markdown, one line per check, then a status line and reasoning for every non-PASS:

```
-- Definition of Done: <slug> --
  PASS     1 static analysis (clean)
  PASS     2 type-check / lint
  SKIPPED  3 build (blocked by check 2)
  PASS     4 tests (87 passed, affected packages)
  PASS     5 banned-pattern scan
  PASS     6 commits (3, all valid)
  WARN     7 planning (in WIP, no closure line yet)
  WARN     8 tech debt (0 new entries - confirm intentional)
  PASS     9 review verdict (gate: pass)
-- Status: WARN - 5 passed, 2 warnings, 0 failures, 2 skipped --
Reasoning:
  7: task is still active; expected before /solo-kanban:finalize
```

`--json` shape:

```json
{"task": "<slug>", "timestamp": "<UTC ISO>",
 "summary": {"status": "pass|warn|fail", "total": 9, "passed": 0, "warned": 0, "failed": 0, "skipped": 0},
 "checks": [{"id": 1, "name": "static analysis", "status": "pass", "details": "clean"}]}
```

Overall status: `fail` if any FAIL, else `warn` if any WARN, else `pass`. SKIPPED does not lower it but is always listed.

## Exit semantics

Default mode is informational: report, then continue. In `--strict` mode state clearly that the result is **blocking** if any WARN or FAIL exists, and stop checking at the first one. If the skill itself cannot run (no git repository, unreadable catalog), say "could not run" explicitly. That is a fourth outcome, not a PASS.

## When to run

| When | Invocation |
|---|---|
| Mid-task health check | `--scope=quick` |
| After `/solo-kanban:testing` | default: verify it produced the expected artifacts |
| Before `/solo-kanban:finalize` and `/solo-kanban:merge-to-main` | `--strict` |
| Wiring into a CI or pre-commit step of the project | `--strict --json --scope=quality` |

## Anti-patterns

1. Do not use it to replace `/solo-kanban:testing`: this reads state, testing creates it.
2. Do not commit on an unexplained WARN: a WARN means "verify it is intentional".
3. Do not run it in a tight loop; it is a checkpoint.
4. Do not trust a stale result after further edits: re-run.
5. Do not "fix" anything from inside this skill. Report, then let the user or the proper skill act.

## Done when

- every check either ran with an observed exit code or is marked SKIPPED with a reason
- the working tree, index, branch and planning files are unchanged by the run
- the report separates "did not pass" from "did not run"
- scope was derived from the diff
