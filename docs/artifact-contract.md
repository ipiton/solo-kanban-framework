# Artifact Contract

This contract defines the files Solo Kanban expects. Paths are the plugin defaults; they are configurable (`planning_dir`, `tasks_dir`), and the tools read them from the same configuration.

**Status:** canonical  
**Version:** 2.0  
**Update policy:** update body content in place for template or workflow changes; treat the bug vs tech-debt boundary as a stable policy that changes only by deliberate review.

## Source Of Truth Layers

| Layer | Path | Role |
|---|---|---|
| Policy | `docs/workflow.md` (plugin) | state machine, Step Matrix, gates, queue policy, stop conditions |
| Agent policies | `docs/agent-policies.md` (plugin) | refactoring, retries, boundaries, discovery cost, enforcement, honesty |
| Artifact contract | `docs/artifact-contract.md` (plugin) | file formats and required sections |
| Skills | `/solo-kanban:<name>` | imperative implementation of the workflow steps |
| Templates | `templates/task/`, `templates/entries/`, `templates/planning/` (plugin) | copyable skeletons |
| State | `<planning_dir>/` | queue, WIP, closure journal, catalog, decisions |
| Workspace | `<tasks_dir>/<slug>/` | scope, research, spec, checklist, review artifacts |

If a skill and a template disagree: the workflow policy wins for transitions, this contract for formats, and the template for the concrete skeleton.

## Terms

| Term | Format | Example |
|---|---|---|
| `id` | upper-case identifier, optional | `BILLING-CHECKOUT-S1` |
| `slug` | lower-case kebab-case; the workspace folder and the branch tail | `billing-checkout-s1` |
| catalog slug | upper-case `[A-Z0-9][A-Z0-9-]*`; the entry file name | `BILLING-CHECKOUT-S1` |
| `stream` | project-defined area | `Platform`, `UX`, `Docs` |
| `type` | `bug`, `feature`, `refactor`, `tech-debt`, `docs`, `hotfix` | `feature` |
| `size` | `small` (< 1 day), `medium` (1-2 days), `large` (> 2 days, slice first) | `small` |
| `priority` | `critical`, `high`, `medium`, `low` | `high` |
| `status` | `draft`, `active`, `blocked`, `ready`, `complete`, `archived` | `active` |

## Task Workspace

Each active task lives in `<tasks_dir>/<slug>/`.

| File | Required when | Purpose |
|---|---|---|
| `requirements.md` | always | problem, user value, scope, success criteria, non-goals, risk profile |
| `research.md` | research level 2 or 3 | facts, options, decision, spec inputs |
| `Spec.md` | every non-docs task; docs tasks that change a process or contract | design premises, target design, contracts, risks, rollout, validation |
| `tasks.md` | before `implement` | concrete checklist with verification |
| `review-findings.md` | when `deep-review` runs | findings with severity and disposition |
| `review-verdict.json` | when `deep-review` runs | machine-readable gate for `write-tests` |
| `evidence/` | when a premise is `measured` | data that cannot be re-obtained from the repository |

Level 1 (mini) research lives inside `requirements.md` under `Research (mini)`; no separate `research.md` is created, but the decision must be written down.

Completed workspaces move to `<tasks_dir>/archive/<slug>/`, including review artifacts and `evidence/`.

## Frontmatter

Task artifacts start with YAML frontmatter:

```yaml
---
id: <TASK-ID>
slug: <slug>
stream: <stream>
type: <bug|feature|refactor|tech-debt|docs|hotfix>
priority: <critical|high|medium|low>
status: <draft|active|blocked|ready|complete|archived>
created_at: YYYY-MM-DD
updated_at: YYYY-MM-DD
---
```

Optional fields: `owner`, `branch`, `artifact` (for example `research-pack`), `based_on` (a list of files). Old task folders do not need a mass rewrite; bring an artifact to the current format the next time you change it.

## `requirements.md`

Purpose: capture what problem is solved and how success will be checked. Length: 30-60 lines. API contracts, schemas, and architecture do not belong here.

Required sections: `Problem Framing`, `Risk Profile`, `User Stories`, `Success Criteria`, `Non-Goals`, `Constraints`, `Discovery Notes`; `Research (mini)` only for level 1 research.

`Risk Profile` is one line, `Risk: C R` or `Risk: none` (signal codes in `workflow.md` § Step Matrix). Success criteria are checkboxes and must be verifiable. Non-goals are required because they prevent scope expansion.

