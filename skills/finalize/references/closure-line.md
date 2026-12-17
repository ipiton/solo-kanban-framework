# Closure line and collapse checks (reference for finalize)

## Canonical DONE line

```
- 2026-03-14 — closes: `AUTH-TOKEN-ROTATION` — epic: `AUTH-HARDENING` — (backend / feature) Refresh-token rotation — rotation covered by 3 new tests, gates green
- 2026-03-14 — closes: — — epic: — — (docs / spike) Queue policy review — report written, no entry closed whole
```

Rules the closure oracles (`sk-closure`, `sk-plan stats`, the cleanup step) rely on:

- a closure line starts `- YYYY-MM-DD — ` with an em dash (U+2014);
- slug S is closed iff a canonical line without the markers `withdrawn`, `reopened`, `PHANTOM-CLOSURE` has `closes:` right after the date with S in its list (case-insensitive); lines without a declaration (legacy) fall back to the first slug in bold;
- a declaration is authoritative; a malformed one closes nothing ("when in doubt, not closed");
- `closes: —` means "closes nothing whole" and is never mixed with slugs;
- the `epic:` segment is read by `sk-plan stats` only; closure oracles ignore it.

Useful queries:

```bash
sk-closure closed                      # closed slugs of the DONE window (UPPER, sorted)
sk-closure open [--kind K]...          # open slugs of the inventory: SLUG<TAB>form<TAB>path
sk-closure check --staged              # form of DONE lines added in the index
sk-closure check --range B...H --require-closure   # form + consistency + a line was added
```

## Slug-set check (collapse check)

Merging a planning file can silently drop or duplicate entries. After editing a planning file (Step 11) and after any conflict resolution:

1. Extract the slug set before: `git show <integration-branch>:<file>`.
2. Extract the slug set after: the working copy.
3. `before - after` must equal exactly the slug of the task you removed.

Entry headers look like `- [P<n>][...] SLUG ...`. A right-boundary lookahead is mandatory when matching slugs by regex: without it `ARCH-STAB-002a-CARRYOUTS` is captured as the existing parent `ARCH-STAB-002`, and a false duplicate becomes indistinguishable from a real finding. Example needle: `^- \[P(\d)\](?:\[[^\]]*\])*\s*([A-Z][A-Za-z0-9-]{6,})(?=\s|$)`.

For a conflicted merge also check: entry count after >= the larger parent's count.

## Why on the task branch

The closure line is part of the branch diff. The merge therefore carries the closure with the code; the integration branch never has "merged but not closed" as an intermediate state, and the merge step can verify closure mechanically instead of trusting a chat message.
