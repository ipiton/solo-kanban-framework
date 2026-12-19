# Changelog

All notable changes to Solo Kanban are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html) at the artifact-contract level.

## [2.1.0] - 2026-12-19

A project layer: two optional kinds of files in the user's repository extend the plugin for one project. Without them the behaviour is 2.0.0.

### Added

- `.claude/solo-kanban/config.json` (schema 1), read by the hooks on every call:
  - `main_branch.extra_dirs` and `main_branch.extra_files` for `guard-main-branch`; `extra_files` allows the exact path only.
  - `review_gate.exempt_worktree_dirs` for `guard-review-verdict`: a linked worktree located directly inside a listed directory of the main tree is not armed. A confirmed task marker cancels the exemption; `--staged` prints `exempt_worktree: <tree> (<dir>)`.
- `bin/sk-addon <skill>` and a `## Project add-on` block in all 14 skills: `.claude/solo-kanban/<skill>.md` of the session's tree is injected into the skill through a `!` command; otherwise a status line (`none` / `ERROR <reason>`). Always exits 0.
- `allowed-tools: Bash(${CLAUDE_PLUGIN_ROOT}/bin/sk-addon:*)` in every skill: verified in a live session to pre-approve the call outside auto mode.
- `templates/project-layer/` with an example `config.json` and a skill add-on; README section "Project layer".

### Changed

- `sk-install-git-hooks`: the generated pre-commit now runs `guard-main-branch.py --staged` and `guard-review-verdict.py --staged` on every commit, before the planning gates (which still run only when the planning dir is touched). Re-run the installer to get it.

### Security notes

- A broken, oversized, non-regular, non-UTF-8-encodable or unknown-schema config contributes nothing and is named in the block message (`config error: ...`); a typo inside a known section is an error, not a warning. The file is read with `O_NONBLOCK` + `fstat`, so a FIFO cannot hang a hook (a killed hook would allow the edit).
- The review-gate exemption is read only from the main tree: a worktree cannot exempt itself.
- In `--staged` (pre-commit) both hooks read the config from git (`HEAD:` and the integration branch), so an uncommitted config written through Bash does not weaken the commit check. This second carrier exists where the pre-commit from `sk-install-git-hooks` (2.1.0) or an equivalent hook is installed; a rejected config is named in the commit output. Before commit it does affect Edit-time checks: the known "Bash bypasses Edit|Write hooks" class.

### Compatibility

- No changes to userConfig, environment variables or exit codes. Removing `.claude/solo-kanban/` restores 2.0.0 hook behaviour.
- A re-installed pre-commit blocks commits on the integration branch outside the allowed paths and test commits before `gate: pass`, which the 2.0.0 pre-commit did not check.
- `sk-addon` follows a symlink only inside the repository: one that dangles or leads outside is `ERROR`.

## [2.0.0] - 2026-12-16

Packaged as a Claude Code plugin and marketplace (`solo-kanban@solo-kanban-framework`).

### Added

- `.claude-plugin/plugin.json` (with `userConfig`: `planning_dir`, `integration_branch`, `main_branch_extra_paths`, `tasks_dir`) and `.claude-plugin/marketplace.json`.
- 14 skills under `skills/`, invoked as `/solo-kanban:<name>`: start-task, research, spec, plan-task, plan-improve, implement, deep-review, review-fix, write-tests, testing, qa-check, finalize, merge-to-main, cleanup-planning. Plugin subagent `review-readonly`.
- Executables in `bin/` (python3 stdlib only): `sk-plan`, `sk-entry`, `sk-epics`, `sk-dedup`, `sk-closure`, `sk-check-record-action`, `sk-done-merge-driver`, `sk-review-gate`, `sk-review-triage`, `sk-judge-quote`, `sk-task-marker`, `sk-planning-source`, `sk-install-git-hooks`.
- Hooks: `guard-review-verdict` (no new test files before `gate: pass`) and `guard-main-branch` (no direct edits on the integration branch outside planning paths and `main_branch_extra_paths`). A `SessionStart` hook exports set options as `SOLO_KANBAN_*` to the Bash tool.
- `<kind>/.gitkeep` keeps an empty catalog kind valid for `sk-plan validate`; `README.md` is allowed in the catalog root.
- File-per-entry planning catalog (`entries/{bugs,backlog,tech-debt,epics}/<SLUG>.md`) with integrity validation, closure declarations (`closes:`), the record-equals-action check, and a DONE merge driver.
- Entry templates in `templates/entries/`, a pytest suite in `tests/`.

