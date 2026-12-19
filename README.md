# Solo Kanban

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Version](https://img.shields.io/badge/version-2.0.0-green.svg)](CHANGELOG.md)
[![Status](https://img.shields.io/badge/status-public%20release-brightgreen.svg)](#status)

Solo Kanban is a git-native delivery framework for solo developers working with AI coding agents.

It keeps product intent, technical scope, implementation steps, validation, and closure evidence in versioned files rather than in chat history or a private task tracker.

## Why This Exists

Classic Kanban is useful for visualizing work, but it is usually under-specified for a single developer who delegates implementation to AI agents. Solo Kanban adds the missing contract:

- a tiny planning system that lives in the repository;
- one active task workspace per slice;
- explicit discovery, design, execution, and closure gates;
- WIP limits that prevent context drift;
- archived task evidence for future agents and humans.

The result is a lightweight process that gives AI agents enough structure to execute safely without turning solo work into heavyweight project management.

## Core Ideas

- **Git-visible state:** planning files, task artifacts, and decisions are committed with the code.
- **Small, explicit WIP:** one primary task plus one urgent fix by default; the limit lives in one place, `NEXT.md`.
- **Vertical slices:** any task larger than two days is split into mergeable increments.
- **Research before certainty:** risky or ambiguous work gets a bounded research artifact before implementation.
- **Specification before code:** non-trivial code changes get a short technical spec that starts with its **design premises** — what must be true about reality, and how each claim was confirmed.
- **Quality gates:** every transition has a validation expectation; the important ones sit on the seam (a hook, a check) rather than in prose.
- **Review before tests:** an independent review runs after implementation and before tests are written, and its verdict is a file that gates the next step.
- **Archive on close:** completed workspaces move to `<tasks_dir>/archive/<slug>/`.

## Install

Solo Kanban 2.0 is a Claude Code plugin and a one-plugin marketplace in the same repository.

```text
/plugin marketplace add ipiton/solo-kanban-framework
/plugin install solo-kanban@solo-kanban-framework
```

Claude Desktop: open the Code tab, click `+`, choose **Add plugins**, and add the marketplace `ipiton/solo-kanban-framework`, then install `solo-kanban`.

The plugin puts `sk-*` executables on the PATH of the Bash tool while it is enabled. The two hooks are active automatically. Optional git pre-commit gate: run `sk-install-git-hooks` inside your repository. It runs both hooks in `--staged` mode on every commit (the second carrier for writes made through the shell) and the planning gates on commits that touch the planning dir.

## Pipeline

```text
start-task -> research -> spec -> plan-task -> implement -> [deep-review -> review-fix] -> write-tests -> testing -> qa-check -> finalize -> merge-to-main
```

Required steps come from the task type x size matrix plus risk signals; see [`docs/workflow.md`](docs/workflow.md). Review runs before tests, and its verdict (`review-verdict.json`) is a file that the `guard-review-verdict` hook checks before a test file may be created. `finalize` writes closure records on the task branch; `merge-to-main` is mechanical.

## Skills

| Skill | Purpose |
|---|---|
| `/solo-kanban:start-task` | pick and claim a task, create the workspace, risk profile |
| `/solo-kanban:research` | bounded research pack |
| `/solo-kanban:spec` | technical spec with design premises |
| `/solo-kanban:plan-task` | implementation plan with a verify command per step |
| `/solo-kanban:plan-improve` | refine the plan without resetting artifacts |
| `/solo-kanban:implement` | step-by-step implementation, no test files |
| `/solo-kanban:deep-review` | parallel expert review producing the verdict |
| `/solo-kanban:review-fix` | fix review findings on the task branch |
| `/solo-kanban:write-tests` | tests, only after a `pass` verdict |
| `/solo-kanban:testing` | quality gates and behavioural confirmation |
| `/solo-kanban:qa-check` | read-only Definition-of-Done check |
| `/solo-kanban:finalize` | docs plus closure records on the task branch |
| `/solo-kanban:merge-to-main` | mechanical merge into the integration branch |
| `/solo-kanban:cleanup-planning` | remove closed work from the catalogs |

## Configuration (userConfig)

| Key | Default | Meaning |
|---|---|---|
| `planning_dir` | `docs/planning` | NEXT, DONE, ROADMAP, DECISIONS and `entries/{bugs,backlog,tech-debt,epics}/` |
| `integration_branch` | `main` | branch tasks merge into; direct edits are blocked there |
| `main_branch_extra_paths` | empty | comma-separated path prefixes that may be edited directly on the integration branch (planning and task archive are always allowed) |
| `tasks_dir` | `tasks` | per-task artifacts, including `review-verdict.json` |

Outside Claude Code (tests, git hooks) the scripts read `SOLO_KANBAN_PLANNING_DIR`, `SOLO_KANBAN_INTEGRATION_BRANCH`, `SOLO_KANBAN_MAIN_BRANCH_EXTRA_PATHS`, `SOLO_KANBAN_TASKS_DIR`. Inside a session a `SessionStart` hook exports the options you set into these variables for every Bash command, so `sk-*` run from a skill see your configuration. The pre-commit installed by `sk-install-git-hooks` records the planning dir at install time: re-run it after changing `planning_dir`.

An empty catalog kind keeps a `.gitkeep` (the planning template ships one per kind); without it `sk-plan validate` reports the kind as deleted.

## Project layer

Two optional kinds of files in your repository extend the plugin for one project. Without them the plugin behaves exactly as 2.0.0.

### `.claude/solo-kanban/config.json` — hook extensions

Only what userConfig cannot express lives here; scalar settings (`planning_dir`, `integration_branch`, `tasks_dir`) stay in userConfig, because the skill texts substitute them. Example: [`templates/project-layer/config.json`](templates/project-layer/config.json).

| Key | Hook | Meaning |
|---|---|---|
| `schema` | both | must be `1` |
| `main_branch.extra_dirs` | guard-main-branch | directories editable on the integration branch: the path and everything below it; merged with `main_branch_extra_paths` |
| `main_branch.extra_files` | guard-main-branch | exact files editable on the integration branch: `VERSION` allows neither `VERSION/x` nor `VERSION.md` nor `sub/VERSION` |
| `review_gate.exempt_worktree_dirs` | guard-review-verdict | worktrees created directly inside these directories are not armed (for a pipeline without `/deep-review`, e.g. an autonomous runner) |

Every path is repo-relative POSIX: not absolute, no `..` or `.` segment, no trailing `/`.

Where each part is read:
- `main_branch.*` — from the tree of the file being edited; in pre-commit (`--staged`) from `HEAD:`.
- `review_gate.*` — from the **main** tree only, so a worktree cannot exempt itself; in pre-commit from the committed integration branch. An exempt tree must be a linked worktree of this repository located exactly one level inside the listed directory; a confirmed task marker (`sk-task-marker`) cancels the exemption. In pre-commit each exemption prints `exempt_worktree: <tree> (<dir>)`.

A broken config never widens what is allowed:

| State | Result |
|---|---|
| no file | no extensions (2.0.0 behaviour) |
| not JSON, wrong types, `schema` other than 1, invalid path | error: the whole file is ignored; the block message shows `config error: <path>: <reason>` |
| unknown top-level key | warning, known keys apply |
| unknown key inside `main_branch` / `review_gate` (a typo like `extra_file`) | error |
| unreadable, not a regular file, larger than 64 KiB, invalid UTF-8 | error |

Residual risk, accepted: hooks fire on Edit/Write, so a `config.json` written through Bash affects edit-time checks until it is committed; the pre-commit installed by `sk-install-git-hooks` reads the committed config and does not let such a commit through. Without that pre-commit (or your own one calling both hooks with `--staged`) there is no second carrier, and an uncommitted exemption disarms the review gate unnoticed. A worktree created through Bash inside an exempt directory is exempt — list only directories your tooling owns.

### `.claude/solo-kanban/<skill>.md` — skill add-ons

Each skill runs `sk-addon <skill>` through a `!` command when invoked, so the file's text reaches the model together with the skill. Name the step you extend; the skill applies the add-on at that step. Example: [`templates/project-layer/spec.md`](templates/project-layer/spec.md).

The skill always shows one of:
- `## Project add-on (.claude/solo-kanban/<skill>.md)` followed by the file;
- `project add-on: none`;
- `project add-on: ERROR <reason>` (not a regular file, larger than 32 KiB, invalid UTF-8, a symlink that dangles or resolves outside the repository).

The add-on is read from the tree of the session's working directory (`git rev-parse --show-toplevel` from the cwd, then `$CLAUDE_PROJECT_DIR`): a session in a worktree sees the worktree's copy. This order differs from the planning scripts, which take `$CLAUDE_PROJECT_DIR` first: after a `cd` into another worktree the add-on follows the cwd. The text is never executed.

Each skill declares `allowed-tools: Bash(${CLAUDE_PLUGIN_ROOT}/bin/sk-addon:*)`, which pre-approves the call outside auto mode; without it the skill invocation itself fails with "requires approval". If your settings disable skill shell execution (`disableSkillShellExecution`), the command stays literal and the skill tells you the add-on was not loaded.

## Tools (`bin/`)

`sk-plan`, `sk-entry`, `sk-epics`, `sk-dedup`, `sk-closure`, `sk-check-record-action`, `sk-done-merge-driver`, `sk-review-gate`, `sk-review-triage`, `sk-judge-quote`, `sk-task-marker`, `sk-planning-source`, `sk-install-git-hooks`, `sk-addon`. All accept `--help`. They need only `python3` and `git`.

## Repository Layout

```text
.claude-plugin/   plugin.json, marketplace.json
skills/           pipeline skills (SKILL.md + references)
agents/           plugin subagents (review-readonly)
hooks/            hooks.json, guard-review-verdict.py, guard-main-branch.py
bin/              sk-* executables, bin/lib/ implementation
templates/        task, planning, entries, git, project-layer
docs/             method, workflow, artifact contract, agent policies
tests/            pytest suite
integrations/     Codex adapters (not part of the plugin)
examples/         worked examples
```

## Migrating from 1.1

1. Install the plugin; the Claude command files in `agents/claude/commands/` are gone, use `/solo-kanban:<skill>`.
2. Move monolithic `BUGS.md`, `BACKLOG.md`, `TECH-DEBT.md` into `entries/<kind>/<SLUG>.md` (see `templates/planning/entries/README.md`) and run `sk-plan validate`.
3. Set `planning_dir` and `tasks_dir` if you do not use the defaults.
4. Codex adapters moved to `integrations/codex/`.

## Documentation

- `docs/method.md` explains the operating model.
- `docs/workflow.md` defines the pipeline and gates.
- `docs/agent-policies.md` defines refactoring, retry, agent boundary, discovery cost, and enforcement policies.
- `docs/artifact-contract.md` defines the file formats.
- `docs/ai-agent-playbook.md` explains how AI agents should use the framework.
- `skills/*/SKILL.md` contains the Claude Code skills.
- `integrations/codex/skills/*/SKILL.md` contains Codex skill adapters.

## Status

Version 2.0.0 — packaged as a Claude Code plugin and marketplace, with a file-per-entry planning catalog, executable gates and two hooks. See [CHANGELOG.md](CHANGELOG.md). The framework intentionally avoids project-specific deployment, infrastructure, database, or application rules. Add local rules in your own repository on top of this baseline.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for how to propose changes, report friction, or add adapters for other agents. By participating you agree to the [Code of Conduct](CODE_OF_CONDUCT.md).

## Changelog

See [CHANGELOG.md](CHANGELOG.md) for release notes.

## License

[MIT](LICENSE) © 2026 Vitaliy Semenov.
