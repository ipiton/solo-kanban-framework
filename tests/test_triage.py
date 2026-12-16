#!/usr/bin/env python3
"""Regression tests for triage.py -- both directions: what it catches and what it lets through.

The main cases are those where triage must NOT give PASS: a clean run with zero
findings is indistinguishable from a degenerated pipeline unless one looks at
drop_rate, judge orthogonality and Coverage completeness.

Run: `python3 tests/test_triage.py` (standalone, no pytest needed; also collectable by pytest).
"""
import json
import os
import subprocess
import sys
from pathlib import Path

TRIAGE = str(Path(__file__).resolve().parents[1] / "bin" / "lib" / "triage.py")


def run(payload: dict, via_gate: bool = True):
    """Run triage.py. via_gate=False checks the refusal of a direct run itself."""
    env = dict(os.environ)
    if via_gate:
        env["SOLO_KANBAN_TRIAGE_VIA_GATE"] = "1"
    else:
        env.pop("SOLO_KANBAN_TRIAGE_VIA_GATE", None)
    res = subprocess.run([sys.executable, TRIAGE], input=json.dumps(payload),
                         capture_output=True, text=True, env=env)
    return res.returncode, res.stdout + res.stderr


def finding(fid, severity, score, **kw):
    base = {"id": fid, "path": "src/x.go", "line": 1, "severity": severity,
            "judge_score": score, "description": f"issue {fid}",
            "evidence_class": "grep-verified", "claim_type": "normative"}
    base.update(kw)
    return base


CASES = []


def case(name, payload, expect_code, expect_in_output=(), expect_not_in_output=()):
    CASES.append((name, payload, expect_code, expect_in_output, expect_not_in_output))


# --- matrix -----------------------------------------------------------------
case("CRITICAL/100 -> FIX", {
    "diff_loc": 100, "competencies": ["security"], "coverage_unknown": [{"zone": "z"}],
    "findings": [finding("F1", "CRITICAL", 100)],
}, 1, ("FIX REQUIRED",))

case("LOW/50 -> DROP, verdict PASS", {
    "diff_loc": 100, "competencies": ["security"], "coverage_unknown": [{"zone": "z"}],
    "findings": [finding("F1", "LOW", 50)],
}, 0, ("VERDICT: PASS",))

case("HIGH/50 -> DEFER, does not block the merge", {
    "diff_loc": 100, "competencies": ["security"], "coverage_unknown": [{"zone": "z"}],
    "findings": [finding("F1", "HIGH", 50)],
}, 0, ("DEFER 1", "VERDICT: PASS"), ("FIX REQUIRED",))

case("CRITICAL/25 -> DEFER + re-check, NOT an auto-DROP", {
    "diff_loc": 100, "competencies": ["security"], "coverage_unknown": [{"zone": "z"}],
    "findings": [finding("F1", "CRITICAL", 20)],
}, 0, ("manual re-check", "F1"), ("DROP 1",))

# --- pipeline degeneration ----------------------------------------------------
case("judge == reviewer -> SUSPICIOUS, not PASS", {
    "diff_loc": 100, "competencies": ["security"], "coverage_unknown": [{"zone": "z"}],
    "reviewer_model": "sonnet", "judge_model": "sonnet",
    "findings": [finding("F1", "LOW", 10)],
}, 2, ("SUSPICIOUS", "same-model bias"), ("VERDICT: PASS",))

case("100% drop on a big multi-domain diff -> SUSPICIOUS", {
    "diff_loc": 640, "competencies": ["security", "performance", "architecture"],
    "reviewer_model": "sonnet", "judge_model": "haiku",
    "coverage_unknown": [{"zone": "z"}],
    "findings": [finding(f"F{i}", "MEDIUM", 10) for i in range(6)],
}, 2, ("SUSPICIOUS", "degenerated"), ("VERDICT: PASS",))

case("Run A: judge zeroed HIGH/CRITICAL on a big diff -> SUSPICIOUS", {
    "diff_loc": 640, "competencies": ["security", "performance", "architecture"],
    "reviewer_model": "sonnet", "judge_model": "haiku",
    "coverage_unknown": [{"zone": "z"}],
    # CRITICAL <=25 goes to DEFER in the matrix, not DROP - degeneration is still visible
    "findings": [finding("F1", "CRITICAL", 0), finding("F2", "CRITICAL", 25),
                 finding("F3", "HIGH", 0), finding("F4", "HIGH", 25)],
}, 2, ("SUSPICIOUS", "judge zeroed 100%"), ("VERDICT: PASS",))

