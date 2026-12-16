# Worked Example: Add `last_login_at` to `/users/me`

This directory contains a complete, archived task workspace as it would look after closure. It illustrates the Solo Kanban artifact contract for a typical **feature / small** task (risk signals `C R`) — small enough to read in one sitting, real enough to show how the Step Matrix and the review verdict shape the pipeline.

## The Task

> Backend frontend pair-up has been blocked by missing "last seen" data on user profile pages. Add a `last_login_at` timestamp to the `GET /users/me` REST response, populated from an existing column. No new column, no migration.

## Risk Profile

```
Risk: C R
```

- **C** — contract change to the `/users/me` REST response.
- **R** — runtime impact, clients only see the field after the next release.
- No `S` (auth path unchanged), no `M` (no schema change or backfill), no `X` (single service).

**Matrix cell:** `feature` x `small`. No `S` or `M` signal, so nothing escalates the cell.

## Pipeline That Was Run

```text
start-task -> research -> spec -> plan-task -> implement -> deep-review -> write-tests -> testing -> finalize -> merge-to-main
```

`deep-review` **ran**: this is a `feature` / small task, and the Step Matrix puts `deep-review` before `write-tests` for every cell where tests are written. It produced `review-verdict.json` with `gate: pass`; only after that did `write-tests` (the unit tests in Phase 2 of `tasks.md`) start.

## Files In This Workspace

| File | Role |
|---|---|
| `requirements.md` | Problem framing, success criteria, Risk Profile. |
| `research.md` | Light research (level 2): existing timestamp field patterns. |
| `Spec.md` | Design premises (including one honest `assumed`), target design, contract change, deep-review decision. |
| `tasks.md` | Implementation checklist with verification commands. All boxes ticked. |
| `review-verdict.json` | Machine-readable verdict written by `sk-review-gate`; `gate: pass` is what unlocks test files. |
| `DONE-entry.md` | The one-paragraph entry that landed in the project's `DONE.md`. |

## How To Read This

Start with `requirements.md` to see the entry point. Then `research.md` resolves the one unknown ("are there existing timestamp patterns?"). `Spec.md` translates that into a concrete API change. `tasks.md` is the implementation checklist that drove the work. `DONE-entry.md` is the compact closure record.

The Go, `make`, and OpenAPI commands are illustrative; substitute your repository's own checks.

This is **not** a template. The templates live in `templates/task/`, `templates/planning/`, and `templates/entries/` of the plugin. This is a worked artifact — what those templates look like once they have content.
