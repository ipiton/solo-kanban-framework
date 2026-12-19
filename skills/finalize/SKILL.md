---
name: finalize
description: "Finish a tested task: update docs, close the task on its branch (DONE line with a closes: declaration, entry archive, debt and bug registration, owner inbox, NEXT), commit. Use after testing, before merge-to-main."
argument-hint: "<task-slug> [--phase=docs-only|closure-only|sync]"
disable-model-invocation: true
allowed-tools: Bash(${CLAUDE_PLUGIN_ROOT}/bin/sk-addon:*)
---

# Finalize

Documentation phase plus closure phase, run in sequence on the **task branch**. After it the task is closed on paper and the branch is ready for `/solo-kanban:merge-to-main`.

## Project add-on

!`"${CLAUDE_PLUGIN_ROOT}/bin/sk-addon" finalize`

Steps in the project add-on extend this skill; where the add-on names a step, apply it at that step. If the line above is a literal command, shell execution is disabled: tell the user that the project add-on was not loaded.

Input: all task artifacts (after `/solo-kanban:testing`). Output: updated docs, archived task workspace, closure line in `${user_config.planning_dir}/DONE.md`, debt and bug entries, a clean commit.

`$ARGUMENTS`: task slug (empty: take it from the task marker `<git_dir>/task-slug` or the branch name) and an optional phase flag.

| Flag | Behaviour |
|---|---|
| (default) | Phase 1 (docs), then Phase 2 (closure) |
| `--phase=docs-only` | Phase 1 only; stop after Step 4 |
| `--phase=closure-only` | skip Phase 1 (docs were finalized in an earlier session) |
| `--phase=sync` | only Step 13 (re-sync with the integration branch) and push. `merge-to-main` sends you here when its merge hits a conflict |

Rules of the skill:

- Do not ask clarifying questions you can answer from repository state; a fork without a user must STOP and put the question in the final report.
- Do not skip steps because the change is small.
- Every found issue or idea must land in a planning artifact. A finding that exists only in chat is lost with the session.
- Pace: each extra turn re-reads the whole context. Batch independent reads into one command, do not re-read files already in context.
- Honesty: state each claim in the report as fact (verified by a command or file you opened), inference or hypothesis. "Merged" and "released" are different claims; this skill produces neither.

## Context loading

1. Detect the task: slug from the marker/branch; read the WIP section of `${user_config.planning_dir}/NEXT.md`; task folder `${user_config.tasks_dir}/<slug>/`.
2. Read `requirements.md`, `research.md` (if any), `Spec.md`, `tasks.md`, `review-findings.md` (if review-fix or testing wrote one).
3. List changed files: `git diff ${user_config.integration_branch}...HEAD --name-only`.
4. Read the project's rules (AGENTS.md / CLAUDE.md) only for the gates you will run in Step 6.

---

# Phase 1: Documentation

## Step 1: Documentation audit

Decide what the diff makes stale or missing, and report counts:

- new or changed API endpoints (request, response, errors, auth);
- new or changed data models or schemas;
- new components or modules needing usage notes;
- new configuration or environment variables;
- breaking changes (need migration notes);
- architecture changes (README / architecture doc).

## Step 2: Stale reference scan (mandatory when code changed)

The compiler catches broken imports in code. It does **not** catch references to removed or renamed things in docs, CI configs, build files and runbooks. This step closes that blind spot. Skip only when the task touches no code.

1. **Collect identifiers** from the diff and `tasks.md`: removed/moved paths, renamed functions/types/tables/endpoints/env vars, removed build targets, CI jobs, CLI commands.
2. **Grep the whole repository** (docs, project memory notes, rules, build files, CI configs) for each identifier. A search by meaning in project memory, if the project has one, is a supplement, not a replacement for grep.
3. **Classify every hit**; do not just skim:

| Category | Action |
|---|---|
| Active documentation | update, or mark deprecated |
| Planning files (current-state references) | update |
| Historical records (archives, DONE entries, changelog history) | leave untouched |
| Build files / CI | remove dead targets and jobs |

4. **Fix**: a runbook entirely about removed code gets `status: deprecated` plus a notice; single lines are removed or updated; stale numbers refreshed; dead blockers/TODOs marked resolved.
5. Report: identifiers checked, hits (active/historical), docs updated, docs deprecated, CI/build edits.

## Step 3: Docs and code comments

- Update API/schema/config docs from the **final** `Spec.md` contracts (cross-check accuracy).
- Add comments only where they explain WHY (non-obvious framework behaviour, workarounds, known limitations with a reference); no comments on self-explanatory code, no redundant annotations; keep them to 1-2 lines.
- If architecture changed, update the architecture doc minimally: new modules, changed data flows, new integrations.

