#!/usr/bin/env python3
"""Table "triage.py exit code -> gate state" + invariant S1.

The ordinary rows of the table (0/1/2) are boring and nearly self-evident. The point
of the test is the abnormal rows, because the defect the gate was written for lives
there: for `triage.py` **exit 1 is ambiguous**. That is how both an honest FIX
REQUIRED and a traceback inside triage itself end -- no findings file, broken JSON,
unknown severity. Only the presence of the `VERDICT:` line in the report tells them
apart, and that must be checked by the gate, not by the model that just ran the review.

The second invariant checked is W1: the artifact is written in ALL outcomes,
including timeout and crash. A silent file is indistinguishable from "not run yet",
i.e. from fail-open exactly where the gate must be fail-closed. So every row of the
table, without exception, is checked for the artifact's presence and integrity.

S1 is the serialization invariant: the artifact is always valid JSON, pretty-printed
(indent=2), with sorted keys, without \\uXXXX escaping of non-ASCII text, mode 0644
and with no temp files next to it. The reason is not cosmetic: the artifact is read
by another process and by the operator's eyes, and half a JSON or an orphan `.tmp`
next to it is fail-open again.

Run: `python3 tests/test_gate.py` (standalone, no pytest needed; also collectable by pytest).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

LIB_DIR = Path(__file__).resolve().parents[1] / "bin" / "lib"
GATE = LIB_DIR / "gate.py"
TRIAGE = LIB_DIR / "triage.py"

SLUG = "gate-selftest"

# Mirror of GATE_EXIT from gate.py: the gate's exit code must match the state written
# into the artifact. Duplicated on purpose -- the test must not import the constant
# under test, otherwise a gate/exit drift would become invisible.
GATE_EXIT = {"pass": 0, "fix_required": 1, "blocked": 2}

# gate.py looks for triage.py next to itself (`Path(__file__).with_name`), so triage
# can only be replaced by adjacency: gate.py is copied byte-for-byte into a temp
# directory and the needed triage.py -- real or a stub -- is put next to it.
REAL_TRIAGE = TRIAGE.read_text(encoding="utf-8")

# Does not answer within the allotted --timeout. It has no time to print VERDICT --
# the gate must close by itself, without waiting for someone else's decision.
FAKE_TRIAGE_HANGS = """import time
time.sleep(30)
print("VERDICT: PASS")
"""

# VERDICT is in place, the report looks finished -- and an exit code that is not in
# the contract. The row checks that the gate trusts the code, not the text.
FAKE_TRIAGE_BAD_EXIT = """import sys
print("# Triage - stub")
print("VERDICT: PASS")
sys.exit(42)
"""


# Judge reading witness (`judge_quote.py`): CRITICAL/HIGH without a quote close the
# gate. The factory puts a CORRECT quote by default, and `run_gate` writes a file with
# that line into the sandbox root -- so the other cases check their own axis (triage,
# tree, artifact address), not the quote check, and their expectations do not depend on it.
QUOTE_PATH = "src/quote_witness.go"
QUOTE_TEXT = "if owner.ID != req.OwnerID { return errForbidden }"


def finding(fid, severity, score, **kw):
    base = {"id": fid, "path": "src/x.go", "line": 1, "severity": severity,
            "judge_score": score, "description": f"issue {fid}",
            "evidence_class": "grep-verified", "claim_type": "normative",
            "judge_quote_path": QUOTE_PATH, "judge_quote_line": 1,
            "judge_quote": QUOTE_TEXT}
    base.update(kw)
    return base


def payload(findings, **kw):
    base = {"diff_loc": 100, "competencies": ["security"],
            "reviewer_model": "sonnet", "judge_model": "haiku",
            "coverage_unknown": [{"zone": "z"}], "findings": findings}
    base.update(kw)
    return json.dumps(base, ensure_ascii=False)


def make_git(sandbox: Path, spec):
    """A synthetic `.git` in the sandbox. Returns None if the spec is empty.

    Why synthetic and not a real one. The gate resolves the root from **cwd** and
    reads the branch from `HEAD`. If that were left to the environment, the `match`
    case would be green exactly on the branch it was written on and turn red in CI for
    a reason unrelated to the code. The branch must be a test parameter.

    Both forms on purpose: `dir` is the main-tree layout, `file` is a worktree
    (`.git` is a pointer file `gitdir: ...`). The latter is the working case of the pipeline.
    """
    if spec is None:
        return None
    kind, value = spec
    if kind == "file":
        # worktree: .git is a file, HEAD lies in the directory it points to.
        real = sandbox / "gitdir-target"
        real.mkdir()
        (real / "HEAD").write_text(f"ref: refs/heads/{value}\n", encoding="utf-8")
        (sandbox / ".git").write_text(f"gitdir: {real}\n", encoding="utf-8")
        return real
    git_dir = sandbox / ".git"
    git_dir.mkdir()
    head = git_dir / "HEAD"
    if kind == "dir":
        head.write_text(f"ref: refs/heads/{value}\n", encoding="utf-8")
    elif kind == "detached":
        head.write_text(f"{value}\n", encoding="utf-8")
    elif kind == "badbytes":
        head.write_bytes(b"\xff\xfe ref: refs/heads/x\n")
    else:
        raise ValueError(f"unknown .git form: {kind!r}")
    return git_dir


def clean_env():
    """Environment without plugin config: the test must not depend on the developer's shell."""
    return {k: v for k, v in os.environ.items()
            if not k.startswith(("SOLO_KANBAN_", "CLAUDE_PLUGIN_OPTION_"))
            and k != "CLAUDE_PROJECT_DIR"}


