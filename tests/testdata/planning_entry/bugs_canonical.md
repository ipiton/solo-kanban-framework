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

## S3 - forms of the `Trigger` condition

- [S3][Tooling][free][~1h] FIXTURE-TRIGGER-PENDING-BOLD
  Title: condition as the Status tail, label in bold
  Problem: not yet fired.
  Impact: S3.
  Fix: (1) wait.
  Refs: —
  Status: open **Trigger:** third exception. Created 2026-10-01.

- [S3][Tooling][free][~1h] FIXTURE-TRIGGER-PENDING-AFTER-CREATED
  Title: condition after the creation date
  Problem: not yet fired.
  Impact: S3.
  Fix: (1) wait.
  Refs: —
  Status: open. Created 2026-10-10. Trigger: the next schema change, when it is ready.

- [S3][Tooling][free][~1h] FIXTURE-TRIGGER-PENDING-OWN-LINE
  Title: condition on its own line
  Problem: not yet fired.
  Impact: S3.
  Fix: (1) wait.
  Trigger: an edit of `build_cache` or a PATH change.
  Refs: —
  Status: open. Created 2026-10-26.

- [S3][Tooling][free][~1h] FIXTURE-TRIGGER-READY-OWN-LINE
  Title: lifted condition on its own line
  Problem: lifted.
  Impact: S3.
  Fix: (1) take it.
  Trigger: ready.
  Refs: —
  Status: open. Created 2026-10-26.

- [S3][Tooling][free][~1h] FIXTURE-TRIGGER-READY-INNER-BOLD
  Title: label and value in one bold, a tail after the word
  Problem: lifted.
  Impact: S3.
  Fix: (1) take it.
  Refs: —
  Status: open. **Trigger: ready** (step 1 is self-contained). Created 2026-09-20.

- [S3][Tooling][free][~1h] FIXTURE-TRIGGER-FIRED-PROSE
  Title: a mention of the word without a label is not a condition
  Problem: fired, fix it. Trigger: this is prose of another field and does not count as a condition.
  Impact: S3.
  Fix: (1) take it.
  Refs: —
  Status: open. Trigger fired 2026-10-30 - fix per Fix.

- [S3][Tooling][free][~1h] FIXTURE-TRIGGER-BELOW-INDENTED-ITEM
  Title: an indented sub-item does not hide the fields below it
  Problem: measurement:
  - [NOT VERIFIED] sub-item of the measurement.
  Impact: S3.
  Fix: (1) wait.
  Trigger: an edit of `build_cache`.
  Refs: —
  Status: open. Created 2026-11-04.
