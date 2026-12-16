#!/usr/bin/env python3
"""Deterministic findings triage for the deep-review step.

Why a script and not a prompt instruction: Step 3 requires applying a 2D matrix,
computing drop_rate and suspecting a degenerated pipeline. All of that used to be
done by the very model that ran the pipeline -- including the guard "if the judge
matches the reviewer, print a warning", i.e. a degenerated run had to report its
own degeneration. Here arithmetic does the counting.

Input: JSON (file argument or stdin):
{
  "branch": "feature/x",
  "diff_loc": 640,
  "competencies": ["security", "performance", "architecture"],
  "reviewer_model": "sonnet",
  "judge_model": "haiku",
  "coverage_unknown": [
     {"zone": "retry path", "intersects_findings": true}
  ],
  "findings": [
    {"id": "F1", "path": "src/x.go", "line": 42, "severity": "HIGH",
     "judge_score": 75, "evidence_class": "code-read",
     "description": "...", "source": "domain",
     "judge_quote_line": 40, "judge_quote": "<line 40 verbatim>"}
  ]
}
`judge_quote_line` / `judge_quote` (+ optional `judge_quote_path`) are mandatory
for CRITICAL/HIGH, but this script does not read them: `gate.py` checks them via
`judge_quote.py` -- the witness of which tree the judge read.

Output: report on stdout + exit code.
  0 -- PASS / PASS WITH UNKNOWNS
  1 -- FIX REQUIRED (there are FIX findings)
  2 -- SUSPICIOUS: the pipeline has probably degenerated, the verdict cannot be trusted
"""
import json
import os
import sys

SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW")

# 2D matrix of Step 3b. judge_score bins: the rubric is discrete (0/25/50/75/100),
# but the judge returns an arbitrary number -- so the boundaries are explicit.
#   high = score >= 75, mid = 26..74, low = score <= 25
MATRIX = {
    "CRITICAL": {"high": "FIX",   "mid": "FIX",   "low": "DEFER"},
    "HIGH":     {"high": "FIX",   "mid": "DEFER", "low": "DROP"},
    "MEDIUM":   {"high": "DEFER", "mid": "DEFER", "low": "DROP"},
    "LOW":      {"high": "DEFER", "mid": "DROP",  "low": "DROP"},
}

BEHAVIOURAL_CEILING = 50

# Lower bound on the ABSOLUTE number of zeroed findings for the degeneration
# watchdog. A share alone does not tell 2 of 2 from 50 of 50: at N <= 6 ">85%"
# means "every single one", and on a small sample that is the ordinary outcome of
# a live judge zeroing noise. Example: a pure deletion of 1453 LOC with 2 LOW
# findings, judge gave 25 and 0 => "100%" => blocked without a single defect.
# The measured degeneration signature is 9 zeroed out of 9. The value 3 is the
# smallest that rejects the observed false blocked; 3 of 3 and more are still caught.
MIN_JUDGE_KILLS_FOR_SUSPICION = 3


def score_bin(score: int) -> str:
    if score >= 75:
        return "high"
    if score <= 25:
        return "low"
    return "mid"


def classify(finding: dict) -> str:
    sev = finding["severity"].upper()
    if sev not in MATRIX:
        raise ValueError(f"unknown severity: {sev!r} (finding {finding.get('id')})")
    score = int(finding["judge_score"])
    if not 0 <= score <= 100:
        raise ValueError(f"judge_score out of 0..100: {score} (finding {finding.get('id')})")
    return MATRIX[sev][score_bin(score)]


def evidence_ceiling_violations(findings: list) -> list:
    """A behavioural claim proven by reading code cannot be worth more than 50.

    Step 2.5 requires this of the judge. The judge is an LLM and may skip it; here
    we catch it arithmetically: class code-read + score above the ceiling = violated ceiling.
    """
    out = []
    for f in findings:
        if f.get("evidence_class") != "code-read":
            continue
        if f.get("claim_type", "behavioural") != "behavioural":
            continue
        if int(f["judge_score"]) > BEHAVIOURAL_CEILING:
            out.append(f)
    return out


