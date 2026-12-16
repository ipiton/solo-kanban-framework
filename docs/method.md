# Solo Kanban Method

Solo Kanban is a delivery system for one developer, often working with one or more AI agents. It keeps the useful part of Kanban, a visible flow of work, and adds the explicit contracts that AI-assisted development needs.

## Problem

Solo work often loses state in chat, terminal scrollback, local notes, and half-finished branches. AI agents amplify this problem because they can move quickly while forgetting why a task exists, which files are in scope, what has already been tried, or what must be verified before merge.

Solo Kanban solves this by making work state a repository artifact.

## Principles

### One Focus

Keep WIP small and explicit. The default is one primary task plus one slot for an urgent fix. With worktrees and one agent session per task, a slightly higher limit (three is a common ceiling) can work — but raise it deliberately, write the number in the flow rules of `NEXT.md`, and keep it in that one place (`NEXT.md`). More parallel work than you can review creates stale context and ambiguous ownership.

### Everything Important Is Versioned

Planning files, task requirements, research, specs, implementation checklists, decisions, and closure summaries live in git. Chat can help produce them, but chat is not the source of truth.

### Vertical Slices

A task that cannot be completed and merged in one or two days should be split. Each slice should produce a useful, reviewable, revertible outcome.

### Bounded Research

Research is not a rabbit hole. It answers specific unknowns, compares real options, records the decision, and feeds the spec. If research grows too large, it is probably a specification or a separate discovery task.

### Specification Before Code

For non-trivial changes, write the target design before implementation. The spec should be short enough to read, but precise enough to catch API, data, security, rollout, and observability risks.

### Gates Over Trust

Do not rely on an agent saying work is done. Completion requires checks: tests, build, lint, documentation updates, planning updates, and explicit notes for skipped validation.

### Gates On Seams, Not In Prose

An instruction the agent is asked to follow is the weakest form of a rule. When a rule keeps getting broken, move it to a hook, a lint rule, or a check that refuses the action where it happens. A gate that cannot read its input must fail loudly instead of reporting "clean". See `docs/agent-policies.md` § Enforcement Hierarchy.

### Review Before Tests

Tests written after the code encode the same model of the world as the code, so they confirm a wrong premise instead of refuting it. An independent review runs **after `implement` and before `write-tests`**, and its verdict is a file (`tasks/<slug>/review-verdict.json`) that a hook reads before it lets a test be written. The order is held by the harness, not by good intentions. See `docs/workflow.md` § Deep Review.

### Record = Action

A planning record that leads to nothing is noise. "Keep an eye on X" is not a record; a record states why it exists, the criterion, a fork `<outcome> ⟹ <action>` for every outcome, and who picks it up. See `docs/workflow.md` § Record = Action.

### Premises Before Design

Most expensive defects are not bugs in the code but wrong beliefs about reality: how the data is distributed, who else reads a structure, how often an event fires. The spec lists these as Design Premises, each with how it was confirmed — and an unchecked one is labeled `assumed`, not hidden.

### Archive Evidence

When a task closes, keep its workspace in `tasks/archive/<slug>/`. Future agents can inspect the reasoning, scope, and validation without reconstructing the work from commits alone.

## Planning Files

Solo Kanban uses small markdown files instead of a task tracker. The paths below are under the planning directory (`docs/planning/` by default):

| Path | Role |
|---|---|
| `NEXT.md` | Queue and WIP, plus the flow rules. The current source of truth for what is next and active. |
| `DONE.md` | Closure journal of the current month: one line per closed slice, declaring what it closes. |
| `entries/bugs/<SLUG>.md` | Broken behavior that violates an expected contract. One file per bug. |
| `entries/tech-debt/<SLUG>.md` | Working behavior with poor structure, risk, or maintainability cost. One file per item. |
| `entries/backlog/<SLUG>.md` | Ideas and future product or engineering work. One file per idea. |
| `entries/epics/<SLUG>.md` | Register cards of larger outcomes; children point to them by `Parent`. |
| `DECISIONS.md` | Meaningful decisions with context and trade-offs, current month. |
| `ROADMAP.md` | Strategic direction and larger streams. |