## `research.md`

Purpose: answer unknowns that block a safe design decision.

| Level | Where | Limit |
|---|---|---|
| 1 mini | `requirements.md` | 5 lines |
| 2 light | `research.md` from `research-light.md` | 30 lines |
| 3 full | `research.md` from `research.md` | 120 lines |

Full research sections: `TL;DR`, `Questions`, `Findings` plus `Prior art` (an outcome is required; a skip needs a reason), `Options` (with a `Generation:` line: `single-pass` or `parallel (<lenses>)`), `Decision`, `Spec Inputs`, `References`, and `Evidence` when the task has `measured` premises.

Findings are facts with references to code, docs, issues, or external sources. Options are viable choices, not strawmen. When options were generated in parallel, convergence is recorded as an observation ("2/3 lenses converged on A"), not as confirmation.

## `Spec.md`

Purpose: define the target design before implementation.

A spec is required for: API contract changes; DB schema or migrations; auth, security, permissions; cross-service integration; runtime code changes beyond trivial docs or config cleanup; and tasks of a day or more.

Required sections: `Summary`, `Requirements Coverage`, `Current State`, `Design Premises`, `Target Design`, `API Contracts` and `Data Model / Migrations` (if applicable), `Component Architecture`, `Security Design`, `Invariants`, `Edge Cases`, `Impact Analysis`, `Rollout / Rollback`, `Observability`, `Deep Review`, `Open Questions`.

Every new endpoint states request, response, errors, and the auth or ownership rule. Every migration states a rollback or forward-fix strategy.

### Design Premises

Statements about **reality** that the target design depends on: data distribution, number of consumers of a structure, event frequency, behavior of an adjacent service. Not "what we will build", but "what must be true, or the design does not work".

The difference from `Open Questions`: there, the author knows what they do not know. Here, the author believes something is known but may never have checked it. That is where the expensive defects hide.

| Premise | Confirmed by | Class | If wrong |
|---|---|---|---|
| <statement about data, consumers, frequency> | <measurement, file:line, grep, production log> | `measured` / `call-path-traced` / `code-read` / `assumed` | <what breaks> |

The class vocabulary is **closed**:

- **`measured`** — a number from production or a database, with the sampling window. Raw data goes in `evidence/`.
- **`call-path-traced`** — all consumers were found by searching the **whole** repository, not one service.
- **`code-read`** — derived from reading code. A weak class for claims about runtime behavior.
- **`assumed`** — not checked. Every `assumed` premise also appears in `Open Questions`, or in `Rollout / Rollback` as a risk with a rollback plan.

Allowed spellings are qualifications and revisions of these four, for example `measured (window 07-12…08-04)`, `code-read + measured`, `~~assumed~~ → measured`, `~~measured~~ → refuted`. A class cell that names none of the four is a format error: under an unknown name a `measured` premise passes unchecked. Escape a vertical bar inside a cell (`\|`). An empty premises table is acceptable only for docs-only tasks.

## `tasks.md`

Purpose: give the implementer a concrete, verifiable checklist.

Required sections: `Touched Files`, `Phase N`, numbered steps (`1.1`, `1.2`), a phase check (command or manual check), `Definition of Done`.

```markdown
- [ ] **1.1** Add the owner filter to `ListDocuments` <!-- verify: <the project's check command for this step> -->
```

| Key | Meaning |
|---|---|
| `verify` | required; the oracle that the step is done, ideally under 60 seconds |
| `depends` | optional; prerequisite step ids, `1.1, 1.2` |

Wave markers (`> **Wave 1** - independent steps`) are allowed only when the steps are truly independent and do not write the same files. Test steps may appear in `tasks.md`; they are executed in `write-tests`, after the review verdict — a per-step "test first" mode contradicts that order and does not exist.

## `review-verdict.json`

Written by `sk-review-gate` (the `deep-review` skill calls it), read by the verdict hook, `write-tests`, and `qa-check`.

```json
{
  "schema_version": 1,
  "slug": "users-me-last-login",
  "gate": "pass",
  "reason": "triage_pass",
  "detail": "",
  "verdict": "PASS",
  "fix_paths": [],
  "tree_branch": "feature/users-me-last-login",
  "tree_check": "match",
  "quote_check": "not_required",
  "quote_failures": [],
  "triage_exit": 0,
  "generated_at": "2026-04-13T10:12:00+00:00",
  "generated_by": "bin/lib/gate.py"
}
```

