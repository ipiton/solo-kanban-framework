# plan-task --parallel (concurrent worktrees)

Use `--parallel` to scaffold concurrent **interactive** development: two or more independent slices needed at the same time, a feature blocked in review or CI while you start the next, or a spike beside the main task. Do not use it for a single-feature scope, for interdependent slices (plan sequentially), or when disk space is tight (each worktree is roughly a full checkout).

## Mandatory constraint checks (before creating any worktree)

1. **Branch isolation**: every slice gets its own branch (`feature/<slug>` per slice).
2. **No shared state**: slices must not modify the same files. Check overlap with `git diff <integration branch> --name-only` per slice. A shared file means the slices are serialized.
3. **Independent verification**: each worktree must run its own gates without blocking the others.
4. **Disk space**: check free space at the worktree location (`df -h`).

## Flow

1. Read `${user_config.tasks_dir}/<slug>/Spec.md` (or `requirements.md`).
2. Identify non-overlapping slices (for example: an API endpoint, an independent UI component, a documentation update). Each slice has its own slug and its own `tasks.md`.
3. For each slice: `git worktree add <path>/<slice-slug> -b feature/<slice-slug> ${user_config.integration_branch}`, then write `${user_config.tasks_dir}/<slice-slug>/tasks.md` inside that worktree. Run `sk-task-marker --replace "<slice-slug>"` from inside each worktree so its review gate is armed.
4. Report the parallel layout: per worktree the path, branch, slice description, and file list; the merge order (smallest and lowest risk first, later ones rebased if needed); and the cleanup commands (`git worktree remove <path>`) to run after merge.

## Anti-patterns

- The same file in two worktrees: a conflict at merge is guaranteed. Serialize.
- Inter-slice dependency (slice B needs slice A's API): not parallel.
- More than 3 worktrees: context switching defeats the purpose.
- Parallel branches living longer than about 3 days: merge or rebase them.

Each worktree is closed separately with its own `qa-check` and `finalize`.
