---
id: <TASK-ID>
slug: <slug>
stream: <stream>
type: <bug|feature|refactor|tech-debt|docs|hotfix>
status: active
created_at: <YYYY-MM-DD>
updated_at: <YYYY-MM-DD>
based_on:
  - requirements.md
  # - research.md  # if it exists
  # - Spec.md      # required for non-docs tasks
---

# Implementation Plan: <Task Title>

**Based on:** requirements.md / research.md / Spec.md  
**Date:** <YYYY-MM-DD>

## Touched Files
- `path/to/file` - <what changes>
- `path/to/test` - <which tests are added or updated (written in /solo-kanban:write-tests, after the review verdict)>

## Phase 1: <name>

> **Wave 1** - independent steps

- [ ] **1.1** <Concrete action> <!-- verify: <the project's check command for this step> -->
- [ ] **1.2** <Concrete action> <!-- verify: <the project's check command for this step> -->

> **Wave 2** - depends on Wave 1

- [ ] **1.3** <Concrete action> <!-- depends: 1.1, 1.2 | verify: <command> -->

**Phase check:** <a command or set of commands>

## Phase 2: <name>

- [ ] **2.1** <Concrete action> <!-- verify: <command> -->

**Phase check:** <a command or set of commands>

## Definition of Done
- [ ] All steps done, or explicitly marked blocked/skipped with a reason
- [ ] Success Criteria from `requirements.md` are covered
- [ ] Contracts from `Spec.md` are implemented, or deviations are recorded
- [ ] Tests for the changed behavior are added/updated
- [ ] The phase checks and the project's gate command pass
- [ ] Docs and planning files are updated if behavior or process changed