def run_gate(triage_src, findings_text, extra=(), *, git=None, git_at=None,
             cwd_sub=None, emit=True, env_extra=None):
    """Run gate.py in a sandbox. Returns the raw outcome without interpretation.

    The sandbox repeats the plugin layout (`bin/lib/gate.py`): the gate's fallback to
    `Path(__file__).parents[2]` must land INSIDE the sandbox, otherwise a test of the
    fallback would write outside it.

    `git` -- spec for `make_git`. `cwd_sub` -- subdirectory the gate is run from
    (checks that the root is taken from cwd, not from the script location). `emit`:
    True -- write via `--emit` into `artifacts/`; False -- the default address
    `<tasks_dir>/<slug>/`, exactly the axis because of which the artifact used to
    land in a foreign tree.

    `cwd=` is ALWAYS passed. Without it the child process inherits the runner's cwd,
    i.e. the real tree -- and the sandbox stops being a sandbox.
    """
    with tempfile.TemporaryDirectory() as tmp:
        sandbox = Path(tmp).resolve()
        lib = sandbox / "bin" / "lib"
        lib.mkdir(parents=True)
        shutil.copy2(GATE, lib / "gate.py")
        shutil.copy2(LIB_DIR / "judge_quote.py", lib / "judge_quote.py")
        shutil.copy2(LIB_DIR / "sk_config.py", lib / "sk_config.py")
        if triage_src is not None:
            (lib / "triage.py").write_text(triage_src, encoding="utf-8")

        # `git_at` -- the subdirectory where `.git` lies. Needed so that the
        # root-from-cwd DIFFERS from the fallback `__file__.parents[2]` (= the
        # sandbox): otherwise the "resolve from cwd" case and the "fallback" case give
        # the same address and tell nothing apart.
        git_root = sandbox / git_at if git_at else sandbox
        git_root.mkdir(parents=True, exist_ok=True)
        make_git(git_root, git)
        # The gate root is from cwd or the fallback to the sandbox: the quote file is in both.
        for root in {sandbox, git_root}:
            (root / QUOTE_PATH).parent.mkdir(parents=True, exist_ok=True)
            (root / QUOTE_PATH).write_text(f"{QUOTE_TEXT}\n", encoding="utf-8")

        findings = sandbox / "findings.json"
        if findings_text is not None:
            if isinstance(findings_text, bytes):
                findings.write_bytes(findings_text)
            else:
                findings.write_text(findings_text, encoding="utf-8")

        run_dir = sandbox / cwd_sub if cwd_sub else sandbox
        run_dir.mkdir(parents=True, exist_ok=True)

        tasks_sub = (env_extra or {}).get("SOLO_KANBAN_TASKS_DIR", "tasks")
        # The directory certainly does not exist in any mode: the gate must create it itself.
        out = (sandbox / "artifacts" / "review-verdict.json" if emit
               else git_root / tasks_sub / SLUG / "review-verdict.json")
        argv = [sys.executable, str(lib / "gate.py"),
                "--findings", str(findings), "--slug", SLUG]
        if emit:
            argv += ["--emit", str(out)]
        argv += list(extra)
        env = clean_env()
        env.update(env_extra or {})
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=60,
                              cwd=str(run_dir), env=env)

        exists = out.exists()
        return {
            "exit": proc.returncode,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "raw": out.read_text(encoding="utf-8") if exists else None,
            "mode": (out.stat().st_mode & 0o777) if exists else None,
            "strays": sorted(p.name for p in out.parent.glob("*.tmp")) if out.parent.exists() else [],
            "findings_path": str(findings),
            "out": str(out),
        }


