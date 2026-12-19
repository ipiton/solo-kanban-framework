---
name: cleanup-planning
description: "Remove tech-debt and bug catalog entries whose tasks are already closed in the closure journal, preserving entries whose closure is fake or partial. Use for periodic planning hygiene or before a strategy review."
argument-hint: "[--dry-run] [--no-commit] [--scope=tech-debt|bugs]"
disable-model-invocation: true
allowed-tools: Bash(${CLAUDE_PLUGIN_ROOT}/bin/sk-addon:*)
---

Placeholders in files under `references/`: `<planning_dir>` = `${user_config.planning_dir}`, `<tasks_dir>` = `${user_config.tasks_dir}`.

# cleanup-planning - drop closed entries from the live inventory

**Role:** planning hygiene auditor. **Arguments:** `$ARGUMENTS`

## Project add-on

!`"${CLAUDE_PLUGIN_ROOT}/bin/sk-addon" cleanup-planning`

Steps in the project add-on extend this skill; where the add-on names a step, apply it at that step. If the line above is a literal command, shell execution is disabled: tell the user that the project add-on was not loaded.

- `--dry-run`: preview only, write nothing, no commit
- `--no-commit`: apply the removal but leave it uncommitted
- `--scope=tech-debt` or `--scope=bugs`: limit to one catalog kind

Default: apply and commit, both kinds.

## Policy

- The tech-debt and bugs catalogs (`${user_config.planning_dir}/entries/tech-debt/`, `.../entries/bugs/`, one file per entry) are a **live inventory**, not a journal. The closure journal (`${user_config.planning_dir}/DONE.md` plus its monthly archives) is the record of what is closed.
- A closed entry is **removed whole** (`git rm` of its file), never marked `Status: done`. An empty entry file is rejected by `sk-plan validate`.
- The normal path removes the entry at closure time (`sk-plan close <SLUG>` on the task branch, see `/solo-kanban:finalize`). This skill sweeps up **leftovers**: entries the closing step missed, or that were closed by hand. Do not use `sk-plan close` here: it also prints a **new** closure line, and the line already exists.
- The journal is the source of truth for "closed", but a closure can be fake (nothing delivered) or partial (one slice of a bigger entry). Both are checked before deleting (Steps 4 and 5). When unsure, **preserve**: a needless warning is cheap, a silently deleted live debt is expensive and invisible.
- Never edit the journal, never rename slugs, never create closure lines.

## Preconditions

1. Run from the integration branch (`${user_config.integration_branch}`) or a docs branch that is up to date with it. A feature branch may hold an outdated journal and give false negatives. Check `git status`: the commit stages only catalog paths, but other uncommitted work must not mix in.
2. `sk-plan validate` exits 0. A broken catalog gives no trustworthy answer; fix it first (exit 1 = violations, 3 = source not read).

Use a scratch dir for the intermediate lists (`T=$(mktemp -d)`), not the repository.

## Step 1 - closed slugs

```bash
sk-closure closed > "$T/closed.raw"; echo "exit $?"
sort -u "$T/closed.raw" > "$T/closed.txt"
```

Read the exit code of `sk-closure` itself, not of a pipe (a pipe hides it). Exit 0 = closed set printed. Exit 1 = zero closures in a healthy window (then there is nothing to clean). Exit 3 = the journal could not be read: **stop**, because the later steps delete by absence of a match and a failed read looks like "nothing closed".

The closure rule lives in one place (`sk-closure`): a slug is closed when a canonical journal line `- YYYY-MM-DD - ...` without a withdrawal marker (`withdrawn`, `reopened`, `PHANTOM-CLOSURE`) declares it with `closes: SLUG` right after the date, or, for a legacy line without a declaration, when it is the first slug-shaped bold token. A slug in bold in the body of another line, or on a withdrawn/reopened line, is **not** closed. Do not re-implement this with grep.

## Step 2 - live slugs

```bash
sk-plan list --kind tech-debt --kind bugs --live > "$T/live.tsv"
sk-plan list --kind tech-debt --kind bugs --dead > "$T/dead.tsv"
cut -f1 "$T/live.tsv" | sort -u > "$T/live.txt"
cut -f1 "$T/dead.tsv" | sort -u > "$T/dead.txt"
```

With `--scope`, pass only the one `--kind`. Rows are `slug<TAB>kind<TAB>status<TAB>[tags]<TAB>title`; check each command's exit code (1 = broken catalog, no answer). Charters and umbrella entries that are not tasks never appear in the closed set; if the project keeps such entries, exclude them explicitly and say so in the preview.

## Step 3 - intersect

```bash
comm -12 "$T/closed.txt" "$T/live.txt" > "$T/cand-live.txt"
comm -12 "$T/closed.txt" "$T/dead.txt" > "$T/cand-dead.txt"
```

- `cand-live`: closed in the journal, still open in the catalog. The main candidates.
- `cand-dead`: entries already marked finished (`Status: done`) **and** confirmed in the journal. Drift; safe to remove.
- Entries marked done but **not** confirmed in the journal are left alone and only reported: their closure line may be missing, which is a finalize defect, not something to paper over.

**Sanity guard.** "Nothing to clean" must be proven, not assumed. If both sets are large (hundreds of lines) and the intersection is empty, treat that as a parsing failure, not a clean result: compare the token shape of the first lines of both files, pick one recent closure by reading the journal itself (not a sample from a file that rotates empty at the start of a month) and check it appears in `closed.txt`. Only then report "nothing to clean".

## Step 4 - authenticity of the closure

