# entries/ - the file-per-entry catalog

Bugs, tech debt, backlog items, and epics live here, **one file per entry**:

```text
<planning_dir>/entries/
  bugs/<SLUG>.md        code breaks a contract it promises
  tech-debt/<SLUG>.md   code works, but the implementation is costly
  backlog/<SLUG>.md     ideas, vision streams, deferred work
  epics/<SLUG>.md       register card of a larger outcome
```

Rules:

- **File name = slug.** `SLUG` is upper-case letters, digits and hyphens (`[A-Z0-9][A-Z0-9-]*`), the last word of the entry header.
- **One file = exactly one entry**, in the canonical form: a bracket header (`- [tag][tag]... SLUG`) followed by `  Key: value` fields (two spaces, no list marker, no bold; a value continues on lines indented by 4).
- **Closing = delete the file** (`git rm`, which `sk-plan close <SLUG>...` does for you) and write a `closes:` line in `DONE.md`. History stays in git.
- **Links** are fields: `Parent` (the entry belongs to an epic or parent), `BlockedBy` (waits for the listed entries), `DuplicateOf`. Values are `SLUG` or `SLUG, SLUG`; the target must exist in the catalog.
- No monolith files (`BUGS.md`, `TECH-DEBT.md`, `BACKLOG.md`): a registry kept in one file diverges from the catalog.

Examples of each kind are in `${CLAUDE_PLUGIN_ROOT}/templates/entries/`. Tools:

| Command | What it does |
|---|---|
| `sk-plan validate` | integrity of the whole catalog (also on commit, via `sk-install-git-hooks`) |
| `sk-plan list [--kind K] [--live] [--tag T]` | select entries |
| `sk-plan show SLUG` / `children SLUG` / `blockers SLUG` | read an entry and its links |
| `sk-plan close SLUG...` | remove closed entries and start the `DONE.md` line |
| `sk-entry check` | form of the entries only |
