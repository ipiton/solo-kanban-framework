#!/usr/bin/env python3
"""Tests for hooks/guard-review-verdict.py: the whole decision table plus the failure axes.

Run: `python3 tests/test_guard_review_verdict.py` (standalone) or `pytest tests/test_guard_review_verdict.py`.

The verdict is injected through `verdict_loader`, so blocks A-E are cheap: no git
substitution, no subprocess, no temporary repositories -- only the pure `decide()`.
The blocks check DIFFERENT things:

  A. The decision table -- all 10 rules, including both rows about an unparsed path.
  B. TEST_PATTERNS -- the hook's jurisdiction boundary: a whitelist by file name catches
     every stack and does NOT catch neighbours (`testdata/fixture.go`, `latest_test_report.md`).
  C. Path forms -- absolute, relative, traversal outward and back inward. The same file
     must get one verdict regardless of how the path is written.
  D. 9-bis -- FIX findings that live in tests; and the diagnostics message: it carries the
     slug, artifact address, `reason` from the verdict and a ready gate command. A blind
     `exit 2` is useless: the agent goes looking for a workaround instead of running review.
  E. Invariants the table cannot see row by row:
     E1 "6-9 give ONE code" -- collapsing any row to 0 brings back the defect the hook
        exists for while the row-by-row table stays green;
     E2 the only substantive pass is `gate: pass`;
     E3 denial is exactly 2: in Claude Code `exit 1` does NOT block, so an "almost right"
        return code = silent fail-open;
     E4 a non-test is decided WITHOUT touching the verdict (the hook budget is a failure
        axis: a hook that overruns its timeout is killed and the action is ALLOWED);
     E5 the verdict is read exactly once per decision.
  F. `--staged` mode (e2e, git is the carrier instead of the edit tool).
  G. Task identity -- the marker `<git_dir>/task-slug` (e2e): git-dir resolution in both
     `.git` forms, marker isolation between worktrees, sanitising untrusted content, file
     type rejection, forward-extensible format, "marker vs tree name" conflict, verdict
     branch check, MONOTONICITY (no marker content weakens a denial), and producer/consumer
     agreement on the file name.
  J/K/L. Rule 4-bis -- the nature of the write (decide, PreToolUse adapter, --staged adapter).

BLIND SPOT, named explicitly: blocks A-E hit `decide()`, where `file_path` and `repo_root`
arrive as ready parameters; the axis "which tree do we judge" lives in `main()` /
`find_repo_root()` and is not exercised by them. F, G, K, L close it partly: they use a real
git sandbox. G is deliberately built on a tree where NEITHER the branch NOR the directory
name carries the slug (otherwise the name sources would arm the hook by themselves and the
block would be green without testing the marker).

Isolation: every temporary repository is created with explicit SOLO_KANBAN_TASKS_DIR and
with the developer's global/system git config and HOME disabled.
"""
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.realpath(os.path.dirname(HERE))  # plugin root; only used as a path prefix
GUARD = os.path.join(ROOT, "hooks", "guard-review-verdict.py")

# --- environment isolation (inherited by every subprocess below) -----------------
_ISOLATED_HOME = tempfile.mkdtemp(prefix="guard-home-")
os.environ["SOLO_KANBAN_TASKS_DIR"] = "tasks"
for _k in [k for k in os.environ if k.startswith("CLAUDE_PLUGIN_OPTION_")]:
    del os.environ[_k]
os.environ.pop("SOLO_KANBAN_PLANNING_DIR", None)
os.environ["HOME"] = _ISOLATED_HOME
os.environ["GIT_CONFIG_GLOBAL"] = os.devnull
os.environ["GIT_CONFIG_SYSTEM"] = os.devnull
os.environ["GIT_CONFIG_NOSYSTEM"] = "1"
os.environ["GIT_TERMINAL_PROMPT"] = "0"
for _k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "CLAUDE_PROJECT_DIR"):
    os.environ.pop(_k, None)

# A file name with dashes is not importable as a module -- load by path.
_spec = importlib.util.spec_from_file_location("guard_review_verdict", GUARD)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
decide = _mod.decide

SLUG = "harness-triage-verdict-not-gated"
VERDICT_PATH = os.path.join(ROOT, "tasks", SLUG, "review-verdict.json")

# A representative test file: wherever the axis is not about the file name, use this.
TEST_FILE = "backend/internal/services/context_service_test.go"

STATS = {"total": 0, "fail": 0}


def report(ok, text):
    STATS["total"] += 1
    if not ok:
        STATS["fail"] += 1
    print(f"  {'ok   ' if ok else 'FAIL '} {text}")


def check(label, got, want):
    report(got == want, f"{label}: {got!r} (expected {want!r})")


def armed(**over) -> dict:
    """`load_verdict` extract for a started task (`tasks/<slug>/` found)."""
    record = {"armed": True, "slug": SLUG, "path": VERDICT_PATH,
              "verdict": None, "error": None, "detail": ""}
    record.update(over)
    return record


UNARMED = {"armed": False, "slug": None, "path": None,
           "verdict": None, "error": None, "detail": ""}


def with_verdict(**over) -> dict:
    """Task armed, artifact read; verdict fields follow the gate.py contract."""
    verdict = {"schema_version": 1, "slug": SLUG, "gate": "pass",
               "reason": "triage_pass", "detail": ""}
    verdict.update(over)
    return armed(verdict=verdict)


class Loader:
    """Verdict injection + a call counter (needed by invariant E4)."""

    def __init__(self, record):
        self.record = record
        self.calls = 0

    def __call__(self, repo_root):
        self.calls += 1
        # A copy: `decide` must not depend on getting a shared dict or a fresh one,
        # and must not mutate it.
        return dict(self.record)


CASES = []


def case(block, label, path, record, exit_code, contains=()):
    CASES.append({"block": block, "label": label, "path": path, "record": record,
                  "exit": exit_code, "contains": contains})


# --- A. Decision table: all 10 rules ----------------------------------------------
# Row 1 -- path not parsed in an ARMED task: fail-loud. A silent pass of an
# unintelligible write is worse than a false denial.
case("A", "1  empty path, task armed -> deny",
     "", armed(error="missing"), 2, ("no tool_input.file_path",))
# Row 2 -- the same empty path without a task: nobody to demand a verdict from.
case("A", "2  empty path, task not armed -> pass",
     "", UNARMED, 0)
# Row 3 -- file outside the task's tree: cannot be committed here, the verdict is not about it.
case("A", "3  test outside the task tree -> not our jurisdiction",
     os.path.join(os.path.dirname(ROOT), "sibling-repo", "handler_test.go"),
     armed(error="missing"), 0)
# Row 4 -- not a test: the bulk of writes leaves here, before any I/O.
case("A", "4  not a test (ordinary source) -> silent",
     "backend/internal/services/context_service.go", armed(error="missing"), 0)
# Row 5 -- task not started: the /deep-review -> /write-tests rule does not apply.
case("A", "5  test, task not armed -> pass (ARMING)",
     TEST_FILE, UNARMED, 0)
# Row 6 -- the most common case: /write-tests ran before /deep-review.
case("A", "6  artifact missing -> deny",
     TEST_FILE, armed(error="missing"), 2,
     ("artifact missing", "/deep-review was not run"))
# Row 7 -- unreadable / corrupt JSON: indistinguishable from "no verdict" => same outcome,
# but DIFFERENT text: the operator must be sent to fix exactly what is broken.
case("A", "7a artifact unreadable -> deny",
     TEST_FILE, armed(error="unreadable", detail="Permission denied"), 2,
     ("is unreadable", "Permission denied"))