## Step 4: Changelog

Add an entry under the unreleased/current section of `CHANGELOG.md` (Added / Changed / Fixed), cross-referenced with the goals in `requirements.md`. Put the task slug in the entry's first line. Add the bullet under an **existing** heading of the same type; never create a second `### Fixed` in one version section.

> Stop here for `--phase=docs-only`: report Phase 1 and exit.

---

# Phase 2: Closure

## Fail policy

| Step | Severity | On failure |
|---|---|---|
| 5 sync | blocking | STOP: conflicts block closure |
| 6 quality | blocking | STOP: failing tests or build block closure |
| 7 cross-ref | warning | note what was found |
| 8 debt | warning, **except 8d** | 8d (outcome of every follow-up) is never skipped: without it items are lost |
| 9 archive | warning | continue, fix by hand later |
| 11 planning | blocking | STOP: without a closure line the merge refuses |
| 12 commit | blocking | uncommitted work = unclosed task |
| 13 re-sync | blocking | a conflict is never committed without a collapse check |

## Step 5: Sync

Merge the integration branch into the task branch so conflicts surface now, not at merge time, and so the gates run on the merged result.

```bash
git fetch --all     # skip if the repository has no remote
git merge ${user_config.integration_branch}     # or origin/${user_config.integration_branch}
```

Resolve conflicts here and report what was resolved. In a planning file keep **both** sides and run the collapse check (see `references/closure-line.md`, "Slug-set check"). Look for divergence that matters (new dependencies, changed rules, migrations).

## Step 6: Quality gates

Run **after** Step 5 (the merge may bring code). Use the project's documented gate command (`make quality-gates` or equivalent); otherwise lint/static analysis + tests, plus type-check + build for frontend code. If the project records a "last green gates" stamp and only documentation changed since, the gates may be skipped; say so in the report with the stamp reference. Also validate against the project's architecture/security rules for the changed areas, and check that commits follow the convention (conventional commits unless the project says otherwise).

Report:

```
Quality gate: lint / tests / type-check / build / architecture rules / commit format -- pass or fail each
Issues: 1. [issue] -> [status]
```

## Step 7: Delta, cross-reference, follow-ups

**Delta extraction** (internal, feeds Steps 8, 10 and the report): what changed (1-3 bullets); what was simplified (0-2, or "no simplification"); new debt or follow-ups (0-3); lessons learned (1).

**Cross-reference** (warning): did the task incidentally resolve existing entries (bugs, backlog ideas, debt)?

```bash
sk-plan list --kind bugs --kind backlog --kind tech-debt --live --match '(?i)<keyword>'
```

The first column is the slug. For each resolved entry, remove it with `sk-plan close <SLUG>...` (not a bare `git rm`): it does the `git rm` and prints the **start of the DONE line** (`closes: ... -- epic: ... --`) that Step 11 uses. After a bare `git rm` the `Parent` field, and with it the epic, is no longer readable. Policy: resolved = removed; `DONE.md` is the single record of closed work. Report `Cross-reference: N items removed` or `0 items (clean)`.

## Step 8: Debt, bugs, follow-ups

### 8a-8c. Collect and register

- Every unchecked `- [ ]` in `research.md` "Follow-ups" and in `review-findings.md` (the whole file).
- Technical debt, architectural recommendations and improvement ideas from the delta.

Classify each as tech debt, backlog or bug and create **one file per entry**:

| Kind | Path | Template |
|---|---|---|
| tech debt | `${user_config.planning_dir}/entries/tech-debt/<SLUG>.md` | `${CLAUDE_PLUGIN_ROOT}/templates/entries/tech-debt.md` |
| backlog idea | `${user_config.planning_dir}/entries/backlog/<SLUG>.md` | `${CLAUDE_PLUGIN_ROOT}/templates/entries/backlog.md` |
| bug | `${user_config.planning_dir}/entries/bugs/<SLUG>.md` | `${CLAUDE_PLUGIN_ROOT}/templates/entries/bug.md` |

Give each a priority (critical = next task; medium = 1-2 months; low = watchlist) and a concrete fix suggestion. The boundary between bug and debt: a reproducible defect is a bug; a structural weakness is debt; when unsure, follow the nearest sibling entry. **No found item may be lost.** Before creating an entry, search for a duplicate by meaning (not only by slug) and extend an existing entry rather than adding a neighbour.