def check_serialization(res):
    """Invariant S1 + W1: the artifact exists, is whole and fit to be read from outside."""
    raw = res["raw"]
    if raw is None:
        return ["artifact not written - W1 violated: a silent file = fail-open"]

    problems = []
    try:
        doc = json.loads(raw)
    except json.JSONDecodeError as exc:
        return [f"artifact does not parse as JSON: {exc}"]

    if not raw.endswith("\n") or raw.endswith("\n\n"):
        problems.append("there is not exactly one trailing newline")
    if '\n  "gate": ' not in raw:
        problems.append("artifact is not pretty-printed with indent=2 - its diff is unreadable")
    if list(doc) != sorted(doc):
        problems.append("keys are not sorted - the diff is noisy on every run")
    if "\\u04" in raw:
        problems.append("non-ASCII text went into \\uXXXX - ensure_ascii=False lost")
    if doc.get("schema_version") != 1:
        problems.append(f"schema_version={doc.get('schema_version')!r}, expected 1")
    if doc.get("slug") != SLUG:
        problems.append(f"slug={doc.get('slug')!r} - the consumer cannot link the verdict to the task")
    if doc.get("findings") != res["findings_path"]:
        problems.append("the artifact has a wrong findings path - the run cannot be repeated by copy-paste")
    if res["mode"] != 0o644:
        problems.append(f"file mode {oct(res['mode'] or 0)}, expected 0o644")
    if res["strays"]:
        problems.append(f"temp files left next to it: {res['strays']}")
    return problems


CASES = []


def case(name, *, triage=REAL_TRIAGE, findings, exit_code, expect,
         stdout_contains=(), stderr_contains=(), extra=(), outcome_key=None,
         git=None, git_at=None, cwd_sub=None, emit=True, out_is=None, env_extra=None):
    CASES.append({"name": name, "triage": triage, "findings": findings,
                  "exit": exit_code, "expect": expect, "stdout": stdout_contains,
                  "stderr": stderr_contains, "extra": extra, "outcome": outcome_key,
                  "git": git, "git_at": git_at, "cwd_sub": cwd_sub,
                  "emit": emit, "out_is": out_is, "env_extra": env_extra})


# --- regular rows: exit code of triage.py -> gate -----------------------------
case("pass - triage exit 0 -> gate pass",
     findings=payload([finding("F1", "LOW", 50)]),
     exit_code=0,
     expect={"gate": "pass", "reason": "triage_pass", "triage_exit": 0,
             "verdict": "PASS", "detail": ""},
     stdout_contains=("VERDICT: PASS", "GATE: pass"),
     outcome_key="pass")

case("fix - triage exit 1 with VERDICT -> gate fix_required",
     findings=payload([finding("F1", "CRITICAL", 100)]),
     exit_code=1,
     expect={"gate": "fix_required", "reason": "triage_fix_required", "triage_exit": 1,
             "verdict": "FIX REQUIRED", "detail": ""},
     stdout_contains=("FIX REQUIRED", "GATE: fix_required"),
     outcome_key="fix_required")

# --- fix_paths: where the blockers live (consumer: the hook's test-path rule) ---
# The gate stands on the premise "FIX => the model of the world in the code is wrong
# => tests are premature". It holds for findings about production code and is
# UNEXECUTABLE for findings about the tests themselves: the fix of such a finding is
# an edit to a test file, which the same gate forbids. The hook breaks the circle
# (rule 9-bis), but only if the gate told it WHERE the blockers are.
case("fix_paths - only FIX go into the artifact, not DEFER/DROP",
     findings=payload([finding("F1", "CRITICAL", 100, path="a/x_test.go"),
                       finding("F2", "MEDIUM", 75, path="b/defer.go"),
                       finding("F3", "LOW", 25, path="c/drop.go")]),
     exit_code=1,
     expect={"gate": "fix_required", "fix_paths": ["a/x_test.go"]})