case("A", "7b artifact does not parse as JSON -> deny",
     TEST_FILE, armed(error="corrupt", detail="Expecting value: line 1"), 2,
     ("does not parse as JSON", "Expecting value"))
# Row 8 -- artifact contract: foreign schema / foreign task / garbage in gate.
case("A", "8a schema_version outside the contract -> deny",
     TEST_FILE, with_verdict(schema_version=2), 2,
     ("incompatible schema", "schema_version=2"))
case("A", "8b verdict of another task -> deny",
     TEST_FILE, with_verdict(slug="another-task"), 2,
     ("another task", "'another-task'"))
case("A", "8c gate outside the contract -> deny",
     TEST_FILE, with_verdict(gate="ok"), 2, ("outside the contract", "gate='ok'"))
# Row 9 -- known non-pass: too early to write tests, the reason is taken from the gate.
case("A", "9a gate=fix_required -> deny",
     TEST_FILE, with_verdict(gate="fix_required", reason="triage_fix_required"), 2,
     ("fix_required", "reason=triage_fix_required"))
case("A", "9b gate=blocked (triage exit 2 = SUSPICIOUS, not 'clean') -> deny",
     TEST_FILE, with_verdict(gate="blocked", reason="triage_suspicious",
                             detail="review pipeline degenerated"), 2,
     ("blocked", "triage_suspicious", "degenerated"))
# Row 10 -- the only substantive pass.
case("A", "10 gate=pass -> pass",
     TEST_FILE, with_verdict(gate="pass"), 0)

# --- axis "a verdict exists but is not an object" ----------------------------------
# `json.load` returns a list/string/number silently; without an explicit check `.get`
# would crash and the hook would land in the generic except -- same outcome 2, but the
# diagnostics would be about AttributeError instead of the subject.
for junk, name in ((["findings"], "list"), ("pass", "string"), (None, "null"), (7, "number")):
    case("A", f"8d verdict is a {name}, not an object -> deny",
         TEST_FILE, armed(verdict=junk), 2, ("is not a JSON object",))

# Case and whitespace in `gate` are not "almost pass". Catches the temptation to
# normalise the value (`.strip().lower()`): a verdict written by the wrong producer must
# be read as garbage, not guessed.
for gate in ("PASS", "Pass", " pass", "pass\n", "passed", "", None):
    case("A", f"8e gate={gate!r} -> garbage, not pass",
         TEST_FILE, with_verdict(gate=gate), 2, ("outside the contract",))

# schema_version of the same meaning but another type: the string "1" != 1.
case("A", "8f schema_version='1' (string) -> deny",
     TEST_FILE, with_verdict(schema_version="1"), 2, ("incompatible schema",))
case("A", "8g schema_version missing -> deny",
     TEST_FILE, armed(verdict={"slug": SLUG, "gate": "pass"}), 2,
     ("incompatible schema",))

# --- B. TEST_PATTERNS: where the hook wakes up and where it does not ---------------
# Every stack that crosses the /deep-review -> /write-tests seam. No verdict => 2.
for path in (
    "backend/internal/handlers/task_handler_test.go",          # Go
    "ml-service/tests/test_predictor.py",                      # Python, test_*
    "scripts/review/gate_test.py",                             # Python, *_test
    "web/src/hooks/useTask.test.ts",                           # TS
    "web/src/pages/Board.test.tsx",
    "frontend/src/lib/api.test.js",
    "frontend/src/lib/api.test.jsx",
    "frontend/src/store/tasks.spec.ts",
    "frontend/src/store/Panel.spec.tsx",
    "frontend/src/util.spec.js",
    "frontend/src/util.spec.jsx",
    "scripts/architecture/no-god-objects_test.sh",             # shell gates
):
    case("B", f"test {os.path.basename(path)} -> under jurisdiction", path,
         armed(error="missing"), 2, ("artifact missing",))

# Neighbours by name. A whitelist was chosen over `*test*` precisely because of them:
# widen the pattern and the hook starts denying edits of fixtures and reports, i.e. work
# the rule does not apply to.
for path in (
    "backend/internal/services/testdata/fixture.go",
    "docs/planning/latest_test_report.md",
    "backend/internal/services/context_service.go",
    "scripts/review/triage.py",
    "web/src/hooks/useTask.ts",
    "tasks/harness-triage-verdict-not-gated/Spec.md",
    "docs/planning/NEXT.md",
    "backend/internal/testing_helpers.go",
    "frontend/src/setupTests.ts",
):
    case("B", f"not a test {os.path.basename(path)} -> silent", path,
         armed(error="missing"), 0)

# File name case: the whitelist matches literally; `HANDLER_TEST.GO` is not `*_test.go`.
# Caveat on the price of these two rows: replacing `fnmatchcase` by `fnmatch` does NOT
# fail them (on POSIX `os.path.normcase` is the identity; the two calls differ only on
# Windows). They record the INTENT ("the name is compared as written").
case("B", "HANDLER_TEST.GO -> no match (name compared as written)",
     "backend/HANDLER_TEST.GO", armed(error="missing"), 0)
case("B", "Board.Test.tsx -> no match (same class)",
     "web/src/Board.Test.tsx", armed(error="missing"), 0)

# --- C. Path forms: one file, one verdict ------------------------------------------
case("C", "absolute path to a test in the task tree",
     os.path.join(ROOT, TEST_FILE), armed(error="missing"), 2, ("artifact missing",))
case("C", "relative path to the same file",
     TEST_FILE, armed(error="missing"), 2, ("artifact missing",))
# Traversal inward: the path looks "outside", realpath brings it into the tree --
# judged by actual location, not by spelling.
case("C", "traversal back into the tree -> judged by realpath",
     "docs/planning/../../backend/handler_test.go", armed(error="missing"), 2,
     ("artifact missing",))
# Traversal outward: the file is physically outside the tree => not our jurisdiction.
case("C", "traversal out of the tree -> pass",
     "../outside-the-tree_test.go", armed(error="missing"), 0)
# A prefix sibling of the root: `<root>-old/x_test.go` starts with the root as a STRING
# but lies in another tree. Without the trailing separator in the comparison it would pass as "inside".
case("C", "prefix sibling of the root (<root>-old) -> pass",
     ROOT + "-old/backend/handler_test.go", armed(error="missing"), 0)
# The root itself as a path: neither a file nor a test, no subject of decision.
case("C", "tree root instead of a file -> pass", ROOT, armed(error="missing"), 0)
case("C", "path outside any repository -> pass",
     "/tmp/scratch/quick_test.go", armed(error="missing"), 0)

# --- D. Rule 9-bis: FIX findings that live in tests --------------------------------
# The cycle this rule breaks: a FIX finding about a test file is fixed only by editing a
# test file, and the same gate that the edit must lift forbids it.
# Each case below goes red from exactly one mutation.
TEST_FILE = ROOT + "/pkg/inline/catalog_liveness_test.go"

case("D", "9-bis  all fix_paths are tests -> writing tests allowed", TEST_FILE,
     with_verdict(gate="fix_required", reason="triage_fix_required",
                  fix_paths=["pkg/inline/catalog_liveness_test.go"]),
     0)
# ANY test is allowed, not only the listed one: the gate invariant is
# "there are no FIX findings in production code", and it holds.
case("D", "9-bis  a neighbouring new test is unblocked too",
     ROOT + "/pkg/inline/probe_test.go",
     with_verdict(gate="fix_required", reason="triage_fix_required",
                  fix_paths=["pkg/inline/catalog_liveness_test.go"]),
     0)