A journal line says a task is closed; git must show it delivered something. For every candidate, find the commit(s) that closed it (`git log --all --format=%H --grep=<slug> -i`, merge commits first, plus commits touching `${user_config.tasks_dir}/<slug>/` or `${user_config.tasks_dir}/archive/<slug>/`) and list the files they changed (`git diff <merge>^1 <merge> --name-only` for a merge, `git show --name-only` otherwise). Remove from that list the task's own workspace (`${user_config.tasks_dir}/<slug>/`, `.../archive/<slug>/`) and planning bookkeeping (`${user_config.planning_dir}/`).

- Anything left = a deliverable exists: the closure is authentic.
- Nothing left, or no closing commit found = **suspect** (phantom closure: only specs and notes were merged). **Preserve** with reason `closure delivered nothing outside the task workspace`.
- The closing change touched files, but none of the paths the entry itself cites (its `Where`/`Fix`/`Refs`-style fields) = **suspect**: closed at the wrong address. Preserve with reason `closure diff misses the paths cited by the entry`.

Skip this step only when the project has no code deliverables (docs-only repo); say so. Details and edge cases: `references/closure-checks.md`.

## Step 5 - completeness of the closure

A closure can be genuine and still close only one slice, leaving the entry open for a remainder. Read each candidate's `Status` field and body (`sk-plan show <SLUG>`). Preserve it when the **author's own prose** declares a remainder: words such as `partial`, `partially closed`, `remainder`, `stays open`, `remains open`, `not closed`, `slice N`, `phase A/B`, `follow-up open`.

Rules that keep this from degenerating:

- `Status: open` alone is **not** a signal: it is the normal state of a live entry, and a rule that preserved every open entry would be a silent no-op.
- Strip code spans and bare slugs before matching, so a cross-reference to `SOMETHING-PARTIAL-WORK` is not read as a declaration. Strip the preserve annotation written by an earlier run, or the check will read its own trace and latch forever.
- The keyword list can never be complete. The real safeguard is Step 6: the preview prints the verbatim `Status` of **every** entry about to be deleted, and the operator reads it.

The matcher and the annotation format are in `references/closure-checks.md`.

## Step 6 - preview (always)

```
-- Cleanup candidates --
tech-debt entries: N   bugs entries: K   drift (done + confirmed): D
Preserved - closure delivered nothing / wrong address: P
Preserved - partial closure: PC
Total to remove: T

To delete (verbatim Status shown, read it):
  [tech-debt] SLUG-1  Status: open
  [bugs]      SLUG-2  Status: (no Status field)
Preserved (verify before the next cleanup):
  SLUG-X  - <reason>
```

`--dry-run` stops here.

## Step 7 - apply

- Delete: `git rm -q -- ${user_config.planning_dir}/entries/<kind>/<SLUG>.md` for each entry to remove (`sk-plan show <SLUG>` prints the path and full text; read it before deleting if the Status line looked unusual).
- Preserve: do not delete. **Append** the marker to the existing `Status:` line (never add a second Status line: parsers read the first one and a second would shadow the real status):
  `Status: open (preserved by cleanup: <reason>; verify before re-cleanup)`. Do it once only; if the marker is present, leave it.
- Never touch the journal or other entries.

## Step 8 - verify

1. `sk-plan validate` exits 0.
2. Re-run Step 2 and confirm every removed slug is gone and every preserved slug is still present. A removed slug that is still listed means the entry had an unusual form: **stop, undo the removal of the affected paths, report.** Do not commit a half-applied cleanup.
3. `git diff --cached --stat` shows only catalog paths.

## Step 9 - commit and report

Unless `--no-commit`: stage with `git add -A -- ${user_config.planning_dir}/entries/` (`-A` is required: removals are deleted files) and commit one atomic commit:

```
perf(planning): remove <T> closed entries from tech-debt and bugs

Removed: <SLUG-1>, <SLUG-2>, ...
Preserved: <SLUG-X> (<reason>)
```

List every removed slug in the message so the removal is reversible by reading history. Planning-only commits may go straight to `${user_config.integration_branch}`; any other path in the diff means stop and use a branch.

Report: sources scanned and number of closed slugs; live entries per kind; removed (per kind); drift removed; preserved with reasons (print `0 preserved` explicitly if none); commit sha. Follow-ups for preserved entries: finish the remainder, or confirm the closure and delete the annotation by hand.

## Non-goals

- Does not edit or rotate the closure journal and does not create closure lines (that is `/solo-kanban:finalize`).
- Does not treat bold text as a closure, or `Status: open` as a remainder.
- Does not delete entries marked done without journal confirmation.
- Does not reopen or re-implement preserved tasks; it keeps and labels them.
- Does not use agent logs or "fake done" events as a preserve signal (present in many legitimate closures; far too noisy), and does not grep the task spec for symbols (cannot tell created symbols from used ones).

## Anti-patterns

1. Running on a dirty tree or a stale feature branch.
2. Ignoring a "still present" result in Step 8: it means the parser missed a form.
3. Mixing the cleanup commit with other work; keep the hygiene pass atomic.
4. Trusting an empty intersection without the sanity guard.
5. Hiding a read failure behind a pipe: always read the exit code of `sk-closure` and `sk-plan` themselves.

## Exit conditions

- **Success:** entries removed, verify clean, commit created.
- **No-op:** proven empty intersection, report "nothing to clean".
- **Error:** residual entries after removal, unreadable journal, or invalid catalog: no commit, report the slugs and ask for manual inspection.
- **Aborted:** `--dry-run`: preview only.

## Done when

- the closed x live intersection was built by slug and each candidate was confirmed by reading both records
- closure authenticity was checked against git for every candidate (or skipped with a stated reason)
- partial closures were recognised and not deleted
- removed entries are named in the commit message
- slugs not found in the catalog were checked for aliases before anything was deleted
