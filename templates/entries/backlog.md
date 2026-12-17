<!-- Backlog entry: anything that is not on fire - ideas, vision streams, watch-lists, deferred work.
     One entry = one file: <planning_dir>/entries/backlog/<SLUG>.md (file name = slug).
     Header: - [<priority>][<area>][<lane>] <SLUG>   (at least 3 tags, slug last)
       priority: Critical | High | Medium | Low (also accepted: P1-P5, S1-S3) - first tag only
     Fields: `  Key: value`; no field is required. Typical: Title, Problem, Fix, Refs, Status.
     Also accepted: Impact, DoD, Acceptance, Verify, Context, Trigger, Note, Why, Deadline,
     Blocked-by, Parent, BlockedBy, DuplicateOf.
     Status: open | blocked | deferred | registry | done | tombstone | withdrawn | moved | rejected |
     closed (first word; free tail after it). Closed work moves to DONE.md and the file is removed
     with `git rm`; withdrawn/tombstone files may stay as guards against re-filing.
     A deferred item that waits on the owner carries `Blocked-by: <party>` and `Status: blocked`.
     Delete this comment block when you copy the file. -->
- [Medium][UX][main] EXPORT-TO-CSV-BUTTON
  Title: let users export their document list to CSV
  Problem: users ask to take their document list into a spreadsheet; today they copy it by hand.
  Fix: (1) add an export action to the list screen; (2) reuse the shared CSV formatter.
  Refs: support thread notes in `docs/feedback/2026-01.md`
  Parent: DOCUMENT-SHARING-V2
  Trigger: owner ready.
  Status: open. Created 2026-01-12.