# Mutation 1: a blocker in production code -- the premise of the rule does not hold.
case("D", "9-bis  at least one blocker in production code -> deny", TEST_FILE,
     with_verdict(gate="fix_required", reason="triage_fix_required",
                  fix_paths=["pkg/inline/probe.go"]),
     2, contains=("writing tests is premature",))
# Mutation 2: a mixed list -- "all" means all.
case("D", "9-bis  mixed list (test + production) -> deny", TEST_FILE,
     with_verdict(gate="fix_required", reason="triage_fix_required",
                  fix_paths=["pkg/inline/catalog_liveness_test.go",
                             "cmd/tool/cmd_health.go"]),
     2),
# Mutation 3: an empty list = "blockers unknown", not "there are none".
case("D", "9-bis  fix_paths empty -> deny (unknown != none)", TEST_FILE,
     with_verdict(gate="fix_required", reason="triage_fix_required", fix_paths=[]), 2)
# Mutation 4: an old-schema artifact without the key -- silence does not unblock.
case("D", "9-bis  no fix_paths key at all -> deny", TEST_FILE,
     with_verdict(gate="fix_required", reason="triage_fix_required"), 2)
# Mutation 5: `blocked` is another axis. The review pipeline itself degenerated there.
case("D", "9-bis  gate=blocked is NOT unblocked even by test paths", TEST_FILE,
     with_verdict(gate="blocked", reason="triage_suspicious",
                  fix_paths=["pkg/inline/catalog_liveness_test.go"]),
     2, contains=("writing tests is premature",))
# Mutation 6: fix_paths is not a list (corrupt artifact) -- fail-closed.
case("D", "9-bis  fix_paths is not a list -> deny", TEST_FILE,
     with_verdict(gate="fix_required", reason="triage_fix_required",
                  fix_paths="catalog_liveness_test.go"),
     2)
# Mutation 7: a list element is not a string -- fail-closed, no exception.
case("D", "9-bis  fix_paths element is not a string -> deny", TEST_FILE,
     with_verdict(gate="fix_required", reason="triage_fix_required",
                  fix_paths=["pkg/inline/catalog_liveness_test.go", 42]),
     2)
# Boundary with rule 4: a production file passes regardless of fix_paths -- it is not on
# this seam. The case holds the boundary so 9-bis does not "eat" rule 4.
case("D", "9-bis  a production file passes anyway (rule 4, not 9-bis)",
     ROOT + "/pkg/inline/probe.go",
     with_verdict(gate="fix_required", reason="triage_fix_required",
                  fix_paths=["pkg/inline/probe.go"]),
     0)


def check_case(c) -> list:
    """Run one case. Returns the list of mismatches (empty = ok)."""
    loader = Loader(c["record"])
    rc, message = decide(c["path"], ROOT, loader)
    problems = []
    if rc != c["exit"]:
        problems.append(f"exit={rc}, expected {c['exit']}")
    # Code and text are one verdict in two carriers. A denial without diagnostics reads
    # as "action rejected" and sends the agent looking for a workaround; a pass with
    # stderr text is noise people start to ignore.
    if rc == 2 and not message.strip():
        problems.append("denial without diagnostics -- the agent has nothing to work with")
    if rc == 0 and message:
        problems.append(f"pass with a message: {message[:60]!r}")
    for fragment in c["contains"]:
        if fragment not in message:
            problems.append(f"fragment {fragment!r} not in the message")
    return problems


# --- git sandbox helpers ------------------------------------------------------------
def _git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)


