---
name: merge-to-main
description: "Mechanically merge a finalized task branch into the integration branch with plain git: pre-flight, sync, gates, fast-forward, verify the closure line landed. Never pushes unless asked. Use after finalize."
argument-hint: "[<task-slug>] [--dry-run]"
disable-model-invocation: true
allowed-tools: Bash(${CLAUDE_PLUGIN_ROOT}/bin/sk-addon:*)
---

# Merge to the integration branch

Mechanical merge of a branch that `/solo-kanban:finalize` has closed. **There is no judgement here**: DONE, NEXT, ROADMAP and conflict resolution belong to `finalize`. This skill checks that the closure exists, merges, and verifies the result.

## Project add-on

!`"${CLAUDE_PLUGIN_ROOT}/bin/sk-addon" merge-to-main`

Steps in the project add-on extend this skill; where the add-on names a step, apply it at that step. If the line above is a literal command, shell execution is disabled: tell the user that the project add-on was not loaded.

Execute the steps directly; do not turn the skill into a question. A refusal at any step **is the result of this skill**: report the reason and the next action, then stop. Do not fix files, do not work around a failed check, do not retry with different options.

`$ARGUMENTS`: optional task slug (default: from the task marker or branch name) and `--dry-run` (run Steps 1-3 and report the plan without merging).

Target branch: **`${user_config.integration_branch}`**, always. Another target only if the user names it explicitly.

## Step 1: Pre-flight (read-only)

```bash
ROOT=$(git rev-parse --show-toplevel)
BRANCH=$(git -C "$ROOT" branch --show-current)
git -C "$ROOT" status --short          # must be empty
git -C "$ROOT" worktree list           # where the integration branch is checked out
```

Refuse (report `reason` and `next`) when:

| Check | Refusal | next |
|---|---|---|
| `BRANCH` is empty (detached) or equals `${user_config.integration_branch}` | nothing to merge | switch to the task branch |
| the working tree is not clean | unfinished work | commit or stash it (finalize Step 12) |
| the slug argument disagrees with the branch's task (`${user_config.tasks_dir}/archive/<slug>/` absent from the branch diff) | wrong branch or slug | pass the right slug; do not retry without it |
| `${user_config.tasks_dir}/<slug>/` still exists (not archived) | task not finalized | `/solo-kanban:finalize` |
| the branch is already contained in the integration branch (`git merge-base --is-ancestor HEAD ${user_config.integration_branch}`) | `already_merged`: nothing changed. If no closure line exists, the task was merged around finalize and is not closed | `/solo-kanban:finalize` |
| the review verdict is not a pass: `${user_config.tasks_dir}/archive/<slug>/review-verdict.json` (or the live path) lacks `gate: pass` for a task that required review | review gate not passed | `/solo-kanban:deep-review` / `review-fix` |
| the closure check fails (below) | closure missing or malformed | `/solo-kanban:finalize` |

Closure check, run on the range the merge will add:

```bash
sk-closure check --range ${user_config.integration_branch}...HEAD --require-closure
```

Exit 0 is required. Exit 1 lists violation codes (`closure-missing`, `decl-slug-still-open`, `decl-missing`, ...): refuse with `next: /solo-kanban:finalize`. Exit 3 (source not read) is a refusal, never "clean".

If the project has a remote, run `git fetch` first so the comparison is against the current integration branch.

## Step 2: Sync, then gates (on the merged result)

1. Merge the integration branch **into the task branch** (never the other way first):

```bash
git merge ${user_config.integration_branch}      # or origin/${user_config.integration_branch}
```

   Conflict: this skill does not resolve it. Report the conflicting files and `next: /solo-kanban:finalize --phase=sync` (finalize resolves conflicts and runs the collapse check on planning files). Stop. Do not `git merge --abort` silently if the user may want to inspect; say that you aborted or left the merge in progress.

2. Run the project's gate command (as documented in its AGENTS.md or CLAUDE.md; `make quality-gates` or equivalent). The orchestrator runs it itself and reads the exit code; a subagent's "green" is a claim, not evidence. If it fails: report which gate and stop; do not fix here.

3. If the sync merge brought new commits, re-run the closure check from Step 1: the merge must not have collapsed or dropped the DONE line.

`--dry-run`: report what Steps 1-2 found and what Step 3 would do, then stop.

## Step 3: Merge into the integration branch

Prefer a fast-forward: after Step 2 the task branch contains the integration branch, so the merge is trivially fast-forwardable unless the integration branch moved again.

Find where the integration branch lives:

- Checked out in another worktree (see `git worktree list`) at path `<W>`: do the merge there, with absolute paths: `git -C <W> merge --ff-only <BRANCH>`.
- Not checked out anywhere: `git switch ${user_config.integration_branch}` in a tree you may switch, then `git merge --ff-only <BRANCH>`; or update the ref without switching: `git fetch . <BRANCH>:${user_config.integration_branch}` (fast-forward only).

`--ff-only` fails because the integration branch moved: go back to Step 2 (at most **two** rounds, then stop with a report). If the project's convention requires a merge commit, use `git merge --no-ff <BRANCH>` instead of `--ff-only`, with a conventional-commit message; do not decide this on your own, follow the project's rules.

The main-branch hook blocks **edits** on the integration branch outside planning paths. A `git merge` is not an edit through the tool, but if the hook still blocks something, run the missing step; never bypass it.

**Never push** unless the user asked for it in this conversation. If they did: `git push <remote> ${user_config.integration_branch}`; if the push is rejected, report it and stop (no force, no retry with other options, no rewriting history).

## Step 4: Verify the result (claims need evidence)

Check each of these by command and report the output, not your expectation:

```bash
git -C <W> log --oneline -3                                  # the merged tip is the branch tip
git -C <W> merge-base --is-ancestor <BRANCH> ${user_config.integration_branch} && echo contained
sk-closure closed | grep -i <SLUG>                           # the slug is closed ON the integration branch (run in <W>)
git -C <W> ls-tree -d ${user_config.integration_branch}:${user_config.tasks_dir}/archive/<slug>   # archive landed
```

If the task declared `closes: —` (no slug), verify instead that the DONE line added by the branch is present on the integration branch: `git -C <W> diff <pre-merge-tip>..${user_config.integration_branch} -- ${user_config.planning_dir}/DONE.md` shows the added line.

A missing closure line after the merge is a failure to report prominently, not a detail.

Optional cleanup, **only when the user asked** or the project's workflow says so: delete the merged local branch with `git branch -d <BRANCH>` (safe delete: refuses if unmerged). Removing the worktree of the branch is the user's decision; offer it, do not do it unasked.

## Step 5: Report

```
# Merge Report -- <slug>
Result: merged | already_merged | refused | conflict | dry_run  -> ${user_config.integration_branch}
Branch: <branch> @ <worktree>
Gates: <command> exit <N>
Closure on integration branch: yes | no (evidence: <command output>)
Pushed: no (not requested) | yes (<remote>) | rejected (<reason>)
Branch deleted: no | yes
[when not merged] Reason: <reason>
[when not merged] Next: <next step>
```

Distinguish claims: "merged locally" is not "pushed", and neither is "released". Report only what the commands above showed.

## Done when

- the closure check passed before the merge and the slug (or the DONE line) is verifiably on the integration branch after it;
- gates were run by this skill on the merged result and their exit code is in the report;
- nothing was pushed, deleted or force-moved without the user's request;
- on any refusal the report names `reason` and `next` and the tree was left as found (or the state is stated explicitly).