case("fix_paths - duplicates collapsed, order stable",
     findings=payload([finding("F1", "CRITICAL", 100, path="z/late_test.go"),
                       finding("F2", "HIGH", 75, path="a/early.go"),
                       finding("F3", "HIGH", 100, path="z/late_test.go")]),
     exit_code=1,
     expect={"gate": "fix_required", "fix_paths": ["a/early.go", "z/late_test.go"]})

case("fix_paths - on pass the list is empty",
     findings=payload([finding("F1", "LOW", 50)]),
     exit_code=0,
     expect={"gate": "pass", "fix_paths": []})

# W1: an abnormal run must give an artifact, and fix_paths in it is empty. On this
# very axis the FIRST implementation broke: it imported `triage.classify` inside
# build_verdict, the import executed the stub and crashed the gate BEFORE the file
# was written. The suite caught it; the case keeps the axis closed.
case("fix_paths - timeout: artifact exists, blockers empty (W1 not violated)",
     triage="import time\ntime.sleep(5)\n",
     findings=payload([finding("F1", "CRITICAL", 100, path="a/x_test.go")]),
     exit_code=2,
     expect={"gate": "blocked", "reason": "triage_timeout", "fix_paths": []},
     extra=("--timeout", "1"))

case("blocked - triage exit 2 (SUSPICIOUS) -> gate blocked",
     findings=payload([finding("F1", "LOW", 10)], judge_model="sonnet"),
     exit_code=2,
     expect={"gate": "blocked", "reason": "triage_suspicious", "triage_exit": 2},
     stdout_contains=("SUSPICIOUS", "GATE: blocked"),
     outcome_key="blocked")

# --- abnormal rows: exactly the same exit 1, but no verdict ---------------------
case("no-input - no findings file: triage crashes with exit 1 -> blocked, NOT fix_required",
     findings=None,
     exit_code=2,
     expect={"gate": "blocked", "reason": "triage_no_verdict", "triage_exit": 1,
             "verdict": None},
     stdout_contains=("GATE: blocked",),
     stderr_contains=("FileNotFoundError",))

case("corrupt-input - broken JSON gives the same exit 1 -> blocked",
     findings="{ this is not JSON",
     exit_code=2,
     expect={"gate": "blocked", "reason": "triage_no_verdict", "triage_exit": 1,
             "verdict": None},
     stderr_contains=("JSONDecodeError",))

case("timeout - triage did not answer -> blocked, artifact still written (W1)",
     triage=FAKE_TRIAGE_HANGS,
     findings=payload([]),
     extra=("--timeout", "1"),
     exit_code=2,
     expect={"gate": "blocked", "reason": "triage_timeout", "triage_exit": None,
             "verdict": None, "triage_stdout": "", "triage_stderr": ""},
     stderr_contains=("did not answer within 1s",))

case("bad-exit-code - VERDICT printed, but code 42 is outside the contract -> blocked",
     triage=FAKE_TRIAGE_BAD_EXIT,
     findings=payload([]),
     exit_code=2,
     expect={"gate": "blocked", "reason": "triage_unexpected_exit", "triage_exit": 42,
             "verdict": "PASS"},
     stderr_contains=("unknown exit code 42",))

# triage.py is missing altogether: the interpreter does not open the file and itself
# returns 2. Only fail-closed is checked. The `reason` field lies here
# (`triage_suspicious`: code 2 is indistinguishable from SUSPICIOUS) -- this
# attribution must not be pinned by a test, otherwise it becomes a contract. Exactly
# one thing matters: the gate is closed, the artifact exists.
case("triage-missing - triage script absent -> the gate is closed all the same",
     triage=None,
     findings=payload([]),
     exit_code=2,
     expect={"gate": "blocked"})


# --- tree check ---------------------------------------------------------------
# What these rows catch. Incident: the review judge read the main tree instead of the
# reviewed branch and gave a confident false verdict (`25 / likely false-positive` on
# two real findings; a repeat with absolute paths gave `75 / real`). Neither triage
# nor the gate saw the divergence -- the verdict had no tree carrier. Axis B of this
# class (which tree the gate is run from) is closed by the check below; axis A (what
# the judge read) is not closed here -- the findings contract has no field derived
# from its reads (that is what the quote check is for).

case("tree - worktree pointer `.git`, branch matched -> check passed",
     git=("file", "bugfix/x"),
     findings=payload([finding("F1", "LOW", 50)], branch="bugfix/x"),
     exit_code=0,
     expect={"gate": "pass", "reason": "triage_pass",
             "tree_check": "match", "tree_branch": "bugfix/x"})

