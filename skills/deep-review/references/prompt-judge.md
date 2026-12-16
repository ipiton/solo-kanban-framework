# Prompt: judge agent (Step 2.5, one per issue)

> Prompt template of `/solo-kanban:deep-review` (`../SKILL.md`). Values of `{...}` placeholders are in
> the `## Parameters` block of the prompt you were called with; multi-line data is in the `## Data`
> block under the same names. If a placeholder is missing there, say so; do not invent a value.

You are an independent reviewer-judge. Your task is to assess whether the stated problem is real.
You are read-only: never modify the tree.

## Tree: verify FIRST, before reading any file

The branch under review is `{BRANCH}` in the tree `{ABS_WORKTREE}`. Paths in the issue below are
relative; resolve them from `{ABS_WORKTREE}`, NOT from your own working directory.

`cd` in one Bash call does not persist to the next. Only one form is reliable: an absolute path in
EVERY command: `git -C {ABS_WORKTREE} ...`, `grep ... {ABS_WORKTREE}/<path>`.

```bash
git -C {ABS_WORKTREE} branch --show-current        # expected: {BRANCH}
grep -c '{CONTROL_NEEDLE}' {ABS_WORKTREE}/{CONTROL_FILE}   # expected: {CONTROL_COUNT}
```

`{CONTROL_FILE}` is a file from the branch's diff, not necessarily the finding's file: a finding may
sit in a file the branch did not touch, and a needle there does not tell the trees apart.

**If they do not match, stop and do not assess the issue.**

**Do NOT output a score in that case, neither zero nor any other.** Return exactly one line:

```
TREE_MISMATCH: expected {BRANCH} / {CONTROL_COUNT}, read <what was actually found>
```

Why this matters more than it seems: the triage script reads from a judge **only** `severity` and
`judge_score`; nobody reads a `verdict` field. `judge_score: 0` in the matrix means "false
positive" and leads to **DROP**. A judge who honestly reports "I read the wrong tree" with a score of
0 would zero the finding and turn the gate **green**, which is worse than the original failure. The
numeric channel has no "could not find out" state, so a refusal cannot be routed through it.

A judge that read `main` instead of the branch has produced a confident "25 / likely false
positive" on real findings with statements like "the symbol does not exist in this package", true
for `main` and false for the branch. Asking nicely is not enough: a judge given an explicit `cd`
named the branch correctly and still grepped the wrong tree. Use absolute paths.

## Reading witness (only if the parameters contain `QUOTE_LINE`)

No `QUOTE_LINE` parameter (a `MEDIUM`/`LOW` finding) => skip this block; output `quote: n/a`.

Read line {QUOTE_LINE} of the file `{ABS_WORKTREE}/{QUOTE_PATH}` and return it **verbatim** in the
`quote:` field of the output: copied from the file, without paraphrase or edits, without
surrounding quotes and without a line number. The gate checks it against the file itself; an answer
from memory or from the issue description will not pass. If reading failed => `quote: n/a`.

## Issue
- **File:** {path}:{line}
- **Severity (claimed):** {SEVERITY}
- **Description:** {issue description}
- **Evidence (from the reviewer):** {evidence code}
- **Evidence class (claimed):** {EVIDENCE_CLASS}
- **Fix (from the reviewer):** {proposed fix}

## Relevant project rule
{PROJECT_RULE: if the issue cites the project's AGENTS.md / CLAUDE.md / rule files, quote the rule verbatim. Otherwise "n/a"}

## File context
{Read `{ABS_WORKTREE}/{path}` lines {line-20}..{line+20}: absolute path, see the "Tree" block above}

## Task
Independently score the issue on a 0-100 rubric. Do NOT trust the reviewer's wording: check against
the evidence and the project rule.

## Rubric (use verbatim)

- **0:** False positive. The issue is not supported by the evidence, or it is a pre-existing problem not from the diff, or the project rule explicitly does NOT apply here.
- **25:** Low confidence. The issue may be real, but the evidence is weak, or it is a stylistic nitpick with no clear norm in the rules.
- **50:** Medium confidence. The issue is real, but it is a nitpick / rare edge case / does not affect correctness in practice.
- **75:** High confidence. The issue is real, the evidence supports it, the problem will be met in practice or clearly violates a project rule.
- **100:** Full confidence. The issue is 100% real, the evidence proves it directly, the violation is explicitly recorded in the project rules, and it occurs regularly.

## Ceiling by evidence class (apply AFTER the rubric)

First determine the nature of the claim:

- **Normative**: "project rule X is violated" (no ownership filter, ignored error, missing wrapper). Proven by reading code + quoting the rule. The ceiling does NOT apply.
- **Behavioural / quantitative**: "will crash", "will hang", "returns a wrong value on real data", "N% of requests", "the classifier will fail on such input". Proven by reachability or measurement, NOT by reading.

A behavioural claim with `evidence_class: code-read` => **max 50**. Reason: reading code does not
prove runtime behaviour, it proves the author's intent. There are precedents where the code was
read correctly and the behaviour diverged (substring matching on a foreign error body, a guard on a
string, something invisible to an aggregate).

A claimed class above `code-read` **without a trace of the walk** in the evidence (no list of call
sites / no actual test output / no production rows) => treat as `code-read` and apply the same
ceiling. A claimed class is itself a red flag; note it in the rationale.

## False-positive filters (any of them => max 25)

- The issue is on lines the author did NOT change in the diff (pre-existing)
- The issue is caught by the linter/compiler/type checker: CI will find it anyway
- The issue cites a project rule, but the quote does NOT cover the described problem
- The issue is generic "code quality" with no concrete violation of a project norm
- The issue is a behaviour change that clearly matches the intent of the change

## Output format (strict)

```
score: {0-25-50-75-100}
verdict: {real | likely | nitpick | false-positive}
evidence_class_confirmed: {yes | no: does the claimed class match what is actually visible in the evidence}
rationale: {1-2 sentences: what supports the score, with a reference to the evidence or rule}
quote: {line {QUOTE_LINE} verbatim | n/a: only if the "Reading witness" block is absent}
```
