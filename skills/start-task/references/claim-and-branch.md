# Claim and branch mechanics

Details for `start-task` Steps 0 and 3. Verify every command's output; do not assume.

## Sync (before reading NEXT.md)

`git checkout <integration branch>` only works in the tree that holds that branch. A session usually runs in a linked worktree where the branch is checked out elsewhere, and the command fails with "already used by worktree". That is the normal mode, so address the tree that holds the branch:

```bash
BASE=${user_config.integration_branch}
MAIN_WT=$(git worktree list --porcelain | grep -B2 "^branch refs/heads/$BASE\$" | sed -n 's/^worktree //p')
[ -n "$MAIN_WT" ] || echo "integration branch is checked out nowhere: resolve by hand"
git -C "$MAIN_WT" status --porcelain      # must be EMPTY: a merge changes that tree's files
git fetch origin "$BASE"
git -C "$MAIN_WT" merge --ff-only "origin/$BASE"
```

(Substitute the configured branch name literally; `${user_config.integration_branch}` is a plugin placeholder, not a shell variable.)

A refused `--ff-only` is not itself a failure: the local branch may carry unpushed commits from sibling sessions. Separate the sides with `git log --oneline origin/$BASE..$BASE` (yours) and `$BASE..origin/$BASE` (theirs). Both legitimate: merge normally with `git -C "$MAIN_WT" merge origin/$BASE`. Unclear: STOP.

A fresh integration branch does not make your own `NEXT.md` fresh. Selection reads the file in **your** tree, so after sync merge the integration branch into the session's branch, otherwise the queue is stale about other claims.

## Claim commit and fast-forward

`NEXT.md` was already edited (Queue to WIP). Commit it on the task branch, then fast-forward the integration branch through the tree that holds it, without switching branches in yours:

```bash
git add <planning_dir>/NEXT.md
git commit -m "chore(planning): claim task <slug> - move to WIP"
git -C "$MAIN_WT" status --porcelain      # must be EMPTY, else STOP: foreign work in that tree
git -C "$MAIN_WT" merge --ff-only "$(git branch --show-current)"
git -C "$MAIN_WT" push origin "$BASE"
```

- `git push . HEAD:<branch>` is not an alternative: git refuses to update a branch checked out in another tree.
- `--ff-only` is mandatory and its refusal is a signal. It passes exactly when the integration branch is still an ancestor of your branch, i.e. nobody claimed in between. On refusal: do not use `--no-ff` and do not force. Merge the integration branch into your branch, resolve `NEXT.md` keeping **both** edits (their claim and yours), retry. If their claim took the **same** task, drop yours and return to Step 1 for another one on the fresh queue.
- Push rejected as non-fast-forward means a race on origin. Do not force. In the tree with the branch: `git pull --rebase origin <branch>`, resolve `NEXT.md` keeping both edits, push again.
- What remains on the integration branch after the step is exactly the claim commit. The task branch continues from it; its later commits stay local to the branch until `merge-to-main`.

## Marker details

`sk-task-marker` resolves the path from the absolute git dir (per worktree, so sibling worktrees do not see each other's markers), checks the marker type on an opened descriptor without following symlinks, and writes through a temporary file. The marker lives outside the working tree, so it is not committed and needs no ignore rule. One tree is one task, so `--replace` is appropriate at `start-task`: a marker left by an earlier unfinalized task is stale by definition. `finalize` removes it when archiving.
