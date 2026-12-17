---
id: <TASK-ID>
slug: <slug>
stream: <stream>
type: <bug|feature|refactor|tech-debt|docs|hotfix>
artifact: research-pack
status: draft
created_at: <YYYY-MM-DD>
updated_at: <YYYY-MM-DD>
---

# Research Pack - <Task Title>

## 0) TL;DR (5 lines at most)
- Deciding: <1 line>
- Found: <the key fact or constraint>
- Chose: <option A/B>
- Risks: <1-2>
- Next step: -> /solo-kanban:spec

## 1) Questions (what had to be found out)
1. ...
2. ...

## 2) Findings (facts, not opinions)
- **Codebase:** <what already exists, where, which files/endpoints>
- **Constraints:** <limits, SLOs, compatibility, security>
- **Unknowns:** <what is still unknown>

## 2a) Prior art (required, 5 lines at most)
- <source> -> <what they do> -> adopt / do not adopt, and why
<or: `Skipped: internal-only | already-covered (<link>) | no-hits (<queries>)`>

## 3) Options (2-3 options)

`Generation:` <single-pass | parallel (minimal-diff, reuse-first, reversibility)>
<If parallel and the lenses converged, record it as a fact: "N/M lenses converged on X".
Convergence is an observation, not a confirmation of the choice.>

### Option A - <name>
**Pros:** ...
**Cons:** ...
**Cost/Risk:** low/med/high
**Notes:** ...

### Option B - <name>
**Pros:** ...
**Cons:** ...
**Cost/Risk:** low/med/high
**Notes:** ...

## 4) Decision (what we chose and why)
**Chosen:** Option A
**Why:** 2-4 bullets (tie to requirements: goal, DoD, constraints)

## 5) Spec Inputs (what MUST end up in Spec.md)
- API/Contracts: ...
- Data model/migrations: ...
- Rollout/rollback: ...
- Observability: ...
- Security/ownership/permissions: ...

## 6) References
- Files: `path/...`
- Docs: `docs/...`
- Links: ...

## 7) Evidence (only what cannot be re-obtained)

A directory `evidence/` next to this file. Create it **only if** there is a premise of class
`measured`; otherwise do not create it.

One rule: put here what **cannot be re-obtained from the repository**.

| Put here | Do not put here |
|---|---|
| Output of live commands (production queries, API calls, log queries) | File contents from the repo - git has them |
| Benchmark numbers, before/after measurements | Reasoning and conclusions - sections 2-4 hold them |
| Excerpts of external pages (provider docs, end-of-life notices) | A bare link with no captured text - it will rot silently |
| Output of evaluation and sub-agent runs | Screenshots without a text transcription |

Every file starts with a provenance line: the date taken and the command or URL.

- `evidence/<name>.md` - <what it is, how and when it was taken, which premise it supports>