| Field | Values |
|---|---|
| `gate` | `pass` \| `fix_required` \| `blocked` — the only field the hook decides by |
| `reason` | `triage_pass`, `triage_fix_required`; for `blocked`: `triage_suspicious`, `triage_no_verdict`, `triage_timeout`, `triage_unusable`, `tree_mismatch`, `tree_unverifiable`, `quote_failed`, `quote_unavailable` |
| `fix_paths` | files of `FIX` findings; a missing key means "unknown" and must be read as closed |
| `tree_branch`, `tree_check` | the branch the gate ran on and whether it matched the branch in the input — diagnostic fields |
| `quote_check`, `quote_failures` | witness that the judge read the reviewed tree — diagnostic fields |

The gate writes the artifact in **every** outcome, including a crash or a timeout. A verdict for another tree does not unlock this one. A consumer must treat a missing file as "not run", an unreadable or out-of-contract file as closed, and any new field as unknown rather than as permission.

## Planning Files

Planning files route and summarize work; they do not replace task workspaces.

| Path | Stores | Does not store |
|---|---|---|
| `NEXT.md` | Queue, WIP, flow rules (WIP limit, replenishment), `⏰` watch records | full specifications; history of closed items |
| `DONE.md` | closure lines of the **current month** | unfinished plans; past months (in `archive/`) |
| `entries/bugs/<SLUG>.md` | code that breaks a contract it promises | ideas; maintainability concerns |
| `entries/tech-debt/<SLUG>.md` | code that works, but is costly | reproducible defects |
| `entries/backlog/<SLUG>.md` | ideas, vision, deferred work | urgent bugs |
| `entries/epics/<SLUG>.md` | register card of an epic | the epic's goals and phases (the charter is a separate document) |
| `DECISIONS.md` | durable decisions and trade-offs of the **current month** | daily notes; past months (in `archive/`) |
| `ROADMAP.md` | strategic streams | task-level checklists |
| `PENDING.md` (optional) | measurement records awaiting a window | anything else |

### Bug Versus Tech Debt