def emit_fix_paths(buckets: dict, dest: str) -> None:
    """Paths of FIX findings go to a file, if the gate asked for it.

    WHY A FILE AND NOT AN IMPORT. The gate needs to know where the blockers live
    (see the test-path rule of the review-verdict hook). It could import `classify`
    from here -- but that breaks the gate's invariant W1 ("the artifact is written
    in ALL outcomes"): in runs where triage is replaced by a stub, the import
    executes the stub and crashes or hangs BEFORE the artifact is written.

    A side channel of the same subprocess call, which the gate already wrapped in a
    timeout, removes both problems: the matrix keeps a single carrier (this function
    sees `buckets` computed by the same `classify`), and an unfinished run simply
    does not create the file => the gate reads "blockers unknown" and stays closed.

    A write error is swallowed: a diagnostic enrichment must not crash triage.
    """
    paths = sorted({f.get("path") for f in buckets["FIX"] if f.get("path")})
    try:
        with open(dest, "w", encoding="utf-8") as fh:
            json.dump({"fix_paths": paths}, fh, ensure_ascii=False)
    except OSError:
        pass


def main() -> int:
    argv = [a for a in sys.argv[1:] if not a.startswith("--emit-fix-paths=")]
    emit_dest = next((a.split("=", 1)[1] for a in sys.argv[1:]
                      if a.startswith("--emit-fix-paths=")), None)

    raw = open(argv[0], encoding="utf-8").read() if argv else sys.stdin.read()
    data = json.loads(raw)

    findings = data.get("findings", [])
    diff_loc = int(data.get("diff_loc", 0))
    competencies = data.get("competencies", [])
    coverage = data.get("coverage_unknown", [])

    buckets = {"FIX": [], "DEFER": [], "DROP": []}
    recheck = []
    for f in findings:
        verdict = classify(f)
        buckets[verdict].append(f)
        # CRITICAL + judge <= 25: severity and judge disagree -- manual re-check,
        # NOT an auto-DROP (Step 3b, special case).
        if f["severity"].upper() == "CRITICAL" and int(f["judge_score"]) <= 25:
            recheck.append(f)

    if emit_dest:
        emit_fix_paths(buckets, emit_dest)

    total = len(findings)
    # Degeneration is judged by a DIFFERENT share -- findings the judge zeroed (bin
    # low, judge <= 25), regardless of the matrix outcome. drop_rate mixes two kinds
    # of DROP: the judge killed a finding (the degeneration signature) and the matrix
    # dropped LOW x mid by construction (a normal outcome). On the mixed share the
    # gate blocked more reliably the cleaner the diff was.
    # CRITICAL <= 25 goes to DEFER in the matrix, but the judge zeroed it just the
    # same -- it counts.
    # The denominator of both shares includes `resolved_findings[]` -- findings the
    # review-fix step removed from the input after fixing them. They were FIX/DEFER,
    # i.e. not zeroed by the judge; without them a repeated gate saw only the
    # remaining DROPs and declared a live pipeline degenerated (14 fixed + 1 DROP
    # => "100%"). Resolved findings have no scores, so a rare CRITICAL <= 25 (DEFER
    # re-check), if refuted and removed, goes into the denominator as not zeroed.
    resolved = data.get("resolved_findings", [])
    judge_kills = [f for f in findings if score_bin(int(f["judge_score"])) == "low"]
    judged = total + len(resolved)
    judge_kill_rate = (len(judge_kills) / judged * 100) if judged else 0.0
    drop_rate = (len(buckets["DROP"]) / judged * 100) if judged else 0.0

    blocking_unknown = [z for z in coverage if z.get("intersects_findings")]
    noted_unknown = [z for z in coverage if not z.get("intersects_findings")]

    # (level, text); level="suspicious" voids trust in the verdict, "warn" does not.
    # The level is stored as a field, not guessed from the message text.
    alarms = []

    # Judge orthogonality: same-model = self-correlation, the drop signal is unreliable.
    if data.get("judge_model") and data.get("judge_model") == data.get("reviewer_model"):
        alarms.append((
            "suspicious",
            f"JUDGE MODEL = REVIEWER MODEL ({data['judge_model']}) - same-model bias, "
            "judge_score is not independent"
        ))

    if (len(judge_kills) >= MIN_JUDGE_KILLS_FOR_SUSPICION and judge_kill_rate > 85
            and diff_loc > 500 and len(competencies) >= 3):
        alarms.append((
            "suspicious",
            f"judge zeroed {judge_kill_rate:.0f}% of findings (judge <=25) on a diff of "
            f"{diff_loc} LOC / {len(competencies)} competencies - the signature of a "
            "degenerated pipeline, not clean code"
        ))
    elif buckets["DROP"] and drop_rate > 40:
        alarms.append((
            "warn",
            f"drop_rate {drop_rate:.0f}% >40% - domain agents are noisy, tighten the prompts"
        ))

    # An empty "not checked" list on a big diff is a sign of a formally filled Coverage.
    if not coverage and diff_loc > 300:
        alarms.append((
            "warn",
            f"Coverage is empty on a diff of {diff_loc} LOC - the block was filled "
            "formally; re-check at least one competency manually"
        ))

    for f in evidence_ceiling_violations(findings):
        alarms.append((
            "warn",
            f"{f.get('id')}: behavioural claim with evidence_class=code-read "
            f"got {f['judge_score']} - ceiling {BEHAVIOURAL_CEILING} not applied"
        ))

    suspicious = any(level == "suspicious" for level, _ in alarms)

    if suspicious:
        verdict = "SUSPICIOUS - the verdict cannot be trusted, re-run with a guaranteed independent judge"
        code = 2
    elif buckets["FIX"]:
        verdict = "FIX REQUIRED"
        code = 1
    elif blocking_unknown:
        verdict = "PASS WITH UNKNOWNS"
        code = 0
    else:
        verdict = "PASS"
        code = 0

    print(f"# Triage - {data.get('branch', '(branch not specified)')}")
    print(f"diff: {diff_loc} LOC | competencies: {len(competencies)} | "
          f"reviewer={data.get('reviewer_model', '?')} judge={data.get('judge_model', '?')}")
    print()
    resolved_note = f" (+{len(resolved)} resolved)" if resolved else ""
    print(f"findings: {total} raw{resolved_note} -> FIX {len(buckets['FIX'])} / "
          f"DEFER {len(buckets['DEFER'])} / DROP {len(buckets['DROP'])} "
          f"(drop_rate {drop_rate:.0f}%, zeroed by judge {judge_kill_rate:.0f}%)")
    print(f"unknown: {len(blocking_unknown)} blocking / {len(noted_unknown)} noted")
    if recheck:
        print(f"manual re-check (CRITICAL + judge <=25): {', '.join(f.get('id', '?') for f in recheck)}")
    print()

    for name in ("FIX", "DEFER"):
        if buckets[name]:
            print(f"## {name}")
            for f in buckets[name]:
                print(f"  [{f['severity']}/{f['judge_score']}] {f.get('path')}:{f.get('line')} - "
                      f"{f.get('description', '')[:90]}")
            print()

    if blocking_unknown:
        print("## UNKNOWN-BLOCKING")
        for z in blocking_unknown:
            print(f"  {z.get('zone')}")
        print()

    if alarms:
        print("## SANITY")
        for level, text in alarms:
            print(f"  - [{level}] {text}")
        print()

    print(f"VERDICT: {verdict}")
    return code


