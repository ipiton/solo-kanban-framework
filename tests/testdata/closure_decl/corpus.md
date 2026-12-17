# Closure-rule corpus (closure_decl)

The shared carrier of the "is this slug closed" rule for every runtime that implements it
(`bin/lib/closure_decl.py` reads it in `tests/test_closure_decl.py`). The expected set is
`corpus.golden.json`, derived by hand from the closure rule, not by running the code.

Only lines of the form `- YYYY-MM-DD — …` are the corpus; all other lines (these notes) are
ignored by the reader exactly as in a live journal. Lines L/N/W are modelled on real journal
lines (generalised), D is synthetic for the `closes:` declaration.

## L — legacy, closes the first slug-bold

L1 — automation closure, bold subject:
- 2026-08-31 — (TECH-DEBT / Backend/DB — `[main]`, auto, 6 slices; closure verified by an audit) **CACHE-MISSING-COMPOSITE-INDEX** — composite index `(user_id, created_at DESC)` on `requests` _(closed by automation)_

L2 — severity `**S2**` and type `**maintenance**` before the slug (class (3) of cleanup step 1) — only the slug is closed:
- 2026-10-01 — (Platform/Security / **maintenance** — BUGS **S2** `ADMIN-SETTINGS-ROUTES-NO-ROLE-GATE`, WIP #114, `/finalize`, branch `bugfix/admin-settings-role-gate`; rolled out) **ADMIN-SETTINGS-ROUTES-NO-ROLE-GATE** — 27 admin routes under a role, 9 operations without a consumer unregistered; the class is closed by an AST test.

## N — a slug outside the subject position does not count as a closure

N1 — a real line of 2026-10-02 without a slug-bold: closes nothing (backtick slugs are not read in legacy):
- 2026-10-02 — (Platform/Pipeline / **maintenance** — BUGS S2 `PHANTOM-GUARD-NOT-ARMED-ON-REVIEW-PATH`, WIP #126, `/finalize`, branch `bugfix/phantom-guard-not-armed-on-review-path`) **A closed but not archived task is no longer re-picked by the review path:** the guard is armed on the review entry point and in the review loop; a sibling `PHANTOM-DONE-MARKER-RELATED` is mentioned in prose only.

N1d — the same line in DECL form: exactly the declared slug is closed, the sibling `PHANTOM-DONE-MARKER-RELATED` in prose is not (I-1):
- 2026-10-02 — closes: `PHANTOM-GUARD-NOT-ARMED-ON-REVIEW-PATH` — (Platform/Pipeline / **maintenance** — BUGS S2 `PHANTOM-GUARD-NOT-ARMED-ON-REVIEW-PATH`, WIP #126, `/finalize`, branch `bugfix/phantom-guard-not-armed-on-review-path`) **A closed but not archived task is no longer re-picked by the review path:** the guard is armed on the review entry point and in the review loop; a sibling `PHANTOM-DONE-MARKER-RELATED` is mentioned in prose only.

N2 — a cross-ref `**NO-REPORT-ABANDONMENT-TYPED-SPLIT**` in the body of someone else's line is not closed (I-3):
- 2026-05-25 — (Platform/Pipeline / refactor — [bounded] High, maintenance, user-specified override) **FAKE-DONE-SIGNAL-TYPED-ENUM** — TECH-DEBT High closed. 5 fake-done magic strings → a typed enum with a `Severity()` accessor. A typo in a signal is now a compile error. Follow-up: **NO-REPORT-ABANDONMENT-TYPED-SPLIT** stays open (not closed here).

N3 — legacy joint closure: the rule takes only the first slug-bold, duplicates in the body do not
(a known false-preserve of legacy, in the I-8 direction; the new form closes such lines by a declaration):
- 2026-09-21 — (Infra/Ingress / **maintenance** — BUGS **S2** **HOST-CLAIMED-BY-TWO-INGRESS-ONE-DEAD**, retrospective closure entry at cleanup; actually closed earlier by a fix) — the host is no longer shared by two ingresses. The same fix closed the duplicates **HOST-DARK-SHADOWED-BY-DEFUNCT-INGRESS** and **HOST-503-SHADOWED-BY-DEAD-INGRESS**.

## W — withdrawn / reopened / PHANTOM-CLOSURE close nothing (I-4)

- 2026-05-18 — (TECH-DEBT / Platform) **MAIN-BOOTSTRAP** ❌ _withdrawn 2026-05-18_ — phantom closure: the merge commit held only Spec/research/requirements/tasks markdown (0 LOC of code), the entry point is still 1260 lines. The fake-done detector was bypassed through the review-approve code path.
- 2026-05-30 — (TECH-DEBT / ML) **REVIEW-MODELS-INCLUDES-RETRIES** — REVIEW-MODELS-INCLUDES-RETRIES _(closed by automation)_ ❌ PHANTOM-CLOSURE — reopened 2026-05-30 (an empty branch was merged; the deliverable is absent on the integration branch, see TECH-DEBT)
- 2026-08-08 — (BACKLOG / **withdrawn after `/research`, no production code** — `[Medium][ML][main]`, branch merged for the artifacts, no deploy, 0 migrations) **IMAGE-PROMPT-DECOMPOSITION** — the task was taken and dropped on the same day: the path produces no images in production, the last use date is **NEVER**.

## D — `closes:` declaration (synthetic)

D1 — single; the subject bold is different and is not read (the declaration is authoritative):
- 2026-10-03 — closes: `DEMO-DECL-SINGLE` — (Platform / **tech-debt**, WIP #900) **DEMO-BOLD-NOT-DECLARED** — one slug is declared, the line's bold is not read by the oracle.

D2 — joint closure:
- 2026-10-03 — closes: `DEMO-JOINT-A`, `DEMO-JOINT-B` — (Platform / **maintenance**) Two duplicates of one defect are closed by one fix.

D3 — lowercase in the slug, comparison is case-insensitive:
- 2026-10-03 — closes: `ARCH-STAB-002a-CARRYOUTS` — (Platform / **tech-debt**) The carry-outs of the slice are closed.

D4 — `closes: —`: the line closes nothing, including a bold header (I-2):
- 2026-10-03 — closes: — — (Platform / **tech-debt**, slice S1) **DEMO-DASH-BOLD-SUBJECT** slice S1 — the epic lives on.

D5 — `—` together with a slug: an unparseable declaration, the line closes nothing (I-8):
- 2026-10-03 — closes: `DEMO-DASH-MIXED`, — — (Platform / **tech-debt**) **DEMO-DASH-MIXED** mixed form.

D6 — `closes:` in prose, not in position: this is not a declaration, the line is legacy => the first slug-bold is closed:
- 2026-10-03 — (Platform / **tech-debt**) **DEMO-PROSE-SUBJECT** — the line template is now `closes: `DEMO-PROSE-QUOTED``, a quotation of the format.

D7 — a declaration on a withdrawn line closes nothing (I-4):
- 2026-10-03 — closes: `DEMO-DECL-WITHDRAWN` — (Platform / **tech-debt**) **DEMO-DECL-WITHDRAWN** ❌ _withdrawn 2026-10-04_ — taken back.

D8 — automation after the cut-over: both the declaration and the bold — the declared slug is closed:
- 2026-10-03 — closes: `demo-auto-closed` — (TECH-DEBT / Platform) **DEMO-AUTO-CLOSED** — DEMO-AUTO-CLOSED _(closed by automation)_