def _init_repo(path, branch, task_slug=None):
    """Create a repo at `path` (`git init`, local identity). `task_slug` -> `tasks/<slug>/.gitkeep`."""
    os.makedirs(path, exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", branch, path], check=True)
    for k, v in (("user.email", "t@t"), ("user.name", "t")):
        subprocess.run(["git", "-C", path, "config", k, v], check=True)
    if task_slug:
        os.makedirs(os.path.join(path, "tasks", task_slug), exist_ok=True)
        # `.gitkeep`: git does not store an empty `tasks/<slug>/`, and without it the task is not armed.
        open(os.path.join(path, "tasks", task_slug, ".gitkeep"), "w").close()


def probe_staged() -> None:
    """Block F -- `--staged` mode: the same contract, but git is the carrier.

    Direct injection into `decide()` is NOT enough here: the subject is the CLI behaviour
    (parsing `sys.argv` BEFORE reading stdin, reading the index, translating the code 2 -> 1).
    So the block is e2e, through subprocess.
    """
    area = tempfile.mkdtemp(prefix="guard-staged-")
    try:
        _probe_staged_body(os.path.realpath(area))
    finally:
        # `finally`, not the last line: any earlier exception would leave a half-created
        # git repository in $TMPDIR forever.
        shutil.rmtree(area, ignore_errors=True)


def _probe_staged_body(area) -> None:
    repo = os.path.join(area, "repo")
    os.makedirs(os.path.join(repo, "backend"))
    # The branch MUST carry SLUG: name candidates come from the branch name (minus the
    # prefix) and the tree directory name, and only the candidate that has
    # `tasks/<slug>/` next to it arms the hook. With branch `bugfix/probe` the block would
    # be green on an unarmed task, testing the wrong thing.
    _init_repo(repo, f"bugfix/{SLUG}", SLUG)
    os.remove(os.path.join(repo, "tasks", SLUG, ".gitkeep"))

    def git(*args, cwd=repo):
        return _git(cwd, *args)

    def write(rel, body="x\n"):
        path = os.path.join(repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(body)
        return path

    def put_verdict(gate):
        """Verdict artifact on DISK -- deliberately not in the index."""
        with open(os.path.join(repo, "tasks", SLUG, "review-verdict.json"),
                  "w", encoding="utf-8") as fh:
            json.dump({"schema_version": 1, "slug": SLUG, "gate": gate,
                       "reason": "", "detail": "", "fix_paths": []}, fh)

    def drop_verdict():
        path = os.path.join(repo, "tasks", SLUG, "review-verdict.json")
        if os.path.exists(path):
            os.remove(path)

    def run_staged():
        res = subprocess.run([sys.executable, GUARD, "--staged"],
                             capture_output=True, text=True, cwd=repo, input="")
        return res.returncode, res.stderr + res.stdout

    def reset_index():
        git("reset", "-q")

    # F-a. Test staged, verdict `pass` => pass.
    write("backend/thing_test.go", "package backend\n")
    git("add", "backend/thing_test.go")
    put_verdict("pass")
    rc, out = run_staged()
    report(rc == 0, f"F-a staged test at gate=pass -> exit {rc} (expected 0)")

    # F-b. The same file, no verdict => denial. Code exactly 1, not 2: `decide()`
    # returns 2, the pre-commit contract requires 1, and the translation is the subject.
    drop_verdict()
    rc, out = run_staged()
    report(rc == 1, f"F-b staged test without a verdict -> exit {rc} (expected 1)")
    report("review-verdict.json" in out or "verdict" in out.lower(),
           "F-b message names the artifact")

    # F-c. A non-test with the same missing verdict => not our seam, pass.
    reset_index()
    write("backend/thing.go", "package backend\n")
    git("add", "backend/thing.go")
    rc, out = run_staged()
    report(rc == 0, f"F-c staged NON-test without a verdict -> exit {rc} (expected 0)")

    # F-d. A path with a space and non-ASCII (accents). Without `-z` git quotes it, `fnmatch` over
    # TEST_PATTERNS does not match and the file passes silently.
    reset_index()
    write("backend/sección dos/naïve file_test.go", "package backend\n")
    git("add", "-A", "backend")
    rc, out = run_staged()
    report(rc == 1, f"F-d path with a space and non-ASCII (accents) -> exit {rc} (expected 1)")

    # F-e. Backward compatibility: WITHOUT arguments the script reads stdin JSON. The
    # mode is parsed before stdin is read, so empty input does not hang the process.
    res = subprocess.run([sys.executable, GUARD],
                         input=json.dumps({"tool_name": "Edit", "tool_input": {}}),
                         capture_output=True, text=True, cwd=repo)
    report(res.returncode in (0, 2),
           f"F-e no arguments reads stdin -> exit {res.returncode} (expected 0 or 2)")

    # F-f. An unknown flag must give the "verdict not issued" code, not 0. Exactly 3, not
    # `!= 0`: the contract distinguishes "not issued" (3) from "violation" (1).
    res = subprocess.run([sys.executable, GUARD, "--no-such-flag"],
                         input="", capture_output=True, text=True, cwd=repo)
    report(res.returncode == 3, f"F-f unknown flag -> exit {res.returncode} (expected 3)")

    # -- MERGE STATE. `git diff --cached` during a merge carries SOMEONE ELSE'S work.
    reset_index()
    drop_verdict()
    # The F cases left untracked junk and NO commits; a merge without shared history is
    # impossible, so a base is committed first -- otherwise `git merge` quietly refuses,
    # MERGE_HEAD does not appear and the case would be green for the wrong reason.
    git("add", "-A")
    git("commit", "-qm", "base for merge probe")
    git("checkout", "-q", "-b", "sidebranch")
    write("backend/foreign_test.go", "package backend\n")
    git("add", "backend/foreign_test.go")
    git("commit", "-qm", "foreign test on sidebranch")
    git("checkout", "-q", f"bugfix/{SLUG}")
    write("backend/mine.go", "package backend\n")
    git("add", "-A")
    git("commit", "-qm", "my work")
    git("merge", "--no-commit", "--no-ff", "sidebranch")
    in_merge = git("rev-parse", "-q", "--verify", "MERGE_HEAD").returncode == 0
    staged_now = git("diff", "--cached", "--name-only").stdout.split()
    rc, out = run_staged()
    report(rc == 0 and in_merge,
           f"G1 merge brings a FOREIGN test -> exit {rc} (expected 0)"
           f"{'' if in_merge else f'  [MERGE_HEAD={in_merge}, staged={staged_now}]'}")

    # G2 -- control: outside a merge, a test is denied again. Without it G1 would be
    # green even with the gate fully removed.
    git("merge", "--abort")
    reset_index()
    write("backend/own_test.go", "package backend\n")
    git("add", "backend/own_test.go")
    rc2, _ = run_staged()
    report(rc2 == 1, f"G2 control: own test outside a merge -> exit {rc2} (expected 1)")

    # -- I. FAILURE BRANCHES of --staged. "Could not check" must differ from "checked, clean".
    reset_index()
    drop_verdict()
    write("backend/late_test.go", "package backend\n")
    git("add", "backend/late_test.go")

    stub = os.path.join(area, "stub")
    os.makedirs(stub, exist_ok=True)
    fake_git = os.path.join(stub, "git")
    with open(fake_git, "w") as fh:
        fh.write("#!/bin/sh\nexit 1\n")
    os.chmod(fake_git, os.stat(fake_git).st_mode | stat.S_IEXEC)
    res = subprocess.run([sys.executable, GUARD, "--staged"],
                         capture_output=True, text=True, cwd=repo, input="",
                         env={**os.environ, "PATH": stub})
    report(res.returncode == 3, f"I1 git unavailable -> exit {res.returncode} (expected 3, not 0)")

    # I2 -- control to I1: with the real git the same staged set is denied.
    res2 = subprocess.run([sys.executable, GUARD, "--staged"],
                          capture_output=True, text=True, cwd=repo, input="")
    report(res2.returncode == 1,
           f"I2 control: live git, test without a verdict -> exit {res2.returncode} (expected 1)")


def probe_marker() -> None:
    """G. Task identity: the marker `<git_dir>/task-slug`.

    An e2e sandbox: the marker and `resolve_git_dir` work with a real git-dir, and the
    directory layout is itself the subject.

    The sandbox branch does NOT carry the slug (`claude/session-...`), nor does the tree
    directory -- otherwise the name sources would arm the hook by themselves and the whole
    block would be green without testing the marker.
    """
    area = tempfile.mkdtemp(prefix="guard-marker-")
    try:
        _probe_marker_body(os.path.realpath(area))
    finally:
        shutil.rmtree(area, ignore_errors=True)


def _probe_marker_body(area) -> None:
    TASK = "kroki-synthesis-thresholds-placement-and-not-tunable"
    BRANCH = "claude/session-9f3a1c"      # carries no slug at all
    WT = "info-inhibitor-alert-cfcc1f"    # the basename is not a slug either
    repo = os.path.join(area, WT)
    os.makedirs(os.path.join(repo, "tasks", TASK))
    os.makedirs(os.path.join(repo, "backend"))
    _init_repo(repo, BRANCH)
    marker = os.path.join(repo, ".git", "task-slug")
    target = os.path.join(repo, "backend", "thing_test.go")

    def run_hook():
        try:
            return subprocess.run(
                [sys.executable, GUARD], input=json.dumps({"tool_input": {"file_path": target}}),
                capture_output=True, text=True, timeout=10).returncode
        except subprocess.TimeoutExpired:
            return 124

    def put_verdict(slug, gate, tree_branch=None):
        payload = {"schema_version": 1, "slug": slug, "gate": gate,
                   "reason": "x", "detail": "", "fix_paths": []}
        if tree_branch:
            payload["tree_branch"] = tree_branch
        d = os.path.join(repo, "tasks", slug)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "review-verdict.json"), "w", encoding="utf-8") as fh:
            json.dump(payload, fh)

    def write_marker(text):
        with open(marker, "w", encoding="utf-8") as fh:
            fh.write(text)

    # G1-G2. resolve_git_dir: both `.git` forms. The second is the declared invariant
    # "markers are not visible to a sibling tree".
    check("G1 resolve_git_dir on an ordinary tree",
          _mod.resolve_git_dir(repo), os.path.join(repo, ".git"))
    subprocess.run(["git", "-C", repo, "commit", "-q", "--allow-empty", "-m", "base"], check=True)
    second = os.path.join(area, "second-tree")
    subprocess.run(["git", "-C", repo, "worktree", "add", "-q", second, "-b", "feature/other"],
                   check=True, capture_output=True)
    write_marker(TASK + "\n")
    check("G2 marker did not leak into a sibling worktree", _mod.read_task_marker(second), None)
    check("G2 marker is alive in its own tree", _mod.read_task_marker(repo), TASK)

    # G3-G4. The content is untrusted input: it resolves into a path.
    for bad, label in ((f"../../{TASK}", "traversal"), ("..", "two dots"), (".", "dot"),
                       ("   ", "spaces"), ("", "empty"), (f"sub/{TASK}", "multi-segment"),
                       (f"a\\{TASK}", "backslash")):
        write_marker(bad)
        check(f"G4 rejected {label}", _mod.read_task_marker(repo), None)

    # G5. The format is extensible FORWARD: an appended second line must not drop the
    # read to None -- otherwise a future field would silently fall back to the branch name.
    write_marker(f"{TASK}\nbugfix/{TASK}\n")
    check("G5 multi-line -> first line", _mod.read_task_marker(repo), TASK)

    # G6. FIFO. `open()` on it blocks until a writer appears and the harness kills the
    # hook and ALLOWS the action. Checks not only the result but that the call returns at all.
    os.remove(marker)
    os.mkfifo(marker)
    check("G6 FIFO does not hang the read", _mod.read_task_marker(repo), None)
    os.remove(marker)

    # G7. No marker => fall back to the name, i.e. the behaviour before the marker.
    check("G7 no marker -> None", _mod.read_task_marker(repo), None)
    check("G7 the name gives no candidate with a directory",
          [c for c in _mod.name_slug_candidates(repo)
           if os.path.isdir(os.path.join(repo, "tasks", c))], [])
    check("G7 without a marker the task is not armed", _mod.load_verdict(repo)["armed"], False)

    # G8. The point of it all: the branch carries no slug, yet the task is recognised.
    write_marker(TASK + "\n")
    rec = _mod.load_verdict(repo)
    check("G8 the marker arms", (rec["armed"], rec["slug"]), (True, TASK))
    check("G8 no verdict -> deny", run_hook(), 2)

    # G9. 5-bis: two sources named DIFFERENT live tasks. A silent preference of either
    # is guessing; the outcome must be a refusal.
    os.makedirs(os.path.join(repo, "tasks", "session-task"), exist_ok=True)
    subprocess.run(["git", "-C", repo, "branch", "-M", "bugfix/session-task"], check=True)
    put_verdict("session-task", "fix_required", "bugfix/session-task")
    put_verdict(TASK, "pass", "bugfix/session-task")
    check("G9 5-bis identity conflict -> deny", run_hook(), 2)
    check("G9 without a marker the tree decides", (os.remove(marker), _mod.load_verdict(repo)["slug"])[1],
          "session-task")
    write_marker(TASK + "\n")
    subprocess.run(["git", "-C", repo, "branch", "-M", BRANCH], check=True)
    shutil.rmtree(os.path.join(repo, "tasks", "session-task"))

    # G10-G11. 6-bis: the slug was recognised ONLY by the marker => the artifact must
    # confirm the branch. A missing field is also a denial (leniency here was fail-open).
    put_verdict(TASK, "pass", "feature/somewhere-else")
    check("G10 foreign tree_branch -> deny", run_hook(), 2)
    put_verdict(TASK, "pass")
    check("G11 tree_branch missing -> deny", run_hook(), 2)
    put_verdict(TASK, "pass", BRANCH)
    check("G11 tree_branch matches -> pass", run_hook(), 0)

    # G12. MONOTONICITY: the marker may only RAISE strictness. Measured where a denial
    # exists even without the marker: the tree name is made speaking for this case
    # (branch `bugfix/<slug>` + its own directory with `fix_required`).
    subprocess.run(["git", "-C", repo, "branch", "-M", "bugfix/session-task"], check=True)
    os.makedirs(os.path.join(repo, "tasks", "session-task"), exist_ok=True)
    put_verdict("session-task", "fix_required", "bugfix/session-task")
    put_verdict(TASK, "pass", "bugfix/session-task")   # a foreign PASS -- the bait
    if os.path.exists(marker):
        os.remove(marker)
    check("G12 baseline: without a marker -> deny", run_hook(), 2)
    for payload, label in (("session-task", "own slug"), ("../../" + TASK, "traversal"),
                           ("", "empty"), ("session-task\nx", "multi-line"),
                           ("no-such-task", "nonexistent task"),
                           (TASK, "FOREIGN slug with gate=pass")):
        write_marker(payload)
        check(f"G12 marker '{label}' does not weaken the denial", run_hook(), 2)
    os.remove(marker)
    subprocess.run(["git", "-C", repo, "branch", "-M", BRANCH], check=True)
    shutil.rmtree(os.path.join(repo, "tasks", "session-task"))

    # G14-G16. DISCRIMINATING cases, each named with the mutation it catches.

    # G14 catches removing `S_ISREG`. A FIFO does not work for this axis (empty: O_NONBLOCK
    # gives EOF; with a writer: a race). A symlink to a character device does: without the
    # type check `read` returns 4096 NUL bytes that pass sanitising as "one name without separators".
    if os.path.exists("/dev/zero"):
        os.symlink("/dev/zero", marker)
        check("G14 symlink to a character device rejected",
              _mod.read_task_marker(repo), None)
        os.remove(marker)
    else:                                            # pragma: no cover
        print("  skip  G14 /dev/zero unavailable on this platform")

    # G15 catches removing the "tree_branch missing" branch. With a live `branch` the
    # neighbouring inequality check catches it, so only a detached HEAD discriminates.
    write_marker(TASK + "\n")
    head = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"],
                          capture_output=True, text=True, check=True).stdout.strip()
    subprocess.run(["git", "-C", repo, "checkout", "-q", "--detach", head], check=True)
    put_verdict(TASK, "pass")
    check("G15 detached HEAD, verdict without tree_branch -> deny", run_hook(), 2)
    put_verdict(TASK, "pass", BRANCH)
    check("G15 detached HEAD, tree_branch present -> also deny (nothing to compare with)",
          run_hook(), 2)
    subprocess.run(["git", "-C", repo, "checkout", "-q", BRANCH], check=True)

    # G16 catches replacing `marker if marker_ok` by `marker or name_hit`: a marker whose
    # directory does not exist must YIELD to the tree name, not arm the hook with a
    # nonexistent task.
    subprocess.run(["git", "-C", repo, "branch", "-M", "bugfix/session-task"], check=True)
    os.makedirs(os.path.join(repo, "tasks", "session-task"), exist_ok=True)
    put_verdict("session-task", "pass", "bugfix/session-task")
    write_marker("no-such-task\n")
    rec = _mod.load_verdict(repo)
    check("G16 a marker without a directory yields to the name", rec["slug"], "session-task")
    check("G16 and does not block on the nonexistent task", run_hook(), 0)
    os.remove(marker)
    subprocess.run(["git", "-C", repo, "branch", "-M", BRANCH], check=True)
    shutil.rmtree(os.path.join(repo, "tasks", "session-task"))

    # G13. Two carriers of the file name: the reader's constant and the literal in the
    # helper that writes it. A divergence would switch the source off SILENTLY.
    cmd = os.path.join(ROOT, "bin", "lib", "write-task-marker.py")
    if os.path.exists(cmd):
        text = open(cmd, encoding="utf-8").read()
        literals = set(re.findall(r'os\.path\.join\(git_dir,\s*"([A-Za-z0-9._-]+)"\)', text))
        check("G13 producer and consumer name the same file",
              literals, {_mod.TASK_MARKER_FILENAME})
    else:  # pragma: no cover
        print("  skip  G13 bin/lib/write-task-marker.py not present yet")