# The only entry point is `gate.py`. Direct invocation is refused.
#
# Why a refusal and not a warning: the review step asked to call the gate, and
# task after task called `triage.py` directly, read the exit code by eye and
# retold it in chat. `review-verdict.json` never appeared -- and it is the file that
# holds the order deep-review -> write-tests. What was bypassed was not the hook but
# the void in front of it: no artifact -- nothing to block.
#
# The temptation was built into the fork: `triage.py` prints the matrix at once,
# `gate.py` only wraps it and writes a file. While both paths worked, the one that
# shows the result immediately was chosen. The change removes the fork instead of
# punishing the choice (enforcement hierarchy: a repeated mistake -- raise the level,
# do not append a warning).
#
# Exit 3 is deliberately outside 0/1/2 -- those are taken by pass/fix_required/
# suspicious, and a refusal disguised as one of them would lie about the cause.
# `gate.py` treats an unknown code as `blocked`, so even if the wrapper drifts the
# outcome stays fail-closed.
VIA_GATE_ENV = "SOLO_KANBAN_TRIAGE_VIA_GATE"

if __name__ == "__main__":
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print((__doc__ or "").strip())
        print("\nNote: this script is run by `sk-review-gate`, not directly (a direct run exits 3).")
        sys.exit(0)
    if os.environ.get(VIA_GATE_ENV) != "1":
        sys.stderr.write(
            "triage.py is not run directly - the verdict must become an artifact.\n"
            "Call the gate:\n"
            "    sk-review-gate --findings <findings.json> --slug <slug>\n"
            "It runs triage.py, writes <tasks_dir>/<slug>/review-verdict.json and\n"
            "mirrors the exit code. Without that file the PreToolUse hook will not allow tests.\n"
        )
        sys.exit(3)
    sys.exit(main())
