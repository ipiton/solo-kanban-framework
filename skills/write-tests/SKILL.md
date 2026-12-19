---
name: write-tests
description: Write tests for an implemented task from Spec.md and the code, after /solo-kanban:deep-review passed. Use when implementation is done and a review verdict with gate pass exists.
argument-hint: "<task-slug | file/module | scope>"
allowed-tools: Bash(${CLAUDE_PLUGIN_ROOT}/bin/sk-addon:*)
---

# Write tests

Role: test engineer. Input: `${user_config.tasks_dir}/<slug>/Spec.md`, the implemented code, `review-verdict.json`. Output: test files plus a test report. Arguments (`$ARGUMENTS`): task slug, a file or module, or a scope; empty means auto-detect from work in progress.

## Project add-on

!`"${CLAUDE_PLUGIN_ROOT}/bin/sk-addon" write-tests`

Steps in the project add-on extend this skill; where the add-on names a step, apply it at that step. If the line above is a literal command, shell execution is disabled: tell the user that the project add-on was not loaded.

## 0. Review verdict gate (mandatory)

Tests are written only when `${user_config.tasks_dir}/<slug>/review-verdict.json` contains `gate: pass`. This is enforced, not advisory: the review-verdict hook rejects creating a test file or adding new test declarations when the verdict is missing, unreadable, belongs to another task, or is `fix_required` / `blocked`. Editing an existing test without adding declarations (syncing a rename) is allowed; shell-script test gates have no declaration convention, so any write to them is blocked without a verdict.

Exception: with `gate: fix_required`, writing tests is allowed when ALL paths in the artifact's `fix_paths` are test files (a finding about a test file is otherwise unfixable under the gate). `blocked` never unblocks; an artifact without `fix_paths` means the ban stands.

If a write is rejected, do not search for a workaround. Run `/solo-kanban:deep-review`, then record the verdict with the gate:

```bash
sk-review-gate --findings findings.json --slug <slug>
```

On `fix_required` or `blocked`, fix the findings first, then re-run the gate (the artifact is overwritten). Reason for the order: a design defect found after tests exist forces rewriting both the code and the tests written for it. The task slug is resolved by the hook from a marker written by `sk-task-marker`; if the hook cannot find the task, write the marker (see `/solo-kanban:start-task`) rather than bypassing.

## 1. Context

1. Read `Spec.md` (contracts, acceptance criteria), `requirements.md` (success criteria), `tasks.md` (what was implemented), `review-verdict.json`.
2. Read the project's testing conventions (AGENTS.md, CLAUDE.md, contributing docs) and the existing test files next to the code you will cover. Existing tests and live code are the source of truth; search project memory only to supplement.
3. Branch guard: if `git branch --show-current` equals `${user_config.integration_branch}`, STOP and run `/solo-kanban:start-task`.

## 2. Test strategy

Define and report: unit tests (isolated functions, services; happy path, edge cases, error handling), integration tests (request/response contracts from `Spec.md`, auth and ownership checks, error statuses), end-to-end scenarios only if `Spec.md` defines them. Set a coverage target for new code (the project's threshold; if none is documented, aim for at least 80%).

Hard rules ("green checks lie"):
- Every test carries a comment naming the specific bug or regression it catches ("catches situation Y"), not "tests function X". Tautologies (a mock returning what was put into it) are not tests.
- Never change existing assertions or mock data to make a test pass. A red test means a bug in the code or a stale mock (see section 4), not a reason to adjust expectations.
- Mocks reflect what the real system does, not what makes the test pass. Coherent-error risk: code, mock and test generated from one model of reality agree with each other and diverge from the real contract (for example a wrong URL prefix). Check every mock against the real contract (OpenAPI, live handler signature, external API docs), not against the task context.

## 3. Identify targets

Find new or modified files. Primary source: files listed in implemented `tasks.md` steps. Fallback: `git diff ${user_config.integration_branch} --name-only`. Read the live code and existing tests before writing. Skip configs, migrations and generated files. Report a table: file, existing tests, new tests needed.

## 4. Dependent tests scan (mandatory)

Mocks are a frozen contract; when real code changes they go stale and a test passes while checking behaviour that no longer exists. Find them:

1. Extract the key identifiers from the modified files: exported functions and methods, types and interfaces used in mock data, hooks and API client functions.
2. Search ALL test files of the project for each identifier (Grep over the test globs of the language in use).
3. For each hit, read the test and compare against the real code: call signature, response/mock shape, behaviour (sync vs async, invalidate vs refetch). Mark divergences.
4. Update stale tests: bring mocks, spies and assertions in line with the real code, do NOT change the scenarios, and run each updated test.
5. Report: identifiers checked, test files found (how many need updates), updated, still valid.

## 5. Write tests

Follow the project's existing conventions and test framework; read two neighbouring test files first. General shape: arrange / act / assert; table-driven or parametrized cases for several scenarios; one behaviour per test with a descriptive name (`Function_Scenario`).

Always include security cases for endpoints and data access: unauthenticated request is rejected, non-owner is rejected, missing resource gives not-found, invalid input is rejected. Test through public interfaces; do not assert on private internals.

Where the code is a parser, serializer, validator or state machine, consider property-style tests (round-trips, invariants) in addition to examples.

## 6. Run

Run the new and updated tests with the project's test command (as documented in AGENTS.md or CLAUDE.md), scoped to the touched paths. Report passed / failed / skipped, with the real exit status. On failure: analyse, fix the test OR the implementation (max 2 attempts per failure), re-run; after two attempts report to the user. Never mark a test as skipped to get green.

## 7. Coverage

Run the project's coverage command on the touched paths and report new-code coverage against the target. If below target, identify untested paths and add cases. If the project has no coverage tooling, say so instead of inventing a figure.

## 8. Summary

```
Test Report - <slug>
- Written: unit N files/cases, integration N, security N cases
- Results: all passing yes/no (exit status), coverage XX% (target)
- Files created/modified: <list>
- Pipeline: ... /deep-review -> /write-tests (done) -> /testing -> /finalize -> /merge-to-main
- Next: /solo-kanban:testing <slug>
```

## Exit criteria (observable)

- `review-verdict.json` had `gate: pass` (or the fix_paths exception applied) before any test was written.
- Every new test names the bug it catches; no existing assertion was weakened.
- The dependent-tests scan was run and its report produced.
- The tests were actually run; the report cites output, not expectation.