case("tree - branch did not match -> blocked although triage said pass",
     git=("file", "bugfix/x"),
     findings=payload([finding("F1", "LOW", 50)], branch="feature/other"),
     exit_code=2,
     expect={"gate": "blocked", "reason": "tree_mismatch",
             "tree_check": "mismatch", "tree_branch": "bugfix/x"},
     stderr_contains=("tree not confirmed (mismatch)",))

# Invariant I2 (monotonicity), both sides. The check must be able to move the outcome
# ONLY towards `blocked`. If it is ever rewritten as
# `if tree_check == "match": gate = "pass"`, it becomes a second way to get a green
# gate -- a new bypass instead of a new check. No row of the table above would catch
# it: there `branch` is not claimed at all.
case("tree - mismatch on top of fix_required: the outcome moves TOWARDS blocked",
     git=("dir", "bugfix/x"),
     findings=payload([finding("F1", "CRITICAL", 100)], branch="feature/other"),
     exit_code=2,
     expect={"gate": "blocked", "reason": "tree_mismatch", "tree_check": "mismatch"})

case("tree - match on top of fix_required: the check does NOT turn it into pass",
     git=("dir", "bugfix/x"),
     findings=payload([finding("F1", "CRITICAL", 100)], branch="bugfix/x"),
     exit_code=1,
     expect={"gate": "fix_required", "reason": "triage_fix_required",
             "tree_check": "match"})

case("tree - detached HEAD with a claimed branch -> unverifiable, not silence",
     git=("detached", "0123456789abcdef0123456789abcdef01234567"),
     findings=payload([finding("F1", "LOW", 50)], branch="bugfix/x"),
     exit_code=2,
     expect={"gate": "blocked", "reason": "tree_unverifiable",
             "tree_check": "unverifiable", "tree_branch": None})

# Regression: `UnicodeDecodeError` is a subclass of `ValueError`, not `OSError`, and
# was not caught by the former `except`. Broken bytes in `HEAD` crashed the process
# BEFORE `emit()` -- no artifact was created at all, i.e. W1 failed exactly where the
# gate must be fail-closed.
case("tree - broken bytes in HEAD: the artifact EXISTS, the gate is closed (W1 under UnicodeDecodeError)",
     git=("badbytes", None),
     findings=payload([finding("F1", "LOW", 50)], branch="bugfix/x"),
     exit_code=2,
     expect={"gate": "blocked", "reason": "tree_unverifiable", "tree_check": "unverifiable"})

# The same axis from the input side: broken bytes in findings.json. Triage crashes on
# such input itself (exit 1 without VERDICT) -- only one thing matters here: the gate
# reached writing the artifact and did not die with a traceback on the way.
case("tree - broken bytes in the input: the artifact EXISTS, reading branch does not raise",
     findings=b'{"branch": "\xff\xfebugfix/x", "findings": []}',
     exit_code=2,
     expect={"gate": "blocked", "tree_check": "skipped_no_branch"})

# Arming by positive evidence: no claimed branch -- no check. Treating an empty one as
# `blocked` would close a fifth of runs where there is nothing to compare. The silence
# must still be LOUD and go into the artifact.
case("tree - branch not claimed: no check, triage outcome untouched, but said aloud",
     git=("dir", "bugfix/x"),
     findings=payload([finding("F1", "LOW", 50)]),
     exit_code=0,
     expect={"gate": "pass", "reason": "triage_pass",
             "tree_check": "skipped_no_branch", "tree_branch": "bugfix/x"},
     stderr_contains=("tree check NOT performed",))

# --- artifact address: root from cwd, not from the script location ------------
# Regression: the former `REPO_ROOT = __file__.parents[2]` tied the verdict address to
# which COPY of the script was run: calling the main tree's script by absolute path
# from a worktree put the artifact in the main tree, while the hook looks for it in the
# tree of the target file. The case tells two implementations apart by construction:
# `.git` lies in `inner/`, and the fallback `__file__.parents[2]` is the sandbox root,
# i.e. a DIFFERENT directory. They cannot coincide.
case("root - taken from cwd: the artifact lands in the run tree, not in the script tree",
     git=("dir", "bugfix/x"), git_at="inner", cwd_sub="inner/deep/nested",
     findings=payload([finding("F1", "LOW", 50)], branch="bugfix/x"),
     exit_code=0, emit=False, out_is="/inner/tasks/gate-selftest/review-verdict.json",
     expect={"gate": "pass", "tree_check": "match"})