case("precedent: MEDIUM/0 + LOW/50 x3 - a matrix DROP is not degeneration", {
    "diff_loc": 925, "competencies": ["database", "error-handling", "frontend", "testing"],
    "reviewer_model": "sonnet", "judge_model": "haiku",
    "coverage_unknown": [{"zone": "z"}],
    "findings": [finding("E1", "MEDIUM", 0), finding("A1", "LOW", 50),
                 finding("A2", "LOW", 50), finding("A3", "LOW", 50)],
}, 0, ("DROP 4", "zeroed by judge 25%", "VERDICT: PASS"), ("SUSPICIOUS",))

case("all-matrix DROP LOW x mid on a big diff -> not SUSPICIOUS", {
    "diff_loc": 925, "competencies": ["database", "error-handling", "frontend"],
    "reviewer_model": "sonnet", "judge_model": "haiku",
    "coverage_unknown": [{"zone": "z"}],
    "findings": [finding(f"L{i}", "LOW", 50) for i in range(5)],
}, 0, ("DROP 5", "VERDICT: PASS"), ("SUSPICIOUS",))

case("boundary: 6 of 7 zeroed (86%) -> SUSPICIOUS", {
    "diff_loc": 640, "competencies": ["security", "performance", "architecture"],
    "reviewer_model": "sonnet", "judge_model": "haiku",
    "coverage_unknown": [{"zone": "z"}],
    "findings": [finding(f"F{i}", "HIGH", 0) for i in range(6)]
                + [finding("F6", "LOW", 50)],
}, 2, ("SUSPICIOUS",), ("VERDICT: PASS",))

# --- repeated gate after review-fix ----------------------------------------------
def resolved(n):
    return [{"id": f"R{i}", "outcome": "fixed", "commit": "abc", "evidence": "closed"}
            for i in range(n)]


case("after review-fix: 1 DROP left + 14 resolved -> not SUSPICIOUS", {
    "diff_loc": 652, "competencies": ["docs", "planning", "architecture"],
    "reviewer_model": "sonnet", "judge_model": "haiku",
    "coverage_unknown": [{"zone": "z"}],
    "findings": [finding("A3", "LOW", 25)],
    "resolved_findings": resolved(14),
}, 0, ("(+14 resolved)", "zeroed by judge 7%", "drop_rate 7%", "VERDICT: PASS"),
   ("SUSPICIOUS", "noisy"))

case("resolved do not silence the watchdog: 6 zeroed + 1 resolved (86%) -> SUSPICIOUS", {
    "diff_loc": 640, "competencies": ["security", "performance", "architecture"],
    "reviewer_model": "sonnet", "judge_model": "haiku",
    "coverage_unknown": [{"zone": "z"}],
    "findings": [finding(f"F{i}", "HIGH", 0) for i in range(6)],
    "resolved_findings": resolved(1),
}, 2, ("SUSPICIOUS", "judge zeroed 86%"), ("VERDICT: PASS",))

case("boundary: 5 of 6 zeroed (83%) -> not SUSPICIOUS", {
    "diff_loc": 640, "competencies": ["security", "performance", "architecture"],
    "reviewer_model": "sonnet", "judge_model": "haiku",
    "coverage_unknown": [{"zone": "z"}],
    "findings": [finding(f"F{i}", "HIGH", 0) for i in range(5)]
                + [finding("F5", "LOW", 50)],
}, 0, ("VERDICT: PASS",), ("SUSPICIOUS",))

# --- lower bound on the number of zeroed (MIN_JUDGE_KILLS_FOR_SUSPICION) ---------
case("2 LOW zeroed (25, 0) on a pure deletion -> not SUSPICIOUS", {
    "diff_loc": 1453, "competencies": ["architecture", "testing", "planning"],
    "reviewer_model": "sonnet", "judge_model": "haiku",
    "coverage_unknown": [{"zone": "z"}],
    "findings": [finding("L1", "LOW", 25), finding("L2", "LOW", 0)],
}, 0, ("zeroed by judge 100%", "VERDICT: PASS"), ("SUSPICIOUS",))