Four rules keep these files useful over time (details in `docs/artifact-contract.md`):

- **File per entry.** A registry is a directory of one-entry files, not a monolith: a closure is a `git rm`, a merge conflict touches one entry, and a tool can validate the whole catalog (`sk-plan validate`) and answer "what is open" (`sk-plan list`).
- **Live state only.** A closed entry is deleted, not commented out. The account lives in `DONE.md`, the history in git.
- **Monthly journals.** `DONE.md` and `DECISIONS.md` hold the current month; past months move to `archive/`. Anything that searches them reads the archives too (`sk-planning-source`).
- **Owner inbox.** What waits for the owner's hands is marked with `Blocked-by:`, `Waiting-on:`, or `Trigger:` in its source entry and collected by a query, not copied into a separate list.

## Bug Versus Tech Debt

A bug means the system violates its contract: incorrect behavior, failing tests, permission leaks, broken builds, or missing required behavior. A security gap is a bug even if nobody exploited it.

Tech debt means the system works, but the implementation creates maintainability risk: duplication, missing tests for working code, weak observability, large files, unclear ownership, or fragile abstractions.

Several small debt entries in one subsystem can be grouped into a **bundle** (one parent entry listing its members) and closed in one pipeline pass.

## When To Use Less Process

Solo Kanban scales down. The fewer risk signals, the lighter the path. The default path is chosen by the type x size cell of the Step Matrix; risk signals only raise it. See `docs/workflow.md` § Step Matrix for the matrix and the signal definitions.

### Lightweight Tasks

Tasks with no risk signals — typo fixes, comment edits, dead-code removal, mechanical renames with type-checker coverage, addition of an internal private helper — use the lightweight path:

- `requirements.md` only — Problem Framing, Success Criteria, Risk Profile = `none`. Non-Goals optional.
- No `research.md`, no `Spec.md`, no `tasks.md` unless the change spans multiple files in non-trivial ways.
- Pipeline: `implement -> testing -> finalize -> merge-to-main`.
- `finalize` Phase 1 (docs) is usually skipped explicitly with a recorded reason.

The lightweight path still keeps artifacts git-visible — it shortens them, it does not hide skipped checks.

### Sub-Lightweight Path

For changes that affect only comments, formatting, or trivially obvious typos, with zero risk of breaking the build:

- No `tasks/<slug>/` workspace.
- A one-line closure entry in `DONE.md` is sufficient (`closes: —` when it closes no catalog entry).
- The commit message is the artifact.

This path applies only when all of these hold:

- the change cannot break any test or runtime behavior;
- the diff is small enough to review in seconds;
- no contract, schema, security, migration, observability, or cross-domain implication exists.

If any of the above is unclear, the lightweight paths do not apply — create the full workspace.

## When NOT To Use Solo Kanban

Solo Kanban is designed for one developer working with AI agents on a software product they own. It is the wrong tool for:

- **Team-scale coordination.** More than one human developer making concurrent changes needs an issue tracker with notifications, named ownership, code review SLAs, and "who is doing what right now" visibility across people. Planning files do not replace those.
- **Non-engineering work.** Marketing, sales, hiring, or strategy backlogs lack the artifact contract that makes Solo Kanban useful. Use a generic task tool.
- **Pure exploration without deliverables.** R&D where the output is "what did we learn" and there is no merge target. Use a research log or notebook.
- **One-off scripts that will not be touched again.** A throwaway data fix, a one-time backfill, a notebook converted to code. Run it, archive the file, do not create a workspace.
- **Real-time incident response.** During a live incident the priority is restoring service. Capture the postmortem with Solo Kanban *after*; do not slow down recovery with workspace creation.

If most of the work falls into these categories, Solo Kanban is the wrong tool. If only some does, treat them as exceptions, not as the workflow.
