# BUGS (canon fixture)

Shared corpus for `test_planning_entry.py` and contract tests. Any edit changes
the golden `bugs_canonical.golden.json` - check both sides.

<!-- a note outside entries, not a header:
- [S1][Fake][main][~1h] COMMENTED-OUT-ENTRY
  Status: open -->

## S2 - High

- [S2][Platform][main][~1h] FIXTURE-OPEN-PLAIN
  Title: open entry without a tail
  Problem: a one-line diagnosis.
    Continuation of the field prose with indent 4.
    Verify: nested into the Problem prose.
  Impact: S2.
  Fix: (1) repair.
  Refs: `bin/lib/planning_entry.py`
  Status: open.

- [S2][Platform][main][~2h] FIXTURE-OPEN-TRIGGER-READY
  Title: an unblocked agent task
  Problem: the marker lives in the Status tail.
  Impact: S2.
  Fix: (1) take it into work.
  Refs: —
  Verify: by mutation - remove the gate, the test goes red.
  Status: open **Trigger:** ready. Created 2026-09-21 (fixture).

## S3 - Medium

- [S3][Platform][free][~1h] FIXTURE-BLOCKED-ON-CEO
  Title: blocked on a person
  Problem: waits for a decision.
  - **NB (a prose label, not a field)**: such lines are allowed.
  Impact: S3.
  Fix: (1) wait for the decision.
  Refs: —
  Status: blocked. Blocked-by: CEO approval. Created 2026-09-20.

- [S3][Tooling][free][~30m] FIXTURE-DONE-BY-EXECUTOR
  Title: closed by the executor
  Problem: closed.
  Impact: S3.
  Fix: (1) done.
  Refs: —
  Status: done (closed by executor)
