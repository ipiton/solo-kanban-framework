---
id: <TASK-ID>
slug: <slug>
stream: <stream>
type: <bug|feature|refactor|tech-debt|docs|hotfix>
status: draft
created_at: <YYYY-MM-DD>
updated_at: <YYYY-MM-DD>
based_on:
  - requirements.md
  # - research.md  # if it exists
---

# Specification: <Task Title>

**Version:** 1.0  
**Status:** Draft

## Summary
<1-2 sentences: what changes and why.>

## Requirements Coverage
| Requirement / Criterion | Covered by |
|---|---|
| <criterion> | <section / component / test plan> |

## Current State
- **Code:** <existing files, components, endpoints, or "not applicable">
- **Data:** <tables/models, or "not applicable">
- **Tests:** <existing tests, or "not found">
- **Docs:** <relevant docs, or "not applicable">

## Design Premises
<!-- Statements about REALITY that the Target Design stands on: data distribution, consumers of a
     structure, event frequency, behavior of adjacent services. Not "what we will build", but
     "what must be true, or the design does not work". An empty table is acceptable only for
     docs-only tasks. -->

| Premise | Confirmed by | Class | If wrong |
|---|---|---|---|
| <statement about data / consumers / frequency> | <measurement, file:line, grep, production log> | measured / call-path-traced / code-read / assumed | <what breaks and how it will show> |

- **measured** - a number from production or a database, with the sampling window; raw data goes in `evidence/`
- **call-path-traced** - all consumers were found by searching the **whole** repository, not one service
- **code-read** - derived from reading code (a weak class for claims about runtime behavior)
- **assumed** - not checked. Every `assumed` premise must be repeated in `Open Questions`, or in `Rollout / Rollback` as a risk with a rollback plan

The class vocabulary is **closed**: the Class cell must name one of the four. Allowed spellings are
qualifications, highlights, sums of classes, and revisions, for example:

```
measured (window 07-12..08-04)     `measured` (small n)     **measured**
code-read + measured               ~~assumed~~ -> **measured**
~~measured~~ -> **refuted**
```

Do not invent a fifth name: under an unknown name a `measured` premise slips through unchecked. If none
of the four fits, that is a conversation about the vocabulary. Escape a vertical bar inside a cell
(`\|`): an unescaped one splits the row into columns and the class escapes any check.

## Target Design
<Short description of the target solution. It must be explainable in 5-7 sentences.>

## API Contracts
<!-- Delete this section only when not applicable. -->

### <METHOD> <path>
- **Auth:** <public/user/admin/internal>
- **Ownership:** <rule or not applicable>
- **Request:** `<type or JSON shape>`
- **Response:** `<type or JSON shape>`
- **Errors:** <400/401/403/404/409/500 behavior>

## Data Model / Migrations
<!-- Delete this section only when not applicable. -->

### Table: <name>
| Column | Type | Constraints | Notes |
|---|---|---|---|
| <column> | <type> | <constraints> | <notes> |

- **Migration:** yes/no
- **Rollback / forward-fix:** <strategy>

## Component Architecture
- `path/to/file` - <purpose/change>
- `path/to/other` - <purpose/change>

## Security Design
- [ ] Ownership validation required, or explicitly not applicable
- [ ] Input validation defined
- [ ] Sensitive data not logged
- [ ] Rate limiting considered
- [ ] Auth / permission path defined

## Invariants
- [ ] <what must not break>
- [ ] <backward compatibility / idempotency / fallback rule>

## Edge Cases
1. <scenario> -> <expected behavior>

## Impact Analysis
- **Affected modules:** <list>
- **Breaking changes:** none / <description>
- **New dependencies:** none / <description>
- **Risks:** <risk + mitigation>

## Rollout / Rollback
- **Rollout:** <steps or not applicable>
- **Rollback:** <steps or not applicable>
- **Feature flag:** <flag or not applicable>

## Observability
- **Logs:** <new/changed logs or not applicable>
- **Metrics:** <metrics or not applicable>
- **Alerts:** <alerts or not applicable>

## Deep Review
<!-- See docs/workflow.md `Deep Review`. When it runs, it goes after implement and before
     write-tests; the verdict lands in tasks/<slug>/review-verdict.json. -->

- **Required by the Step Matrix (type x size):** <yes | no>
- **Tests will be written (a test file or new test declarations):** <yes -> review is required | no>
- **Decision:** <"required" | "bracketed in the matrix, will run" | "bracketed in the matrix, skipped (reason: ...)" | "not applicable (docs)">

## Open Questions
- [ ] <Question, or "None">