# --- J/K/L. Rule 4-bis: the nature of the write -------------------------------------
# Go fixtures: one test declaration; an import edit is a sync during /implement (package
# move), growth is writing a test.
GO_SRC = 'package x\n\nimport "example.com/old"\n\nfunc TestA(t *testing.T) {}\n'
GO_SRC_IMPORT = GO_SRC.replace("example.com/old", "example.com/new")
GO_SRC_GROW = GO_SRC + "\nfunc TestB(t *testing.T) {}\n"


def probe_rule_4bis() -> None:
    """J. Rule 4-bis on the pure `decide()` + `count_test_decls()`."""
    missing = armed(error="missing")

    # T1. Creation (`before is None`) is writing a test: without a verdict, deny.
    check("T1 creation without a verdict",
          decide(TEST_FILE, ROOT, Loader(missing), (None, GO_SRC))[0], 2)
    check("T1 creation at gate=pass",
          decide(TEST_FILE, ROOT, Loader(with_verdict()), (None, GO_SRC))[0], 0)
    # Creating an empty test file is still creation: "0 declarations" does not make it a sync.
    check("T1 creation of an empty file without a verdict",
          decide(TEST_FILE, ROOT, Loader(missing), (None, ""))[0], 2)

    # T2. An import edit: pass WITHOUT reading the verdict -- 4-bis sits before rows 5-10
    # (the hook budget is a failure axis, see E4).
    loader = Loader(missing)
    rc, message = decide(TEST_FILE, ROOT, loader, (GO_SRC, GO_SRC_IMPORT))
    check("T2 import edit without a verdict -> pass", rc, 0)
    check("T2 the pass is silent", message, "")
    check("T2 the verdict was not read", loader.calls, 0)

    # T3. Growth in declarations goes through the table; the message names the counts,
    # otherwise the agent will not understand why an "import edit" was rejected.
    rc, message = decide(TEST_FILE, ROOT, Loader(missing), (GO_SRC, GO_SRC_GROW))
    check("T3 growth 1->2 without a verdict", rc, 2)
    check("T3 the message names the counts", "was 1, now 2" in message, True)
    check("T3 growth at gate=pass",
          decide(TEST_FILE, ROOT, Loader(with_verdict()), (GO_SRC, GO_SRC_GROW))[0], 0)
    # Growth at non-pass is also a denial: 4-bis does not bypass row 9.
    check("T3 growth at gate=fix_required",
          decide(TEST_FILE, ROOT, Loader(with_verdict(gate="fix_required")),
                 (GO_SRC, GO_SRC_GROW))[0], 2)

    # The `<=` boundary: equality and decrease are a sync (removing a test does not
    # violate "review before tests"). Catches the mutation `<=` -> `<`.
    check("T3 equal counts (1->1) -> pass",
          decide(TEST_FILE, ROOT, Loader(missing), (GO_SRC, GO_SRC_IMPORT))[0], 0)
    check("T3 decrease (2->1) -> pass",
          decide(TEST_FILE, ROOT, Loader(missing), (GO_SRC_GROW, GO_SRC))[0], 0)

    # T5. `*_test.sh` has no declaration convention => 4-bis does not apply, deny as before.
    sh = "scripts/architecture/check_x_test.sh"
    check("T5 *_test.sh: count_test_decls -> None", _mod.count_test_decls(sh, "x\n"), None)
    check("T5 *_test.sh without growth without a verdict -> deny",
          decide(sh, ROOT, Loader(missing), ("#!/bin/sh\n", "#!/bin/sh\n# x\n"))[0], 2)

    # T6. `change=None` explicitly = the behaviour before 4-bis across the whole A-D table.
    drift = [c["label"] for c in CASES
             if decide(c["path"], ROOT, Loader(c["record"]), None)[0] != c["exit"]]
    check("T6 change=None: the outcome of every CASE is unchanged", drift, [])

    # I8. Monotonicity: creation and growth are never softer than the behaviour without
    # `change`. Over the whole table, not one representative. The fixture follows the
    # path's stack: Go text on `.py`/`.ts` gives 0->0, an honest sync, and the "growth" case
    # would silently test something else.
    decl = {"go": "func TestX(t *testing.T) {}\n", "py": "def test_x():\n    pass\n"}
    softer = []
    for c in CASES:
        base = decide(c["path"], ROOT, Loader(c["record"]))[0]
        one = decl.get(os.path.splitext(c["path"])[1][1:], "it('x', () => {})\n")
        for label, change in (("creation", (None, one)), ("growth", (one, one + one))):
            if base != 0 and decide(c["path"], ROOT, Loader(c["record"]), change)[0] == 0:
                softer.append((c["label"], label))
    check("I8 creation/growth do not soften any table row", softer, [])

    # T4. Counting per stack. Each form is a separate row: an uncounted declaration form
    # = a silent pass of adding a test (fail-open on that form).
    count = _mod.count_test_decls
    for label, path, text, want in (
        ("Go function", "a_test.go", "func TestX(t *testing.T) {}\n", 1),
        ("Go testify-suite method", "a_test.go", "func (s *Suite) TestX() {}\n", 1),
        ("Go Benchmark/Fuzz/Example", "a_test.go",
         "func BenchmarkX(b *testing.B) {}\nfunc FuzzX(f *testing.F) {}\nfunc ExampleX() {}\n", 3),
        ("Go helper -- not a test", "a_test.go", "func helperTest(t *testing.T) {}\n", 0),
        ("Go commented out -- not a test", "a_test.go", "// func TestX(t *testing.T) {}\n", 0),
        ("Py def/async def/class", "test_a.py",
         "def test_a():\n    pass\nasync def test_b():\n    pass\nclass TestC:\n"
         "    def test_d(self):\n        pass\n", 4),
        ("Py *_test.py", "a_test.py", "def test_a():\n    pass\n", 1),
        ("Py helper/comment -- not a test", "test_a.py",
         "def helper_test():\n    pass\n# def test_x():\n", 0),
        ("TS it/test.skip/describe", "a.test.ts",
         "describe('x', () => {\n  it('a', () => {})\n  test.skip('b', () => {})\n})\n", 3),
        ("TS it.each(...)(", "a.spec.tsx", "it.each([1, 2])('n=%i', (n) => {})\n", 1),
        ("TS tagged template test.each`", "a.test.js", "test.each`\n a | b\n`('x', fn)\n", 1),
        ("TS neighbours -- not a test", "a.test.ts",
         "// it('x', fn)\nitems('x')\ntesting('y')\nconst it2 = 1\n", 0),
        ("not a test file", "a.go", "func TestX(t *testing.T) {}\n", None),
    ):
        check(f"T4 {label}", count(path, text), want)

    # Budget: `[ \t]`, not `\s`, next to `^` in MULTILINE. A `\s` variant took 2.2 s on
    # 20 000 empty lines, the right one <2 ms; exceeding the PreToolUse timeout = ALLOWING
    # the write. The 0.5 s threshold separates them with margin on both sides.
    slow = []
    for name in ("a_test.go", "test_a.py", "a.test.ts"):
        started = time.monotonic()
        count(name, "\n" * 20000)
        elapsed = time.monotonic() - started
        if elapsed > 0.5:
            slow.append((name, round(elapsed, 2)))
    check("regex budget on 20 000 empty lines (<0.5 s)", slow, [])