- **Bug** — the code breaks a contract it promises: a security policy (a private endpoint open without auth), an ownership filter (other users' data leaks), a schema constraint that blocks a legitimate case, a test suite or CI that does not do its job, failing tests. The symptom reads as "this must not happen".
- **Tech debt** — the code works to its contract, but the implementation is costly: a god object, duplication, missing tests for working code, a fat interface, a missing metric. The symptom reads as "it works, but it hurts to maintain".
- **Boundary:** a security gap is a bug even if no exploit was observed — the promised "private" or "owned" contract is broken. Skipped tests with a TODO are a bug. A missing test for working code is tech debt.

## The Catalog: One File Per Entry

Registries live in `<planning_dir>/entries/<kind>/<SLUG>.md`, `kind` in `bugs`, `tech-debt`, `backlog`, `epics`. A file holds **exactly one** entry in the canonical form; the file name equals the slug. There are no monolith registry files: one source of truth per entry, so a merge conflict touches one entry, a closure is a `git rm`, and tools can answer "is this open?" by listing a directory.

### Canonical Entry Form

```text
- [<tag>][<tag>][<tag>][<tag>] SLUG
  Title: one-line title
  Problem: diagnosis only.
    A value continues on the next lines, indented by 4.
  Fix: the plan only.
  Refs: `path/to/file`
  Status: open. Created 2026-01-12.
```

- **Header:** `- ` plus bracket tags plus the slug as the last word. The first tag is the level (`S1`-`S3` for bugs, `P1`-`P5` for debt, `Critical|High|Medium|Low` for backlog, the literal `Epic` for epics); the others are free-form (area, lane, estimate). Minimum tags: bugs 4, tech-debt 4, backlog 3, epics 2.
- **Fields:** exactly two spaces, `Key: value` — no list marker, no bold. Each key at most once. A line that begins with an unregistered key is glued to the previous field, which is why the vocabulary is closed per kind.
- **`Status`:** the first word is the token (`open`, `blocked`, `deferred`, `done` for bugs and debt; `open` and `closed` for epics; backlog adds `registry`, `withdrawn`, `moved`, `rejected`, `tombstone`, `closed`), the rest is a free tail (`Trigger:`, `Created …`). An entry with no `Status` is alive. `done` is a request to close, confirmed by a `DONE.md` line.
- **`Problem`** is the diagnosis, **`Fix`** the plan; do not mix them.

| Kind | Required fields | Also accepted |
|---|---|---|
| bugs | `Title`, `Problem`, `Impact`, `Fix`, `Refs`, `Status` | `Verify`, links |
| tech-debt | none | `Title`, `Problem`, `Impact`, `Fix`, `Refs`, `Status`, `Verify`, `Context`, `Acceptance`, links |
| backlog | none | `Title`, `Problem`, `Fix`, `Refs`, `Status`, `Impact`, `DoD`, `Acceptance`, `Verify`, `Context`, `Trigger`, `Note`, `Why`, `Deadline`, `Blocked-by`, links |
| epics | `Title`, `Status`, `Refs`, `Review` | `Last reviewed`, `Next review`, `Context`, `Note`, links |

Vision and watch-list backlog entries may be a header plus a line or two of description. Examples of every kind are in `templates/entries/`.

**Link fields** (all kinds): `Parent` (the entry belongs to an epic or a parent entry — the only link to an epic), `BlockedBy` (waits for the listed entries), `DuplicateOf`. The value is `SLUG` or `SLUG, SLUG`, without backticks or bold, and the target must exist in the catalog. A child is tied to its epic by `Parent`, never by prose such as "epic [`X.md`]" in `Refs`.

**Epics.** A register card: goal, status, and the review question. Children are found by `Parent`: `sk-plan children <EPIC>`. Closing an epic is `Status: closed` plus moving its charter into `archive/` in the same commit.

**Escalation by recurrence.** A second independent encounter with the same class of problem raises the entry's level one rung (`S3` → `S2` → `S1`); at the ceiling, it is reported to the owner. Record the recurrence in the entry's `Status` tail.

### Tools

| Command | Answer |
|---|---|
| `sk-plan validate [--staged]` | violations, one `<path>: <code> <detail>` per line; `--staged` judges the index |
| `sk-plan list [--kind K]… [--live\|--dead] [--tag T]… [--match RE] [--json]` | entries by filter, TSV `slug kind status tags title`; an empty answer with exit 0 is a trustworthy zero |
| `sk-plan show <SLUG>` / `children <SLUG>` / `blockers <SLUG>` | an entry, entries with it as `Parent`, open `BlockedBy` targets |
| `sk-plan dedup [--base <ref>]` | duplicate candidates among entries the branch added (a warning, not a gate) |
| `sk-plan close <SLUG>… [--date D] [--dry-run]` | `git rm` the entries and print the start of the `DONE.md` line |
| `sk-plan stats [--month YYYY-MM]` | closures per epic |
| `sk-entry check` | the form of entries only (`list`, `normalize` also exist) |

Exit codes: `0` clean or answer given; `1` integrity violations, or a query on a broken catalog (there is no partial answer); `2` usage error or unknown slug; `3` the source could not be read. **`3` is not `0`:** "could not read" never means "clean". Violation codes include `slug-filename`, `slug-duplicate`, `entry-count`, `link-dangling`, `link-malformed`, `link-self`, `epic-link-prose`, `stray-file`, `stray-dir`, and the parse codes of `sk-entry` (`field-missing`, `field-duplicate`, `header-noncanonical`, `status-token-invalid`).

`sk-install-git-hooks` installs a pre-commit hook that runs `guard-main-branch.py --staged` and `guard-review-verdict.py --staged` on every commit and, when a commit touches the planning directory, `sk-plan validate --staged`, `sk-check-record-action --staged`, and `sk-closure check --staged`.

### Live State: Remove, Don't Comment Out

When an entry is closed or withdrawn, **delete it** (the file, or the line in `NEXT.md`). The account of what happened lives in `DONE.md`; the history lives in git.

Do not wrap closed items in HTML comments. A comment is not an archive: comments accumulate into most of a file's weight, readers and scripts still pay for them, and line-based parsers that do not strip comments see dead items as live ones.

A comment in a planning file has three different roles; the rule covers only the first:

| Role | Example | What to do |
|---|---|---|
| Archive of a removed item | a closed queue item, a recalculated balance, a claim note | delete it; the account goes to `DONE.md` |
| Functional anchor | start/end markers a skill uses to cut a section | never touch — it is markup, not text |
| Evidence of a lesson | "previous wording kept so the lesson is not lost" | keep only if the lesson is not already recorded in `DONE.md` |

A backlog entry that is `Status: done` or `closed` moves to `DONE.md` as a whole closure line before its file is removed: the `Status` line is often the only carrier of the verdict.

Do not do a large cleanup inside a merge commit — including the sync merge at the end of `finalize`. Merge first, taking the full version of the planning file, then apply the cleanup as a separate commit on the task branch, so a truncation shows in ordinary history. When resolving a conflict in a planning file, remember that the diff may carry **four** markers (`diff3` adds a `|||||||` base section); verify a resolution by comparing the sets of slugs of both sides against the result, not by the absence of `<<<<<<<`.

### Journal Rotation

`DONE.md` and `DECISIONS.md` keep only the **current month**. When the month changes, move the past entries to `archive/DONE-YYYY-MM.md` and `archive/DECISIONS-YYYY-MM.md`; past years collapse into one file per year. Add a line to the table of contents at the top of `DONE.md`.

- **Give rotation an owner and a trigger**, for example the periodic review. Unowned rotation silently falls months behind.
- **Split by the date of each entry, not by line ranges.** Months in a decisions journal are not contiguous in practice; a "first N lines are live" cut takes other months with it, silently.
- **Read journals through one accessor, not by path.** `sk-planning-source <kind>` (`closures`, `tech-debt`, `bugs`, `backlog`, `epics`, `decisions`; subcommands `sources`, `grep`, `entries`) covers the current file **and** all archives, and tells "not found" (exit 1) from "could not read" (exit 3). After a rotation empties `DONE.md`, a check that reads only that file returns a false "not found", and a gate built on it turns green while its real violations remain.
- Do not narrow a consumer's window to "the last N archives". Reading the full history is cheap.

### The Closure Line

A `DONE.md` line declares what it closes:

```markdown
- 2026-04-13 — closes: `USERS-ME-LAST-LOGIN`, `OTHER-SLUG` — epic: `EPIC-SLUG` — compact outcome and verification note.
- 2026-04-14 — closes: — — epic: — — a line that closes no catalog entry.
```

- The separator is the **em dash**. Slugs are in backticks, comma-separated, and contain at least one hyphen. `closes: —` means "nothing"; `epic: —` means "no epic".
- A slug is **closed** if some canonical line declares it in `closes:`. A line carrying `withdrawn`, `reopened`, or `PHANTOM-CLOSURE` closes nothing. A malformed declaration closes nothing: when in doubt, "not closed". Lines without a declaration (legacy) fall back to the first bold slug of the line.
- `sk-plan close <SLUG>…` removes the entries and prints the line start, epic segment included (slugs of different epics go on different lines). `sk-plan stats` reads the segment; `sk-closure` reads only the declaration.
- `sk-closure check --staged` judges the lines added in the index; `sk-closure check --range B...H --require-closure` is the merge pre-flight; `sk-closure open` lists open slugs of the catalog; `sk-closure closed` lists closed ones. A project adopting the format on an existing journal sets `SOLO_KANBAN_CLOSURE_CUTOVER=<date>` so that older lines are not judged.

### Bundles

When several small `tech-debt` or `bugs` entries touch the same subsystem (the same files), group them into a **bundle**: one claimable parent that carries the batch. One pipeline pass — one branch, one `testing`, one `finalize` — instead of N claims that each reload the subsystem context.

A bundle is an ordinary catalog entry `entries/tech-debt/<SLUG>-BUNDLE.md`; the combined verify and the member list live inside its `Fix` value (indented continuation lines), because the field vocabulary is closed:

```text
- [P3][Platform][main][~4h] EXPORT-CLEANUP-BUNDLE
  Title: clean up the export subsystem in one pass
  Problem: three small debt entries touch the same export files.
  Fix: take the members in order.
    Combined verify: <one command; exit 0 means the whole batch is done>
    Members (ordered):
    - [ ] MEMBER-SLUG-ONE
    - [ ] MEMBER-SLUG-TWO
  Refs: `reports/csv.go`
  Status: open.
```

- Full `Problem`, `Fix`, `Refs` stay in the members' own files; the parent does not duplicate them. The parent's level is the maximum over its members.
- Only the bundle slug goes into the `NEXT.md` Queue. `start-task` makes one branch and one `tasks.md` whose phases are the members, each with the `verify` from its entry.
- On closure, `git rm` the parent and all member entries (`sk-plan close <PARENT> <MEMBER>…`), and write one `DONE.md` line listing every closed slug.
- A member can still be taken alone — a bundle is a context optimization, not a lock. Remove it from the parent's list if you do.

### Owner Inbox

Everything waiting for the **owner's** action — not an agent's — is a view over marker lines, not a separate file. Entries stay where they are; the inbox is a query.

An item is an owner action item if at least one marker is present:

| Marker | Where | Example |
|---|---|---|
| `Trigger: owner ready` | `Status` tail or its own line of a Queue or catalog entry | `Trigger: owner ready.` |
| `Blocked-by: <external party>` | its own line (`Status` tail for bugs and debt) | `Blocked-by: payment provider approval` |
| the estimate contains `owner action` | the header's bracket tags | `[Low][Ops][main][~10min owner action] SLUG` |
| `Status: blocked` with a blocker outside the agent's reach | the `Status` field | `Status: blocked. Blocked-by: legal review` |
| `Waiting-on: <event or date>` | its own line | `Waiting-on: production data, check 2026-10-15` |

`Waiting-on:` is the opposite of a blocker on the "whose hands" axis: the obligation is alive, but the owner cannot unblock it by acting. List it; do not count it as unblocked.

A marker is read **in its position** — in the header's bracket tags, or at the start of its own line. A marker buried in prose is invisible to the detector and cannot be told from talk *about* the contract. A task that needs an owner action carries exactly one of the markers; without it the item is an orphan.

An entry is executable by an agent if and only if its `Status` token is `open` and every `Trigger:` it carries opens with the word `ready` (`owner ready`, `CEO ready`, and `fix X` are conditions, not lifted triggers). The query is `sk-plan list --kind bugs --live` plus a search of the markers (`sk-plan list --match 'Blocked-by:|Waiting-on:|Trigger:'`); keep one detection script per project rather than three copies of a grep.

| Event | Action |
|---|---|
| A task needs owner action | add a marker, at the latest in `finalize` Phase 1 |
| A task is deferred on the owner or a third party | file it in `entries/backlog/` with `Blocked-by:` and `Status: blocked` |
| The owner acted | re-claim with `start-task`, or run `finalize` if the action was the closure |
| More than 5 unblocked items | no new roadmap pulls until the inbox is back to 5 or fewer |
| An item waits more than 14 days | the periodic review re-decides: keep waiting, drop, or escalate |

Read the inbox at `start-task` before choosing from the Queue, and in the periodic review.

### Record = Action

Records that wait on a measurement (a `⏰` line in `NEXT.md`, an item of `PENDING.md`) carry a fork `<outcome> ⟹ <action>`; the full rule is in `workflow.md` § Record = Action and the form is checked by `sk-check-record-action`. In `PENDING.md`, a registry-A record is a block starting `> 📌` up to the next `> 📌` or a line without `>`; a registry-B record is a second-level item `  - ` with its continuation lines indented by 4 or more.

## Completion Rules

The default pipeline tail is:

```text
finalize -> merge-to-main -> done
```

| Phase of `finalize` | Purpose |
|---|---|
| Phase 1: docs | update documentation, release notes, or knowledge artifacts affected by the task; set owner inbox markers |
| Phase 2: closure | confirm checks, capture follow-ups, write `DONE.md`, `NEXT.md`, `ROADMAP.md`, remove closed catalog entries, archive the workspace, sync with the integration branch |

Before `finalize` Phase 1:

- `tasks.md` reflects real progress.
- Deviations from `Spec.md` are recorded in `Spec.md` or `tasks.md`.
- The Definition of Done checks are complete, or skipped checks have explicit reasons.
- Follow-ups from research, review, and testing are filed in the catalog.

During `finalize` Phase 2, on the task branch:

- `DONE.md` receives a closure line.
- `NEXT.md` is cleared of the completed WIP line.
- Closed entries are removed from the catalog (`sk-plan close`).
- `<tasks_dir>/<slug>/` moves to `<tasks_dir>/archive/<slug>/`.
- The branch is synced with the integration branch as the last step.

Before `merge-to-main`: closure has run on the task branch; the branch is up to date with the integration branch; quality gates passed, or the remaining risk is explicitly accepted. `merge-to-main` writes no planning files.