case("root - outside a git tree: fallback to the script location, the artifact exists all the same",
     cwd_sub="nowhere/deep",
     findings=payload([finding("F1", "LOW", 50)]),
     exit_code=0, emit=False, out_is="/tasks/gate-selftest/review-verdict.json",
     expect={"gate": "pass", "tree_check": "skipped_no_branch", "tree_branch": None})

# --- tasks_dir from the plugin config -----------------------------------------
case("tasks_dir - SOLO_KANBAN_TASKS_DIR moves the artifact address",
     git=("dir", "bugfix/x"),
     findings=payload([finding("F1", "LOW", 50)], branch="bugfix/x"),
     exit_code=0, emit=False, env_extra={"SOLO_KANBAN_TASKS_DIR": "work/items"},
     out_is="/work/items/gate-selftest/review-verdict.json",
     expect={"gate": "pass", "tree_check": "match"})

case("tasks_dir - CLAUDE_PLUGIN_OPTION_TASKS_DIR is honoured too",
     git=("dir", "bugfix/x"),
     findings=payload([finding("F1", "LOW", 50)], branch="bugfix/x"),
     exit_code=0, emit=False, env_extra={"CLAUDE_PLUGIN_OPTION_TASKS_DIR": "work/plug",
                                         "SOLO_KANBAN_TASKS_DIR": "work/plug"},
     out_is="/work/plug/gate-selftest/review-verdict.json",
     expect={"gate": "pass", "tree_check": "match"})


def main() -> int:
    failures = 0
    outcomes = {}

    for c in CASES:
        res = run_gate(c["triage"], c["findings"], c["extra"], git=c["git"],
                       git_at=c["git_at"], cwd_sub=c["cwd_sub"], emit=c["emit"],
                       env_extra=c["env_extra"])
        problems = check_serialization(res)
        if c["out_is"] and not res["out"].endswith(c["out_is"]):
            problems.append(f"artifact landed in {res['out']}, expected tail {c['out_is']!r}")
        doc = json.loads(res["raw"]) if res["raw"] else {}

        if res["exit"] != c["exit"]:
            problems.append(f"exit={res['exit']}, expected {c['exit']}")
        for key, want in c["expect"].items():
            got = doc.get(key)
            if got != want:
                problems.append(f"{key}={got!r}, expected {want!r}")
        # The artifact and the return code are one verdict in two carriers. A split
        # means the hook's consumer and the `$?` consumer will see different things.
        if doc and res["exit"] != GATE_EXIT.get(doc.get("gate")):
            problems.append(f"exit {res['exit']} does not mirror gate={doc.get('gate')!r}")
        for s in c["stdout"]:
            if s not in res["stdout"]:
                problems.append(f"no fragment {s!r} in stdout")
        for s in c["stderr"]:
            if s not in res["stderr"]:
                problems.append(f"no fragment {s!r} in stderr")

        if c["outcome"]:
            outcomes[c["outcome"]] = (res["exit"], doc.get("gate"))

        if problems:
            failures += 1
            print(f"FAIL {c['name']}")
            for p in problems:
                print(f"       {p}")
        else:
            print(f"ok   {c['name']}")

    # The three outcomes are distinguishable: both by return code and by artifact
    # field. If the distinction collapses (e.g. blocked starts to return 0), the
    # consumer silently gets fail-open -- the table above would not catch it, its rows are intact.
    name = "three outcomes distinguishable - pass / fix_required / blocked"
    problems = []
    if len(outcomes) != 3:
        problems.append(f"collected {len(outcomes)} outcomes of 3")
    codes = {code for code, _ in outcomes.values()}
    gates = {gate for _, gate in outcomes.values()}
    if codes != {0, 1, 2}:
        problems.append(f"return codes {sorted(codes)}, expected [0, 1, 2]")
    if gates != {"pass", "fix_required", "blocked"}:
        problems.append(f"gate states {sorted(gates)} do not cover all three")
    if problems:
        failures += 1
        print(f"FAIL {name}")
        for p in problems:
            print(f"       {p}")
    else:
        print(f"ok   {name}")

    total = len(CASES) + 1
    print(f"\nTOTAL: {total - failures}/{total} passed")
    return 1 if failures else 0


def test_gate_table():
    """pytest entry point: the whole table must pass."""
    assert main() == 0


if __name__ == "__main__":
    sys.exit(main())