### Changed

- Step Matrix is type x size with risk signals that only raise a cell; review-before-tests is enforced by the hook instead of prose.
- Docs rewritten from the evolved process; the queue policy is a section of `docs/workflow.md`.
- Codex adapters moved from `agents/codex/` to `integrations/codex/`.

### Removed

- `agents/claude/commands/*` (replaced by skills) and the `deploy` command (deployment is project-specific).
- Monolithic `BUGS.md`, `BACKLOG.md`, `TECH-DEBT.md` templates (replaced by the catalog layout).

### Upgrading From 1.1

Install the plugin, move registry monoliths into catalog entries and run `sk-plan validate`, set `planning_dir` / `tasks_dir` if they differ from `docs/planning` / `tasks`, and replace copied command files with `/solo-kanban:<skill>`. See the README migration section.

## [1.1.0] - 2026-09-29

Four months of daily use of the framework, folded back into the public baseline. The risk-driven Step Matrix from 1.0 is unchanged; the order inside the execution phase, the spec, the closure model, and the planning rules are what moved.

### Added

- **Design Premises** section in `Spec.md`: statements about reality the design depends on, each with a confirmation class from a closed vocabulary — `measured`, `call-path-traced`, `code-read`, `assumed`. Every `assumed` premise must also appear in `Open Questions` or `Rollout / Rollback`.
- **Review verdict artifact** `tasks/<slug>/review-verdict.json` with `gate: pass | fix_required | blocked`, the reviewed branch and commit, and two distinct `blocked` causes (degenerate review, wrong tree) with opposite remedies. Schema in `docs/artifact-contract.md`.
- **Evidence folder** `tasks/<slug>/evidence/` for data that cannot be re-obtained from the repository; created only for `measured` premises.
- **Parallel option generation** in research: independent read-only agents, one lens each (`minimal-diff`, `reuse-first`, `reversibility`, `operational`), with convergence recorded as an observation. `Generation:` line in the research template.
- **`docs/agent-policies.md`**: Refactoring Policy, Retry Policy, Agent Boundaries, Discovery Cost and session boundaries, Enforcement Hierarchy, and routing of findings.
- **Planning rules** in `docs/artifact-contract.md`: live state (delete closed entries, do not comment them out), monthly rotation of `DONE.md` and `DECISIONS.md` into `archive/` with a single accessor that reads archives too, bundles of small debt entries, an operational bug vs tech-debt criterion, and the **owner inbox** — marker lines (`Blocked-by:`, `Waiting-on:`, `Trigger:`) collected by a grep, with a stop rule above 5 unblocked items.
- **Flow Rules** section in the `NEXT.md` template as the single place for the WIP limit, replenishment, and balance rules.
- `Bundles` section and bundle format in the `TECH-DEBT.md` template.

### Changed

