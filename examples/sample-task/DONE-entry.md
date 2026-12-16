# Sample `DONE.md` Entry

This is the compact closure line that landed in the project's `DONE.md` when the task closed (written by `finalize` on the task branch, so it reached the integration branch with the merge).

```markdown
## 2026-04

- 2026-04-13 — closes: `USERS-ME-LAST-LOGIN` — epic: — — Add `last_login_at` to `GET /users/me`. Risk signals `C R`. Additive field on an existing endpoint, no migration. Review verdict `pass`. Frontend FE-2104 unblocked. Spec, tests, and OpenAPI updated. Archive: `tasks/archive/users-me-last-login/`.
```

## Notes

- The line starts with the **closure declaration** `closes: <slugs> —`, which `sk-closure check` verifies on commit. Slugs are in backticks, separators are em dashes, and `epic: —` means the closed entry had no epic (`sk-plan close` prints the epic segment for you).
- If the task had a catalog entry (for example `entries/bugs/USERS-ME-LAST-LOGIN.md`), `sk-plan close USERS-ME-LAST-LOGIN` removes it and prints the start of this line.
- The line stays under one paragraph by design — full evidence lives in the archived workspace.
- The risk signals (`C R`) are recorded inline so future readers can scan the log by risk profile without reading every spec.
