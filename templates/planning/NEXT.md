# NEXT

Queue and WIP are the current source of truth for task selection. Selection rules live in one place:
the plugin docs, `docs/workflow.md` section Queue Policy (severity ladder, eligibility, replenishment); do not copy them here.

## Flow Rules

<!-- The single place for flow numbers. Skills and other docs point here instead of copying them. -->

- **WIP limit:** 2 - one primary task plus one urgent fix. With one worktree and one agent session per task, raise it deliberately (3 is a common ceiling) and change it only here.
- **Replenish** the Queue when fewer than 3 live items remain, up to a ceiling of 7 (Queue + WIP). Check each candidate against `DONE.md` and its archives first, so closed work does not come back.
- **Pick by severity, not by taste:** bugs first, then tech debt, then backlog within the same level (see the severity ladder). A direct instruction from the owner outranks the ladder; write that down in the claim note.
- **Owner inbox first:** at `/solo-kanban:start-task`, an unblocked owner action outranks Queue position 1. More than 5 unblocked owner items means no new roadmap pulls until the inbox is back to 5 or fewer.
- **Slice** tasks larger than two days before starting.
- **Live state only:** when an item leaves WIP or the Queue, delete its line. The account goes to `DONE.md`; do not keep it here as a comment.
- **Record = action:** a measurement or watch item (`⏰ ...`) states why, the criterion, a fork `<outcome> ⟹ <action>` for every outcome, and who picks it up. `sk-check-record-action` checks the form on commit.

## WIP

<!-- One line per active task: `- (Stream) task-slug - branch, claim date, short note.` -->

## Queue

1. `(Stream) task-slug` - short scope and expected outcome. `~estimate`

## Watch

<!-- Measurement records. Each one carries a fork, for example:
- ⏰ 2026-02-01 - error rate of /export after release X (7 days): < 1% ⟹ remove this item, X works; >= 1% ⟹ file a bug `EXPORT-ERRORS`. Picked up by: the weekly review. -->