def _armed_repo(area, name):
    """e2e sandbox: armed task (branch carries SLUG + `tasks/SLUG/`), no verdict, one
    commit with the test file `backend/a_test.go` = GO_SRC."""
    repo = os.path.join(area, name)
    os.makedirs(os.path.join(repo, "backend"))
    _init_repo(repo, f"bugfix/{SLUG}", SLUG)
    with open(os.path.join(repo, "backend", "a_test.go"), "w", encoding="utf-8") as fh:
        fh.write(GO_SRC)
    subprocess.run(["git", "-C", repo, "add", "-A"], check=True)
    subprocess.run(["git", "-C", repo, "commit", "-qm", "base"], check=True)
    return repo


def probe_rule_4bis_pretooluse() -> None:
    """K. 4-bis through the PreToolUse stdin -- the `edit_change()` adapter.

    Block J cannot see this: `(before, after)` arrive ready there. Here the reconstruction
    of the full text from `Edit` (`old_string`/`new_string`), disk reading for `Write` and
    read refusals are checked.
    """
    area = tempfile.mkdtemp(prefix="guard-4bis-pre-")
    try:
        _probe_rule_4bis_pretooluse_body(os.path.realpath(area))
    finally:
        shutil.rmtree(area, ignore_errors=True)


def _probe_rule_4bis_pretooluse_body(area) -> None:
    repo = _armed_repo(area, "repo")
    existing = os.path.join(repo, "backend", "a_test.go")

    def run(tool_name, **tool_input):
        try:
            res = subprocess.run([sys.executable, GUARD],
                                 input=json.dumps({"tool_name": tool_name,
                                                   "tool_input": tool_input}),
                                 capture_output=True, text=True, timeout=10)
            return res.returncode, res.stderr
        except subprocess.TimeoutExpired:
            return 124, "timeout"

    def edit(old, new, **extra):
        return run("Edit", file_path=existing, old_string=old, new_string=new, **extra)[0]

    # T7. Write to a new path -- creation => deny. Control to T8: without it T8 would be
    # green on an unarmed sandbox too.
    new_path = os.path.join(repo, "backend", "b_test.go")
    check("T7 Write of a new test file", run("Write", file_path=new_path, content=GO_SRC)[0], 2)

    # T8. The point of the rule: an import edit in `_test.go` during /implement passes.
    check("T8 Edit of an import in an existing file", edit("example.com/old", "example.com/new"), 0)
    check("T8 Write over with another import",
          run("Write", file_path=existing, content=GO_SRC_IMPORT)[0], 0)

    # T9. Write over with a new declaration -- growth => deny with counts.
    rc, err = run("Write", file_path=existing, content=GO_SRC_GROW)
    check("T9 Write over with a new func Test", rc, 2)
    check("T9 the message names the counts", "was 1, now 2" in err, True)
    check("T9 Edit that appends a test", edit("func TestA(t *testing.T) {}",
                                             "func TestA(t *testing.T) {}\nfunc TestB(t *testing.T) {}"), 2)

    # Counting over the FULL text, not fragments: neither `old_string` nor `new_string`
    # is a declaration here, yet the result is one. Catches a rollback to fragment counting.
    with open(existing, "w", encoding="utf-8") as fh:
        fh.write(GO_SRC + "\nfunc helperB(t *testing.T) {}\n// func TestC(t *testing.T) {}\n")
    check("context: rename helperB -> TestB", edit("helperB", "TestB"), 2)
    check("context: uncommenting // func TestC(", edit("// func TestC", "func TestC"), 2)

    # Reconstruction ambiguous or impossible => nature unknown => the old denial.
    check("old_string not found", edit("no-such-fragment", "func TestZ("), 2)
    check("old_string ambiguous without replace_all", edit("t *testing.T", "tt *testing.T"), 2)
    check("the same old_string with replace_all", edit("t *testing.T", "tt *testing.T",
                                                      replace_all=True), 0)
    check("old_string empty", edit("", "x"), 2)

    # Disk read refusals -- deny, neither pass nor hang.
    big = os.path.join(repo, "backend", "big_test.go")
    with open(big, "w", encoding="utf-8") as fh:
        fh.write(GO_SRC + "// " + "x" * (_mod.READ_LIMIT + 1) + "\n")
    check("file larger than READ_LIMIT", run("Edit", file_path=big, old_string="example.com/old",
                                             new_string="example.com/new")[0], 2)
    fifo = os.path.join(repo, "backend", "pipe_test.go")
    os.mkfifo(fifo)
    check("FIFO at a test path does not hang the hook",
          run("Write", file_path=fifo, content=GO_SRC)[0], 2)
    os.remove(fifo)

    # Non-string fields are untrusted input => `change=None` => deny.
    check("Edit with old_string=null", run("Edit", file_path=existing, old_string=None,
                                           new_string="x")[0], 2)
    check("Write with content=number", run("Write", file_path=existing, content=1)[0], 2)


