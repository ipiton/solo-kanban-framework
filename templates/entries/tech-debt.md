<!-- Tech-debt entry: the code WORKS to its contract, but the implementation is costly (duplication,
     god object, missing tests for working code, weak observability). Reproducible defects are bugs.
     One entry = one file: <planning_dir>/entries/tech-debt/<SLUG>.md (file name = slug).
     Header: - [<tier>][<area>][<lane>][<estimate>] <SLUG>   (4+ tags, slug last)
       tier: P1 (urgent) .. P5 (icebox) - first tag only
     Fields: `  Key: value` (two spaces). No field is required; typical: Title, Problem, Impact, Fix,
     Refs, Status, Verify. Also accepted: Context, Acceptance, Parent, BlockedBy, DuplicateOf.
     Status (optional): open | blocked | deferred | done, then a free tail.
     Delete this comment block when you copy the file. -->
- [P3][Backend][main][~3h] REPORT-EXPORT-DUPLICATED-FORMATTERS
  Title: three copies of the CSV formatter in the report exporters
  Problem: `reports/csv.go`, `billing/export.go` and `admin/dump.go` each carry their own copy of
    the same row formatter; a quoting fix already had to be applied three times.
  Impact: every format change costs three edits and one of them gets missed.
  Fix: (1) extract one formatter into a shared package; (2) switch the three callers.
  Refs: `reports/csv.go`, `billing/export.go`, `admin/dump.go`
  Verify: the existing exporter tests pass unchanged.
  Status: open. Created 2026-01-12.
