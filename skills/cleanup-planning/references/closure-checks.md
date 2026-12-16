# Closure checks: authenticity and completeness

Detail for Steps 4 and 5 of `/solo-kanban:cleanup-planning`. Principle for both: **conservative preserve**. A false preserve costs one warning; a false delete silently erases live debt that nobody will look for again.

## Authenticity (Step 4)

Why: the journal records that a task closed; it does not prove that code or docs changed. An agent or a hurried merge can close a task whose branch carried only `${user_config.tasks_dir}/<slug>/` notes (spec, research, plan) and zero deliverables.

Signal: **the contribution of the whole branch**, not the single closing commit. Real work often sits in a separate earlier commit while the "closing" commit is empty, so a single-commit heuristic produces false positives.

Procedure per candidate `<slug>` (lowercase for paths):

```bash
# 1. closing change(s): merges first, then commits mentioning the slug
git log --all --format='%H %P' --grep="<slug>" -i
# 2a. merge commit (two parents): everything the branch brought in
git diff --name-only <parent1> <merge>
# 2b. non-merge commits: files per commit
git show --name-only --format= <sha>
# 3. subtract the task workspace and bookkeeping
#    ${user_config.tasks_dir}/<slug>/   ${user_config.tasks_dir}/archive/<slug>/   ${user_config.planning_dir}/
```

Verdict:

| Remainder after subtraction | Verdict |
|---|---|
| non-empty | authentic: eligible for removal |
| empty | **phantom**: preserve, reason `closure delivered nothing outside the task workspace` |
| no closing commit found | **unknown**: preserve, reason `no closing commit found` |

Second axis, **address**: even with a non-empty diff, the entry may have been closed by a change in the wrong place. Take the file paths the entry cites in its own fields (`Where`, `Fix`, `Refs` and similar; see `sk-plan show <SLUG>`). If the closing diff touches none of them, preserve with reason `closure diff misses the paths cited by the entry`. Entries that cite no path skip this axis.

Do not use as a signal: agent event logs or "fake done" flags (they appear in a large share of legitimate closures), or symbol-grep over the spec (specs mention both created and pre-existing symbols).

Fail-wide rule when bounding a git search window by date: derive the start from the earliest closure date among the candidates minus a safety margin (about 7 days); if any candidate has no date, search the whole history. A window that is too narrow leaves a candidate unchecked, which is the dangerous direction.

## Completeness (Step 5)

Why: a closure can be real and close only a slice. An entry intentionally left open for a remainder explains itself in prose, because its author wrote it for a human. A forgotten entry of a finished task looks like any other `Status: open`.

Matcher (case-insensitive), applied to the `Status` value and then to the entry body, **after stripping** (a) any `preserved by cleanup ...` annotation, (b) backtick code spans, (c) bare slugs (upper-case tokens joined by hyphens):

```
partial|partially|remainder|remaining work|stays open|remains open|not (yet )?closed|
slice [0-9A-Z]+|phase [A-Z0-9]|follow-?up (is )?open|only (the )?first
```

A hit means preserve with reason `closure is partial - entry declares a remainder ("<match>"), <file>`.

The list is open-ended by construction. Its safety net is the Step 6 preview, which prints the verbatim `Status` of every deletion candidate. If a phrase the matcher missed shows up there, preserve the entry by hand and consider adding the phrase here.

Why stripping matters: without (a) the matcher reads its own earlier annotation (which contains "partial") and keeps the entry forever even after the remainder was finished; without (b)/(c) a cross-reference such as `SOME-PARTIAL-WORK-FIX` reads as a declaration.

## Annotation format

Append to the existing first `Status:` line; never insert a second one:

```
Status: open (preserved by cleanup: <reason>; verify before re-cleanup)
```

Idempotent: if `preserved by cleanup` already appears in the entry, do nothing. If the entry has no `Status` field, add one after the last non-empty line of the entry body (not after the trailing blank line, which would split the entry).
