# Gate input, reading witness and report template

Detail pulled out of `../SKILL.md` to keep it short.

## Reading witness (CRITICAL/HIGH only)

The control grep is the judge's self-report. The gate verifies a **quote** itself: `sk-judge-quote`
(called by the gate) rereads the line in the branch tree, and any state other than `match` gives
`blocked` / `quote_failed`. The orchestrator picks the line before launching the judge:
- **changed or added by this diff** (only there does reading the wrong tree give different content); prefer the `{line} +- 20` window the judge reads anyway;
- at least 8 non-whitespace characters (otherwise it is guessable: `}`, `return nil`);
- its text is **not** in the finding's `description` or `evidence` (the gate catches an echo of `description`; `evidence` is not stored in `findings.json`, so only the orchestrator checks that part);
- only `{QUOTE_PATH}:{QUOTE_LINE}` goes into the prompt, never the line text;
- of several suitable lines, the one nearest the finding's `line`;
- if the finding's file has no changed lines (file deleted) or the finding has no `path`, take a line from another changed file and put its path in `judge_quote_path`. Without a path the gate cannot know what to read and answers `unverifiable` -> `blocked`.

For MEDIUM/LOW, do not pass `QUOTE_PATH`/`QUOTE_LINE`; the template skips the block.

**On `TREE_MISMATCH: ...`** (the judge's one-line refusal, no score): do **not** put that finding into
`findings.json` with a score. Rerun the judge with correct binding. If rerun is impossible, add the zone
to `coverage_unknown` with `intersects_findings: true` (the run then cannot give a clean PASS) and say so
in the report. A verdict about the wrong tree looks confident and is false.

**After the judges:** for CRITICAL/HIGH copy the judge's `quote` into `judge_quote` **unedited**, with
`judge_quote_line` = `{QUOTE_LINE}` and, if the line is from another file, `judge_quote_path` =
`{QUOTE_PATH}`. An empty answer or `n/a` for such a finding means **rerun the judge**, never fill it by
hand: a quote typed by the orchestrator passes the gate while saying nothing about what the judge read.

## findings.json

Top level (authoritative schema: docstring of `bin/lib/triage.py`):

| Field | Required | Meaning |
|---|---|---|
| `branch` | **yes** | the full branch under review (`bugfix/foo`). The gate compares it with the actual `HEAD` of its tree; a mismatch gives `blocked` / `tree_mismatch`. If the field is missing the comparison is **skipped** (`tree_check: skipped_no_branch`) and the verdict does not claim the review was of that branch |
| `diff_loc` | yes | diff size in lines |
| `competencies` | yes | list of domains used |
| `reviewer_model` / `judge_model` | yes | for the orthogonality guard |
| `coverage_unknown` | no | list of `{"zone": "...", "intersects_findings": true/false}` |
| `findings[]` | yes | `id`, `path`, `line`, `severity`, `judge_score`, `evidence_class`, `description`, `source` |
| `findings[].judge_quote_line` + `judge_quote` | **yes for CRITICAL/HIGH** | the judge's reading witness (Step 2.5), verified by the gate. After `/solo-kanban:review-fix` (input has `resolved_findings`) the check is `skipped_after_fix`, only if the prior artifact had `match` / `not_required` / `skipped_after_fix`; otherwise it runs normally |
| `findings[].judge_quote_path` | no | quote file if not the finding's `path`; relative, inside the tree |

"Required" is a contract, not enforcement: `triage.py` reads these fields with defaults and validates none
of them, so a forgotten field silently changes the run's meaning (a missing `branch` disables the tree
check). Filling them in is the orchestrator's discipline, and the report must say so explicitly.


## Final report template

```
# Deep Review Report: {branch name}

## Summary
- Competencies used: N of 8
- Issues found by domain agents: N raw
- After the judge pass: N FIX / N DEFER / N DROP
- Unchecked zones: N blocking / N noted
- Verdict: PASS / FIX REQUIRED / PASS WITH UNKNOWNS

## Historical context (Step 1.5)
- Hotspot files, recurring themes, in-code warnings relevant to the diff

## FIX (blocks merge)
{per finding: title (severity / judge_score), file:line, evidence, fix, judge rationale, temporal link}

## DEFER (-> /solo-kanban:review-fix; heavy ones to the tech-debt catalog)
{file:line + one-liner + severity/judge_score}

## DROP (false positive / nitpick, for the record)
{file:line + judge's reason}

## UNKNOWN (unchecked zones, Step 3b-bis)
{zone, why unchecked, BLOCKING or NOTED; for BLOCKING: how closed, or the ACCEPT link}

## ACCEPT (deliberate trade-offs)
{finding + rationale; filled manually}

## By competency
| Competency | Raw | FIX | DEFER | DROP | Verdict |

## Judge calibration
- Mean judge_score; drop rate and share zeroed by the judge (>40% reviewer noise, >85% judge over-deference)
- evidence_class distribution; count with `evidence_class_confirmed: no`
```

