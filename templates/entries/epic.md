<!-- Epic entry: the register card of a larger outcome. Children are linked by THEIR `Parent` field,
     not by prose in this file. One entry = one file: <planning_dir>/entries/epics/<SLUG>.md
     (file name = slug). The epic charter (goals, phases, DoD) stays a separate document.
     Header: - [Epic][<stream>] <SLUG>   (first tag is the literal `Epic`, at least 2 tags)
     Required, exactly one each: Title, Status, Refs, Review.
     Optional: Last reviewed, Next review, Context, Note, Parent, BlockedBy, DuplicateOf.
     Status: open | closed, then a free tail. Closing: set `closed` and move the charter to
     `<planning_dir>/archive/` in the same commit.
     Delete this comment block when you copy the file. -->
- [Epic][Platform] DOCUMENT-SHARING-V2
  Title: share documents between accounts with per-document permissions
  Status: open. Created 2026-01-12.
  Refs: `docs/planning/DOCUMENT-SHARING-V2.md`
  Review: is the permission model still the smallest one that covers the shared-folder use case?
  Next review: 2026-02-12