def probe_rule_4bis_staged() -> None:
    """L. 4-bis in `--staged` -- the `staged_change()` adapter and `--name-status -z` parsing."""
    area = tempfile.mkdtemp(prefix="guard-4bis-staged-")
    try:
        _probe_rule_4bis_staged_body(os.path.realpath(area))
    finally:
        shutil.rmtree(area, ignore_errors=True)


def _probe_rule_4bis_staged_body(area) -> None:
    repo = _armed_repo(area, "repo")

    def git(*args, cwd=repo):
        return _git(cwd, *args)

    def write(rel, body, cwd=repo):
        path = os.path.join(cwd, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(body)

    def run_staged(cwd=repo):
        res = subprocess.run([sys.executable, GUARD, "--staged"], capture_output=True,
                             text=True, cwd=cwd, input="")
        return res.returncode, res.stderr + res.stdout

    def reset():
        """Index and tree back to the base commit. The verdict is outside git: removed separately."""
        git("reset", "-q", "--hard")
        git("clean", "-qfd")
        verdict = os.path.join(repo, "tasks", SLUG, "review-verdict.json")
        if os.path.exists(verdict):
            os.remove(verdict)

    # T10. `A` -- creation => deny. (The mutation "`A` treated as `M`" is EQUIVALENT and
    # cannot be caught by any case: git reports `A` only for paths absent from `HEAD`, so
    # `cat-file HEAD:<path>` fails => `change=None` => the same denial. The `A` branch in
    # `staged_change()` is explicitness, not protection.)
    write("backend/b_test.go", GO_SRC)
    git("add", "-A")
    check("T10 A: a new test file", run_staged()[0], 1)

    # T11. `M` with an import edit -- a sync => pass with a trace.
    reset()
    write("backend/a_test.go", GO_SRC_IMPORT)
    git("add", "-A")
    rc, out = run_staged()
    check("T11 M: import edit without a verdict", rc, 0)
    check("T11 the 4-bis trace with counts", "4-bis" in out and "backend/a_test.go (1->1)" in out, True)

    # The trace is only for files that WITHOUT 4-bis would have been denied. At `pass` the
    # verdict allowed the pass, and a 4-bis line would overstate the residual bypass rate.
    with open(os.path.join(repo, "tasks", SLUG, "review-verdict.json"), "w",
              encoding="utf-8") as fh:
        json.dump({"schema_version": 1, "slug": SLUG, "gate": "pass", "reason": "",
                   "detail": "", "fix_paths": []}, fh)
    rc, out = run_staged()
    check("T11 at gate=pass there is no 4-bis trace", (rc, "4-bis" in out), (0, False))

    # T12. `M` with a new declaration -- growth => deny.
    reset()
    write("backend/a_test.go", GO_SRC_GROW)
    git("add", "-A")
    rc, out = run_staged()
    check("T12 M: a new func Test", rc, 1)
    check("T12 the message names the counts", "was 1, now 2" in out, True)

    # Renames: `R100` -- the same test under a new name => pass; `R` with growth => deny.
    # Losing the second path in the `-z` parse would turn R into "a file without history".
    reset()
    git("mv", "backend/a_test.go", "backend/renamed_test.go")
    check("R100: git mv without an edit", run_staged()[0], 0)
    reset()
    git("mv", "backend/a_test.go", "backend/renamed_test.go")
    write("backend/renamed_test.go", GO_SRC_GROW)
    git("add", "-A")
    status = git("diff", "--cached", "--name-status").stdout.split()[0]
    check("R with growth: git sees a rename (precondition)", status.startswith("R"), True)
    check("R with growth", run_staged()[0], 1)

    # `git mv helper.go helper_test.go` -- creation of a test, not the rename of a test:
    # `before` is not taken from a non-test. Catches removing the `is_test_path(old)` condition.
    reset()
    write("backend/helper.go", GO_SRC)
    git("add", "-A")
    git("commit", "-qm", "helper")
    git("mv", "backend/helper.go", "backend/helper_test.go")
    status = git("diff", "--cached", "--name-status").stdout.split()[0]
    check("R from a non-test: git sees a rename (precondition)", status.startswith("R"), True)
    check("R from a non-test = test creation", run_staged()[0], 1)
    git("reset", "-q", "--hard", "HEAD~1")

    # `C` (copy detection enabled locally) -- creation.
    reset()
    git("config", "diff.renames", "copies")
    write("backend/copy_test.go", GO_SRC)
    write("backend/a_test.go", GO_SRC_IMPORT)  # copies are searched among modified sources
    git("add", "-A")
    statuses = [line.split()[0][0] for line in git("diff", "--cached", "--name-status")
                .stdout.splitlines()]
    check("C: git sees a copy (precondition)", "C" in statuses, True)
    check("C: a copy of a test = creation", run_staged()[0], 1)
    git("config", "--unset", "diff.renames")

    # First commit (no `HEAD`) -- everything is creation.
    fresh = os.path.join(area, "fresh")
    _init_repo(fresh, f"bugfix/{SLUG}", SLUG)
    write("backend/a_test.go", GO_SRC, cwd=fresh)
    git("add", "backend/a_test.go", cwd=fresh)
    res = subprocess.run([sys.executable, GUARD, "--staged"], capture_output=True,
                         text=True, cwd=fresh, input="")
    check("no HEAD: a test in the first commit", res.returncode, 1)


def main() -> int:
    block_titles = {
        "A": "A. DECISION TABLE -- 10 rules (the only PASS is row 10)",
        "B": "B. TEST_PATTERNS -- jurisdiction boundary",
        "C": "C. PATH FORMS -- one file, one verdict",
        "D": "D. RULE 9-bis -- FIX findings that live in tests",
    }
    shown = set()
    for c in CASES:
        if c["block"] not in shown:
            shown.add(c["block"])
            print(f"\n=== {block_titles[c['block']]} ===")
        problems = check_case(c)
        STATS["total"] += 1
        if problems:
            STATS["fail"] += 1
            print(f"FAIL {c['label']}")
            for p in problems:
                print(f"       {p}")
        else:
            print(f"ok   {c['label']}")

    print("\n=== D. DIAGNOSTICS -- the blocking message ===")
    # The artifact address, slug, gate command with the findings path and the rule
    # reference must be in EVERY denial, not only in convenient cases.
    for label, record in (
        ("artifact missing", armed(error="missing")),
        ("verdict unreadable", armed(error="unreadable", detail="EACCES")),
        ("gate=blocked", with_verdict(gate="blocked", reason="triage_no_verdict")),
        ("foreign schema", with_verdict(schema_version=99)),
    ):
        rc, message = decide(TEST_FILE, ROOT, Loader(record))
        problems = []
        if rc != 2:
            problems.append(f"exit={rc}, expected 2")
        if not message.startswith("BLOCKED"):
            problems.append("message does not start with BLOCKED")
        for fragment in (
            SLUG,                                  # which task
            VERDICT_PATH,                          # where the artifact lives
            "sk-review-gate",                      # what fixes it
            "--findings",                          # findings path in the command
            "--slug",
            "gate=pass",                           # at which state work may go on
            "Step Matrix",                         # whose rule it is
            "exit 2",                              # and why exit 2 != "clean"
            TEST_FILE,                             # what exactly was attempted
        ):
            if fragment not in message:
                problems.append(f"fragment {fragment!r} missing")
        STATS["total"] += 1
        if problems:
            STATS["fail"] += 1
            print(f"FAIL diagnostics: {label}")
            for p in problems:
                print(f"       {p}")
        else:
            print(f"ok   diagnostics: {label}")

    print("\n=== E. INVARIANTS (the row-by-row table does not see them) ===")

    # E1. Rows 6-9 must give ONE code.
    codes = {
        "6 no artifact": decide(TEST_FILE, ROOT, Loader(armed(error="missing")))[0],
        "7 unreadable": decide(TEST_FILE, ROOT, Loader(armed(error="corrupt")))[0],
        "8 outside the contract": decide(TEST_FILE, ROOT, Loader(with_verdict(gate="?")))[0],
        "9 non-pass": decide(TEST_FILE, ROOT, Loader(with_verdict(gate="blocked")))[0],
    }
    report(set(codes.values()) == {2}, f"E1 rows 6-9 are indistinguishable by code: {codes}")

    # E2. The only substantive pass is `pass`. Iterate the whole gate contract.
    passing = [g for g in _mod.KNOWN_GATES
               if decide(TEST_FILE, ROOT, Loader(with_verdict(gate=g)))[0] == 0]
    report(passing == [_mod.PASS_GATE], f"E2 passes only {passing} of {list(_mod.KNOWN_GATES)}")

    # E3. Denial is exactly 2: in Claude Code `exit 1` does NOT block the action.
    all_codes = {decide(c["path"], ROOT, Loader(c["record"]))[0] for c in CASES}
    report(all_codes <= {0, 2}, f"E3 return codes {sorted(all_codes)} within [0, 2]")

    # E4. A non-test is decided without touching the verdict: reading the artifact is
    # I/O, and the hook budget is a failure axis (a hook killed on timeout = an allowed action).
    lazy = []
    for path in ("backend/internal/services/context_service.go",
                 "docs/planning/NEXT.md",
                 os.path.join(os.path.dirname(ROOT), "sibling-repo", "x_test.go")):
        loader = Loader(armed(error="missing"))
        decide(path, ROOT, loader)
        lazy.append((path, loader.calls))
    report(all(calls == 0 for _, calls in lazy),
           f"E4 the verdict is not read for non-tests: {[(os.path.basename(p), n) for p, n in lazy]}")

    # E5. The verdict is read EXACTLY once per decision.
    loader = Loader(with_verdict(gate="pass"))
    decide(TEST_FILE, ROOT, loader)
    report(loader.calls == 1, f"E5 the verdict was read {loader.calls} times (expected 1)")

    print("\n=== F/G/I. --staged MODE (e2e, git is the carrier instead of the edit tool) ===")
    probe_staged()

    print("\n=== G. TASK IDENTITY: the task-slug marker (e2e) ===")
    probe_marker()

    for title, probe in (
        ("J. RULE 4-bis: the nature of the write (decide + count_test_decls)", probe_rule_4bis),
        ("K. RULE 4-bis through PreToolUse (e2e, edit_change)", probe_rule_4bis_pretooluse),
        ("L. RULE 4-bis in --staged (e2e, staged_change)", probe_rule_4bis_staged),
    ):
        print(f"\n=== {title} ===")
        probe()

    total, failed = STATS["total"], STATS["fail"]
    print(f"\nTOTAL: {total - failed}/{total} passed"
          f"{'' if failed else ' -- decision table, failure axes and --staged mode covered'}")
    shutil.rmtree(_ISOLATED_HOME, ignore_errors=True)
    return 1 if failed else 0


def test_guard_review_verdict():
    """pytest entry point: the whole suite is one logical check."""
    assert main() == 0


if __name__ == "__main__":
    sys.exit(main())
