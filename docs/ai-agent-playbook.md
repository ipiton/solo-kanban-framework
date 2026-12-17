# AI Agent Playbook

Solo Kanban works best when an AI agent treats repository artifacts as the source of truth and chat as an execution channel. This is the short version of how an agent behaves inside the `solo-kanban` plugin; the detail is in [`workflow.md`](workflow.md), [`agent-policies.md`](agent-policies.md), and [`artifact-contract.md`](artifact-contract.md).

## Priority Order

1. The current instruction of the user.
2. The repository's own agent instructions (`AGENTS.md`, `CLAUDE.md`).
3. The Solo Kanban workflow, agent policies, and artifact contract.
4. General coding-style preferences.

If these conflict, obey the more specific and safer instruction.

## The Loop

```text
/solo-kanban:start-task  ->  research  ->  spec  ->  plan-task  ->  implement
   ->  [deep-review -> review-fix]  ->  write-tests  ->  testing  ->  finalize  ->  merge-to-main
```

Which steps a task needs comes from the **type x size** cell of the Step Matrix (`workflow.md`). The one rule to remember: **if the task writes a test file, `deep-review` runs first and must leave `review-verdict.json` with `gate: pass`** — a hook refuses test files until then.

## Before Coding

1. Read the repository's agent instructions.
2. Read `NEXT.md` (flow rules, WIP, Queue) and the owner inbox, then the active workspace `tasks/<slug>/`.
3. Read `requirements.md` (including the **Risk Profile**), then `research.md`, `Spec.md`, and `tasks.md` when they exist.
4. Inspect the current code before proposing changes. Delegate wide searches to a read-only sub-agent.
5. State assumptions when scope is ambiguous; stop and ask when it changes the solution.
6. If a new risk signal appears mid-task (security, migration, cross-domain reach), update the Risk Profile before going on: the required steps may grow.

## During Work

- Keep diffs scoped to the active task; do not silently widen scope or revert unrelated changes.
- Prefer existing project patterns over new abstractions.
- Validate at system boundaries: user input, external services, auth, permissions, migrations.
- Update `tasks.md` as you go and record deviations from `Spec.md` where they happen.
- Classify a failure before retrying it (`agent-policies.md` § Retry Policy); two failed gates in a row means stop and diagnose.
- Label what you say: fact, inference, or hypothesis (`agent-policies.md` § Honesty Rules). Verify before claiming "done".

## Step By Step

| Step | What the agent does |
|---|---|
| `research` | answers the questions that cannot be decided from memory; level 1-3 by the number of triggers; options with a `Generation:` line; records what it found, not what it hoped |
| `spec` | writes the **Design Premises** first (what must be true about reality, each with a class: `measured`, `call-path-traced`, `code-read`, `assumed`); never upgrades a class it did not earn |
| `plan-task` / `plan-improve` | steps small enough to verify, each with a `verify:` command; `--parallel` only for disjoint write scopes |
| `implement` | one step at a time: code, run its `verify:`, re-read the change; no test files here |
| `deep-review` | independent review of the diff against the spec's premises and the git history; the verdict goes through `sk-review-gate` into `review-verdict.json`, called from the tree of the branch under review |
| `review-fix` | fixes `fix` and `defer` findings in the same task; files in the catalog only heavy ones |
| `write-tests` | starts only when the verdict is `pass`; maps success criteria and invariants to tests; no tests that only confirm mocks |
| `testing` | the strongest practical checks for the changed area; reports skipped checks as skipped, never as passed |
| `qa-check` | read-only Definition of Done check, per item pass/warn/fail |
| `finalize` | Phase 1: docs and owner-inbox markers. Phase 2: follow-ups into the catalog, closure line in `DONE.md`, `NEXT.md`, archive, and a last sync with the integration branch — all on the task branch |
| `merge-to-main` | mechanical: merge, push, delete the branch; writes no planning files |

## Planning Hygiene

- A closed entry is **deleted** (`sk-plan close <SLUG>`), and a `closes:` line goes into `DONE.md`. Never comment entries out.
- Follow-ups are filed as catalog entries (`entries/bugs/`, `entries/tech-debt/`, `entries/backlog/`) in the canonical form; run `sk-plan validate` before committing planning files.
- A record that waits on a measurement carries a fork `<outcome> ⟹ <action>` and an executor.
- If the owner needs to do something, do not just say so in chat: put a marker (`Trigger: owner ready`, `Blocked-by:`, `Waiting-on:`) in the planning entry so the owner inbox shows it.
- Search the journals through `sk-planning-source`, not by path: it reads the current file and the archives, and tells "found nothing" from "could not read".

## Stop Conditions

Stop and ask the user when requirements are unclear, the task needs slicing, a security or data risk appears outside scope, a gate fails twice in a row, or merge conflicts need product judgment.