case("boundary: 3 of 3 zeroed on a big multi-domain diff -> SUSPICIOUS", {
    "diff_loc": 1453, "competencies": ["architecture", "testing", "planning"],
    "reviewer_model": "sonnet", "judge_model": "haiku",
    "coverage_unknown": [{"zone": "z"}],
    "findings": [finding(f"L{i}", "LOW", 0) for i in range(3)],
}, 2, ("SUSPICIOUS", "judge zeroed 100%"), ("VERDICT: PASS",))

case("Run A at scale: 9 of 9 zeroed on a big diff -> SUSPICIOUS", {
    "diff_loc": 837, "competencies": ["security", "performance", "architecture"],
    "reviewer_model": "sonnet", "judge_model": "haiku",
    "coverage_unknown": [{"zone": "z"}],
    "findings": [finding(f"F{i}", "MEDIUM", 0) for i in range(9)],
}, 2, ("SUSPICIOUS", "degenerated"), ("VERDICT: PASS",))

case("drop 50% on a small diff -> only warn, verdict stays PASS", {
    "diff_loc": 120, "competencies": ["security"], "coverage_unknown": [{"zone": "z"}],
    "reviewer_model": "sonnet", "judge_model": "haiku",
    "findings": [finding("F1", "MEDIUM", 10), finding("F2", "MEDIUM", 80)],
}, 0, ("[warn]", "VERDICT: PASS"), ("SUSPICIOUS",))

case("empty Coverage on a diff >300 -> warn about formality", {
    "diff_loc": 400, "competencies": ["security"], "coverage_unknown": [],
    "reviewer_model": "sonnet", "judge_model": "haiku",
    "findings": [],
}, 0, ("Coverage is empty", "[warn]"))

# --- evidence class ceiling ----------------------------------------------
case("behavioural + code-read + score 90 -> ceiling violated", {
    "diff_loc": 100, "competencies": ["security"], "coverage_unknown": [{"zone": "z"}],
    "reviewer_model": "sonnet", "judge_model": "haiku",
    "findings": [finding("F1", "HIGH", 90, evidence_class="code-read",
                         claim_type="behavioural")],
}, 1, ("ceiling 50 not applied",))

case("normative + code-read + score 90 -> ceiling does not apply", {
    "diff_loc": 100, "competencies": ["security"], "coverage_unknown": [{"zone": "z"}],
    "reviewer_model": "sonnet", "judge_model": "haiku",
    "findings": [finding("F1", "HIGH", 90, evidence_class="code-read",
                         claim_type="normative")],
}, 1, (), ("ceiling",))

# --- unknown -----------------------------------------------------------------
case("blocking unknown without FIX -> PASS WITH UNKNOWNS", {
    "diff_loc": 200, "competencies": ["security"],
    "reviewer_model": "sonnet", "judge_model": "haiku",
    "coverage_unknown": [{"zone": "retry path", "intersects_findings": True}],
    "findings": [],
}, 0, ("PASS WITH UNKNOWNS", "UNKNOWN-BLOCKING"))


def test_direct_invocation_refused():
    """A direct run is refused - otherwise the verdict becomes a line in chat again."""
    code, out = run({"findings": [], "diff_loc": 0, "competencies": []}, via_gate=False)
    assert code == 3, f"expected exit 3, got {code}"
    assert "sk-review-gate" in out, "the refusal must name the right command"
    return True


def main() -> int:
    failures = 0
    for name, payload, want_code, want_in, want_not in CASES:
        code, out = run(payload)
        problems = []
        if code != want_code:
            problems.append(f"exit={code}, expected {want_code}")
        for s in want_in:
            if s not in out:
                problems.append(f"missing fragment {s!r}")
        for s in want_not:
            if s in out:
                problems.append(f"unexpected fragment {s!r}")
        if problems:
            failures += 1
            print(f"FAIL {name}")
            for p in problems:
                print(f"       {p}")
        else:
            print(f"ok   {name}")

    # The cases above check the matrix; this one checks that triage.py has one entry point.
    # It is a separate call, not in CASES: there the run always goes via_gate.
    extra = [("direct run refused", test_direct_invocation_refused)]
    for name, fn in extra:
        try:
            fn()
            print(f"ok   {name}")
        except AssertionError as exc:
            failures += 1
            print(f"FAIL {name}\n       {exc}")

    total = len(CASES) + len(extra)
    print(f"\nTOTAL: {total - failures}/{total} passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