If an item waits on the owner (a decision, an external account, money), mark it for the **owner inbox**: put `Blocked-by: <party>`, `Waiting-on: <event or date>` or `Trigger: owner ready` on its own line in the entry, and do not just mention it in chat (see `docs/artifact-contract.md` "Owner Inbox").

### 8d. Mark the outcome of every item (mandatory)

Each `- [ ]` from `research.md` and `review-findings.md` gets an outcome **after an arrow in its own text**:

- `` -> `SLUG` ``: the slug of the entry under which it was actually registered (an existing duplicate entry counts: write that entry's slug);
- `-> not carried over: <reason>`: handled inside the task, or out of project scope;
- done in the task: mark `[x]`, no arrow.

Only a slug **immediately after** the arrow counts; a slug mentioned as context does not prove a transfer. Likewise every `heavy:T<n>` finding from `review-fix` and every new debt declared in the DONE line must name a **live** entry. Verify by hand before committing:

```bash
sk-plan show <SLUG>      # exit 0 = the entry exists; exit 2 = unknown slug
```

Mark outcomes **before** archiving: the file moves to the archive with its marks.

## Step 9: Archive

1. **Duplicates**: `ls ${user_config.tasks_dir}/ ${user_config.tasks_dir}/archive/ | grep -i <prefix>`; archive an overlapping duplicate folder alongside the main one and report it.
2. **Slot taken**: if `${user_config.tasks_dir}/archive/<slug>/` exists (archive of an earlier slice of the same entry), archive to `${user_config.tasks_dir}/archive/<slug>-vN` with the smallest free N >= 2; `mv` into an occupied slot would silently nest the folder. Do not re-issue `review-verdict.json` in a `-vN` slot; its `slug` field stays the task slug without the suffix.
3. Move the task and remove the task marker (it arms the review-gate hook; a stale marker in a long-lived tree yields a false "identity ambiguous" on the next task):

```bash
git mv ${user_config.tasks_dir}/<slug> ${user_config.tasks_dir}/archive/<slug>
rm -f "$(git rev-parse --absolute-git-dir)/task-slug"
```

Before moving, make sure the final versions are in place: `requirements.md`, `Spec.md` (document deviations from the plan there), `tasks.md` with all checklists `[x]`.

## Step 10: Summary report

Print: phase 1 results (docs, comments, architecture, changelog, stale references checked/fixed); phase 2 results (task in 1-2 sentences, tests, lint, gates ran or skipped, planning updated: entries removed, new debt entries, new bug files); tech debt found by priority; the pipeline line ending in `finalize -> merge-to-main`.

## Step 11: Planning in the branch (blocking)

The closure record and the queue are written **here, on the task branch**, and reach the integration branch with the merge. `merge-to-main` does not judge, it only verifies the record exists.

1. **DONE.md closure line**, under the current month heading of `${user_config.planning_dir}/DONE.md` (create `## YYYY-MM` if absent):

```
- YYYY-MM-DD — closes: `SLUG`[, `SLUG`] — epic: `EPIC`[, `EPIC`] — (Stream / type) Title — short outcome and how it was verified
```

   - Start of the line up to `epic: ... — ` comes from the `sk-plan close` output (Step 7), not from memory. No epic: `epic: —`.
   - Separators are the **em dash** ` — ` (U+2014), not `-` and not an en dash. A line `- DATE - closes:` is not a closure record (violation `decl-sep-not-em-dash`).
   - The `closes:` declaration directly after the date is the contract of the line: oracles read closure **only** from it. Declare the IDs of catalog entries closed **entirely** by this branch (slugs in backticks, comma-separated). A slice of an epic, an axis of an entry, a partial closure, a spike, a report, ad-hoc work outside the catalog: `closes: —` (and `—` is never mixed with slugs).
   - The line states what was **verified and by what**, not only what was done.
   - It must be a line **added by the diff of this branch**: editing an existing line does not count.

2. **NEXT.md**: remove the task from WIP and Queue. Top up the Queue only per the project's queue policy (`${user_config.planning_dir}/NEXT.md` header); in the note record the tier of each added entry and what was rejected and why.

3. **ROADMAP.md**: update if the task closes a milestone.

4. **Slug-set check** in every planning file you changed: slugs before the edit (`git show ${user_config.integration_branch}:<file>`) minus slugs after = only the removed task. See `references/closure-line.md`.

5. **Duplicates among new catalog entries** (warning): `sk-dedup`. Exit 0 = no candidates; 1 = candidates, read **both** entries fully and decide (extend the old one and delete the new / set `DuplicateOf: <SLUG>` / keep because the subjects differ; a similarity score is not a verdict); 3 = an axis did not answer, which is **not** "no duplicates"; 2 = instrument failure, also not "clean". Record the outcome in `${user_config.tasks_dir}/archive/<slug>/dedup.md`: the `dedup:` line, the exit code and one line per candidate `<candidate> -> <decision>`.

6. **Record = action.** Any planning record that waits on a measurement, observation window or verification (NEXT items `- ⏰ ...`, pending-registry blocks) must state: why (which decision waits), the criterion (what is measured, the threshold), a fork `<outcome> ⟹ <action>` for **every** outcome, and the executor (who or what picks it up, on which trigger). Check the form with `sk-check-record-action` (all records) or `sk-check-record-action --staged` (changed records only; judges only form, not the meaning of the action). A measurement after which nothing changes is not a record.

7. **Owner inbox.** Anything that now waits on the owner carries a marker line (`Blocked-by:` / `Waiting-on:` / `Trigger:`) in its source entry (Step 8). Count unblocked owner items; if more than 5, say so in the report.

## Step 12: Commit

Staging hazards:

- Do **not** pass `git add` a path already moved by `git mv` (the old path no longer exists and a non-matching pathspec aborts the whole command without staging anything). Stage the archive path.
- `git add ${user_config.tasks_dir}/archive/<slug>` is mandatory even if the rename is "already staged": `git mv` stages the rename with the **old** blob; edits made before the move stay outside the index (status `RM`).
- Never suppress stderr of `git add` / `git commit`.
- One `git add` per group, or check each exit code. No `git add .`.

1. Stage: `CHANGELOG.md`, the doc files you changed, `${user_config.tasks_dir}/archive/<slug>`, and the planning files you changed (`DONE.md`, `NEXT.md`, `ROADMAP.md`, `entries/`).
2. **Pre-commit staging check**: the *second* column of `git status --short` must be blank for every intended file (`RM` is **not** staged):

```bash
git status --porcelain | awk 'substr($0,2,1)!=" " && substr($0,1,2)!="??"'    # empty = all staged
```

3. Commit: `docs(planning): finalize task <slug> -- archive, debt, closure`.
4. **Post-commit verify**: `git show --stat --oneline HEAD` must show content edits, not only renames with 0 insertions; `git status --short` must be empty. Otherwise STOP and commit the rest: uncommitted docs = unclosed task.
5. **Verify the closure line by tool**, on the range the merge will see:

```bash
sk-closure check --range ${user_config.integration_branch}...HEAD --require-closure
```

   Exit 0 = clean. Violations: `decl-sep-not-em-dash`, `decl-missing`, `decl-malformed`, `decl-dash-mixed` (fix the form); `closure-missing` (the range added no closure line); `decl-slug-still-open <SLUG> <file>` (an entry of a declared slug is still alive: run `sk-plan close <SLUG>` and compare the printed `epic:` segment with the line already written, or, if the closure is partial, declare `closes: —`). Exit 3 means the source was not read: a refusal, not "clean". Fix, commit, repeat.
6. Push only if the user asked for it or the project's workflow requires the branch to be on the remote. Never push to the integration branch.
7. Report: short hash, files captured, branch, tree clean, closure check result.

## Step 13: Re-sync (last step, blocking)

The integration branch may have moved since Step 5. Merge it again so the final merge is a plain fast-forward and conflicts are resolved here, by a model with context, not at merge time.

1. `git fetch` (if a remote exists) and `git merge ${user_config.integration_branch}`.
2. No conflicts: done (push only under the Step 12 rule).
3. Conflict: resolve as in Step 5. In a planning file keep **both** edits and run the collapse check: entry count after the merge is not lower than the larger parent's, and slug set = union of both sets minus the removed task.
4. Commit the merge and repeat from 1 (it may have moved again). Two attempts is the limit; then STOP with a report.

`--phase=sync` runs only this step.

## Next step

`/solo-kanban:merge-to-main`. If it reports `already_merged` with no closure line, the task was merged around finalize and is not closed: run a full finalize, then merge again.

## Done when

Observable signs, each checked by an artifact, an exit code or a file you opened:

- the stale-reference scan was done by grep over the whole repository and every hit classified;
- docs were edited wherever the diff made a claim false, including files the task did not touch;
- the DONE line states what was verified and by what, and was **added** by this branch (`git diff ${user_config.integration_branch}...HEAD -- ${user_config.planning_dir}/DONE.md`);
- `sk-closure check --range ... --require-closure` exits 0;
- slug set of planning files after Steps 11 and 13 = set before minus the removed task;
- every finding became a catalog entry with a slug, not a paragraph in a report;
- every record that waits on something has a fork and an executor;
- "merged" and "released" are reported as separate claims.
