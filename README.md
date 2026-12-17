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

The plugin puts `sk-*` executables on the PATH of the Bash tool while it is enabled. The two hooks are active automatically. Optional git pre-commit gate: run `sk-install-git-hooks` inside your repository.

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

## Tools (`bin/`)

`sk-plan`, `sk-entry`, `sk-epics`, `sk-dedup`, `sk-closure`, `sk-check-record-action`, `sk-done-merge-driver`, `sk-review-gate`, `sk-review-triage`, `sk-judge-quote`, `sk-task-marker`, `sk-planning-source`, `sk-install-git-hooks`. All accept `--help`. They need only `python3` and `git`.

## Repository Layout

```text
.claude-plugin/   plugin.json, marketplace.json
skills/           pipeline skills (SKILL.md + references)
agents/           plugin subagents (review-readonly)
hooks/            hooks.json, guard-review-verdict.py, guard-main-branch.py
bin/              sk-* executables, bin/lib/ implementation
templates/        task, planning, entries, git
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
