<!-- Bug entry: the code breaks a contract it promises (security policy, ownership filter, schema
     constraint, a test suite that does not do its job). One entry = one file:
     <planning_dir>/entries/bugs/<SLUG>.md, and the file name must equal the slug.
     Header: - [<severity>][<area>][<lane>][<estimate>] <SLUG>   (at least 4 tags, slug last)
       severity: S1 | S2 | S3 (also accepted: P1-P5, Critical, High, Medium, Low) - first tag only
     Fields: two spaces, `Key: value`, no list marker, no bold. A value continues on following
     lines indented by 4. Required, exactly one each: Title, Problem, Impact, Fix, Refs, Status.
     Optional: Verify, Parent, BlockedBy, DuplicateOf (link values: SLUG or `SLUG, SLUG`).
     Status: first word is one of open | blocked | deferred | done; the rest is a free tail.
     Owner inbox markers go in the Status tail or on their own line: `Blocked-by: <party>`,
     `Waiting-on: <event or date>`, `Trigger: owner ready`.
     Delete this comment block when you copy the file. -->
- [S2][Backend][main][~2h] LIST-DOCUMENTS-MISSING-OWNER-FILTER
  Title: ListDocuments returns other users' documents
  Problem: the list query has no owner filter, so any authenticated user can read every user's
    document titles. The ownership contract promised in the API spec is broken.
  Impact: data leak across accounts; every authenticated user is affected.
  Fix: (1) add `WHERE owner_id = $1` to the query; (2) pass the caller id from the handler.
  Refs: `internal/documents/repository.go`, `docs/api.md`
  Verify: a test that lists documents as user B and expects none of user A's rows.
  Status: open. Created 2026-01-12.