- **`deep-review` runs after `implement` and before `write-tests`**, not after `testing`. A design defect found after tests exist costs a rewrite of both. `write-tests` starts only on a `pass` verdict. `testing` confirms the behavioral findings review deferred to it.
- **`plan` renamed to `plan-task`** (command file `agents/claude/commands/plan-task.md`), because `/plan` collides with a built-in Claude Code command.
- **Closure model:** `finalize` writes `DONE.md`, `NEXT.md`, and `ROADMAP.md` and moves the archive **on the task branch**, then syncs with the integration branch as its last step. `merge` is mechanical and writes no planning files. The claim at `start-task` is the only direct write to the integration branch.
- `implement` writes no test files; each step is closed by its `verify:` command.
- WIP limit is no longer fixed at 2 in the method; the default stays 2 and the number lives in `NEXT.md` § Flow Rules.
- `start-task` reads the owner inbox first and checks duplicates against the closure journal including its archives.
- `BUGS.md` / `TECH-DEBT.md` statuses: `open | in-progress | blocked` (closed entries are deleted).
- Definition of Done gains: `assumed` premises resolved or carried as risks; review verdict `pass` when review ran; closure records on the task branch.
- All Claude commands, Codex skills, the Codex `AGENTS.md`, and the worked example updated to match.

### Removed

- The `mode: tdd | contract-first` step metadata in `tasks.md`. Prescribing a test first contradicts the review-before-tests order; the step's `verify:` command is its oracle.

### Upgrading From 1.0

1. Rename your `plan` command to `plan-task` and update references.
2. Move `deep-review` in your agent instructions to sit between `implement` and `write-tests`; have it write `review-verdict.json`.
3. Add `Design Premises` to your `tasks/templates/Spec.md`; old specs are updated the next time they are edited.
4. Drop `mode:` from your `tasks.md` template.
5. Add a `## Flow Rules` section to `NEXT.md` and move the WIP limit there.
6. Move `DONE.md` / `DECISIONS.md` entries older than the current month into `archive/`, and point every script that searches them at the archives as well.
7. Optionally, enforce the verdict with a hook that refuses test files until `gate: pass`.

## [1.0.0] - 2026-05-17

First public release of Solo Kanban. The framework was extracted from an internal product workflow and re-shaped around explicit risk classification.

### Added

- **Risk-driven Step Matrix.** Tasks are profiled against five binary signals — `C` (contract), `S` (security), `M` (migration), `X` (cross-domain), `R` (runtime impact) — and routed to one of three tiers (`Lightweight`, `Standard`, `Full`). Time estimates are used for scheduling and slicing, not for gating.
- **Mandatory Deep Review.** Any `S`, any `M`, pre-release, or three or more signals force `deep-review` with recorded findings before `finalize`. Discretionary triggers (large diff, `C+X`, novel pattern, author doubt) may be skipped with a recorded reason.
- **Severity and disposition schema.** Findings carry `blocker | major | minor | nit` severity and `fix-here | defer-bug | defer-tech-debt | defer-backlog | reject` disposition. Output schema in `agents/claude/commands/deep-review.md`.
- **Lightweight and sub-lightweight paths.** Zero-signal tasks run `implement -> testing -> finalize` with a minimal workspace; trivial mechanical edits skip the workspace entirely and live as a one-line `DONE.md` entry plus the commit.
- **"When NOT To Use Solo Kanban".** Explicit non-fit cases: team-scale coordination, non-engineering backlogs, pure exploration, throwaway scripts, real-time incident response.
- **Anti-pattern: self-audit as substitute.** Self-review by the implementer is additive, not substitutive. Documented in `docs/workflow.md` and the deep-review command.
- **Risk Profile field** in `templates/task/requirements.md`.
- **Deep Review decision** in `templates/task/Spec.md`.
- **Tier-aware Definition of Done** in `docs/workflow.md`.

### Changed

- `Default Pipeline` in `docs/workflow.md` is now expressed per tier instead of by type-and-size axes.
- `Step Matrix` replaced its `Small / Medium / Large` axis with risk-based tiers. The `bug / feature / refactor / tech-debt / docs` axis is preserved for queueing and labeling only.
- All Claude commands (`start-task`, `spec`, `deep-review`, `finalize`) and all Codex skills (`core`, `planning`, `delivery`, `finalize`) updated to reference the new policy.

### Removed

- Time-based `Small (<1d) / Medium (1-2d) / Large (>2d)` cells from `Step Matrix`. Time estimates remain useful for slicing but no longer select required steps.
