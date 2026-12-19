#!/usr/bin/env python3
"""Tests for hooks/guard-main-branch.py: passes planning, catches code, on both sides.

Runs both as a script (`python3 tests/test_guard_main_branch.py`, exit 0 = all green) and
under pytest (`test_guard_main_branch`).

Layers, and they check DIFFERENT things:
  1. Cases against the pure `decide()` - "planning or code" with the branch and root known.
  2. Fail-closed: a git stub failing on everything, and (G1) a git answering the tree
     resolution but silent on the branch query - unreachable for layer 1.
  3. The "TARGET FILE'S TREE" block - the WHOLE script on an isolated area (temp repository +
     nested worktree + foreign repository). Exists because layer 1 once gave a false green:
     its cases were green with the gate fully disabled, since the branch arrived to them as
     a PARAMETER while the defect lived in `main()`, which obtains it.
  4. The "TIME BUDGET" block - the actual number of git calls (counted by a shim, not by the
     constant) and the invariant "worst case of inner timeouts < hook timeout". A hook killed
     on budget is treated by the harness as PERMISSION, so the budget is a failure axis.
  5. `--staged` mode, merge state, unknown branch, failure branches.

Every temp repository is built with explicit SOLO_KANBAN_* env and no global git config.
"""
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
GUARD = os.path.join(PLUGIN, "hooks", "guard-main-branch.py")

_spec = importlib.util.spec_from_file_location("guard_main_branch", GUARD)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
decide = _mod.decide

EXTRAS = "docs/marketing,campaign,VERSION,scripts/architecture/ratchet.json"
CONFIG_ENV = {
    "SOLO_KANBAN_PLANNING_DIR": "docs/planning",
    "SOLO_KANBAN_INTEGRATION_BRANCH": "main",
    "SOLO_KANBAN_MAIN_BRANCH_EXTRA_PATHS": EXTRAS,
    "SOLO_KANBAN_TASKS_DIR": "tasks",
}


def clean_env(**over):
    """Environment independent of the developer's config: no plugin vars, no global git config."""
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("SOLO_KANBAN_", "CLAUDE_PLUGIN_OPTION_", "CLAUDE_PROJECT_DIR", "GIT_"))}
    home = tempfile.gettempdir()
    env.update(CONFIG_ENV)
    env.update({"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "HOME": home,
                "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})
    env.update(over)
    return env


class Report:
    def __init__(self):
        self.failures = 0
        self.total = 0

    def check(self, ok, line):
        self.total += 1
        self.failures += 0 if ok else 1
        print(f"  {'ok    ' if ok else 'MISS  '} {line}")


def run_all() -> int:
    saved = dict(os.environ)
    os.environ.clear()
    os.environ.update(clean_env())
    try:
        return _run_all()
    finally:
        os.environ.clear()
        os.environ.update(saved)


def _run_all() -> int:
    r = Report()
    ENV = clean_env()
    ROOT = tempfile.mkdtemp(prefix="guard-decide-root-")

    # (branch, file_path) -> expected exit
    MUST_PASS = [
        # Planning on the integration branch - the carve-out the whole thing exists for.
        ("main", "docs/planning/NEXT.md"),
        ("main", "docs/planning/DONE.md"),
        ("main", "docs/planning/tech-debt/P2.md"),
        ("main", "docs/planning/news-scans/2026-07-29.md"),
        ("main", f"{ROOT}/docs/planning/NEXT.md"),  # absolute path
        # Task archive: moving a closed task there is a rename of accepted artifacts.
        ("main", "tasks/archive/some-slug/Spec.md"),
        ("main", "tasks/archive/some-slug/evidence/verify.sh"),
        ("main", f"{ROOT}/tasks/archive/some-slug/requirements.md"),
        # main_branch_extra_paths: a directory entry and exact-file entries.
        ("main", "docs/marketing/market-research.md"),
        ("main", "docs/marketing/researcher-prompt.md"),
        ("main", f"{ROOT}/docs/marketing/market-research.md"),
        ("main", "campaign/40-roadmap.md"),
        ("main", "campaign/card-templates/x.json"),
        ("main", f"{ROOT}/campaign/45-first-cohort.md"),
        ("main", "VERSION"),
        ("main", f"{ROOT}/VERSION"),
        ("main", "docs/planning/../../VERSION"),  # traversal LEADS to an allowed file - legitimate
        ("main", "scripts/architecture/ratchet.json"),
        ("main", f"{ROOT}/scripts/architecture/ratchet.json"),
        # Not the integration branch - the hook does not intervene whatever is edited.
        ("feature/anything", "src/internal/services/context_service.go"),
        ("bugfix/x", "docs/planning/NEXT.md"),
        ("", "src/main.go"),  # detached HEAD
        # Outside the repository - not the hook's jurisdiction.
        ("main", "/tmp/scratch-note.md"),
        ("main", "../outside-the-repo.md"),
        ("main", os.path.join(os.path.dirname(ROOT), "sibling-repo", "main.go")),
        ("main", os.path.join(os.path.expanduser("~"), ".claude", "scheduled-tasks", "x", "SKILL.md")),
    ]

    MUST_BLOCK = [
        # Code on the integration branch - the original meaning of the hook.
        ("main", "src/internal/services/context_service.go"),
        ("main", "web/src/app/routes.tsx"),
        ("main", "CLAUDE.md"),
        ("main", "docs/README.md"),
        ("main", "tasks/some-slug/requirements.md"),
        # Prefix neighbour: without the trailing separator it would pass as "planning".
        ("main", "docs/planning-archive/NEXT.md"),
        ("main", "docs/marketing-assets/logo-spec.md"),
        ("main", "campaign-archive/00.md"),
        ("main", "web/src/App.tsx"),
        # `tasks/archive` boundary: exactly two segments, not the whole `tasks/`.
        ("main", "tasks/archive-old/some-slug/Spec.md"),
        ("main", "tasks/archived/some-slug/Spec.md"),
        # Extra file entries are EXACT: neighbours by name and nested same-named files stay code.
        ("main", "VERSION.md"),
        ("main", "VERSION-old"),
        ("main", "auth/VERSION"),
        ("main", "scripts/architecture/check-ratchet.sh"),
        ("main", "scripts/architecture/ratchet.json.bak"),
        ("main", "scripts/ratchet.json"),
        # Escape through traversal: the path starts "right" and leads into code.
        ("main", "docs/planning/../../src/main.go"),
        ("main", "docs/marketing/../../src/main.go"),
        # Fail-loud: path not parsed.
        ("main", ""),
    ]

    print("=== MUST PASS (exit 0) ===")
    for branch, path in MUST_PASS:
        rc, _ = decide(branch, ROOT, path)
        r.check(rc == 0, f"exit={rc}  [{branch or 'detached'}] {path}")

    print("=== MUST BLOCK (exit 2) ===")
    for branch, path in MUST_BLOCK:
        rc, _ = decide(branch, ROOT, path)
        r.check(rc == 2, f"exit={rc}  [{branch}] {path or '<empty>'}")

    print("=== CONFIGURATION (integration branch, extra paths, planning dir) ===")
    # With no extra paths the formerly whitelisted extras are plain code.
    saved = os.environ["SOLO_KANBAN_MAIN_BRANCH_EXTRA_PATHS"]
    os.environ["SOLO_KANBAN_MAIN_BRANCH_EXTRA_PATHS"] = ""
    for path in ("VERSION", "docs/marketing/x.md", "campaign/x.md", "scripts/architecture/ratchet.json"):
        rc, _ = decide("main", ROOT, path)
        r.check(rc == 2, f"exit={rc} (expected 2)  no extras -> {path} is code")
    rc, _ = decide("main", ROOT, "docs/planning/NEXT.md")
    r.check(rc == 0, f"exit={rc} (expected 0)  no extras -> planning still allowed")
    os.environ["SOLO_KANBAN_MAIN_BRANCH_EXTRA_PATHS"] = saved
    # A directory extra entry given with a trailing slash behaves the same.
    os.environ["SOLO_KANBAN_MAIN_BRANCH_EXTRA_PATHS"] = "campaign/"
    rc, _ = decide("main", ROOT, "campaign/x.md")
    r.check(rc == 0, f"exit={rc} (expected 0)  extra 'campaign/' allows campaign/x.md")
    rc, _ = decide("main", ROOT, "campaign-archive/x.md")
    r.check(rc == 2, f"exit={rc} (expected 2)  extra 'campaign/' does not allow a prefix neighbour")
    os.environ["SOLO_KANBAN_MAIN_BRANCH_EXTRA_PATHS"] = saved
    # Custom integration branch: `main` is just a branch, `trunk` is guarded.
    os.environ["SOLO_KANBAN_INTEGRATION_BRANCH"] = "trunk"
    rc, _ = decide("trunk", ROOT, "src/x.go")
    r.check(rc == 2, f"exit={rc} (expected 2)  integration_branch=trunk guards trunk")
    rc, _ = decide("main", ROOT, "src/x.go")
    r.check(rc == 0, f"exit={rc} (expected 0)  integration_branch=trunk leaves main alone")
    os.environ["SOLO_KANBAN_INTEGRATION_BRANCH"] = "main"
    # Custom planning dir.
    os.environ["SOLO_KANBAN_PLANNING_DIR"] = "plan/board"
    rc, _ = decide("main", ROOT, "plan/board/NEXT.md")
    r.check(rc == 0, f"exit={rc} (expected 0)  planning_dir=plan/board allows its files")
    rc, _ = decide("main", ROOT, "docs/planning/NEXT.md")
    r.check(rc == 2, f"exit={rc} (expected 2)  planning_dir=plan/board: old default dir is code")
    os.environ["SOLO_KANBAN_PLANNING_DIR"] = "docs/planning"
    shutil.rmtree(ROOT, ignore_errors=True)

    print("=== FAIL-CLOSED: git did not answer ===")
    # Regression: an unavailable git once gave rc=0 with empty stderr, i.e. a silent pass.
    stub = tempfile.mkdtemp()
    fake = os.path.join(stub, "git")
    with open(fake, "w") as fh:
        fh.write("#!/bin/sh\nexit 1\n")
    os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
    res = subprocess.run(
        [sys.executable, GUARD],
        input=json.dumps({"tool_name": "Edit", "tool_input": {"file_path": "src/main.go"}}),
        capture_output=True, text=True, cwd=tempfile.gettempdir(),
        env={**ENV, "PATH": stub + os.pathsep + ENV.get("PATH", "")},
    )
    r.check(res.returncode == 2 and "could not determine" in res.stderr.lower(),
            f"exit={res.returncode} stderr={'present' if res.stderr.strip() else 'EMPTY'}")
    shutil.rmtree(stub, ignore_errors=True)

    print("=== TARGET FILE'S TREE (e2e on an isolated area) ===")
    area_root = tempfile.mkdtemp(prefix="guard-probe-")
    repo, foreign = (os.path.join(area_root, n) for n in ("repo", "foreign"))
    # The worktree is nested INSIDE the main tree, as in real life; a sibling location would
    # let case E2 go green for the wrong reason ("target outside the session root").
    wt = os.path.join(repo, ".claude", "worktrees", "probe")
    detached = os.path.join(repo, ".claude", "worktrees", "detached")

    def git(cwd, *args, check=True):
        return subprocess.run(["git", "-C", cwd, *args], check=check, capture_output=True,
                              text=True, env=ENV)

    for path in (repo, foreign):
        os.makedirs(os.path.join(path, "docs", "planning"))
        subprocess.run(["git", "init", "-q", "-b", "main", path], check=True, env=ENV)
        with open(os.path.join(path, "code.go"), "w") as fh:
            fh.write("package main\n")
        with open(os.path.join(path, "docs", "planning", "NEXT.md"), "w") as fh:
            fh.write("# NEXT\n")
        git(path, "add", "-A")
        git(path, "commit", "-qm", "init")
    git(repo, "worktree", "add", "-q", wt, "-b", "feature/probe", "main")
    # Detached HEAD: `branch --show-current` is empty and that is NOT "git is silent".
    git(repo, "worktree", "add", "-q", "--detach", detached, "main")
    os.symlink(os.path.join(repo, "code.go"), os.path.join(wt, "link-to-main.go"))
    os.symlink(os.path.join(wt, "code.go"), os.path.join(repo, "link-to-wt.go"))

    def run_hook(cwd, file_path, payload=None, env=None):
        if payload is None:
            body = json.dumps({"tool_name": "Edit", "tool_input": {"file_path": file_path}})
        elif isinstance(payload, str):
            body = payload
        else:
            body = json.dumps(payload)
        res = subprocess.run([sys.executable, GUARD], input=body, capture_output=True,
                             text=True, cwd=cwd, env=env or ENV)
        return res.returncode, res.stderr

    def make_git_shim(directory, body):
        """A `git` shim in `directory`, already WARMED by one dry run: the first run of a fresh
        executable on macOS can take hundreds of ms, and the hook gives git only 1 s."""
        path = os.path.join(directory, "git")
        with open(path, "w") as fh:
            fh.write(body)
        os.chmod(path, 0o755)
        subprocess.run([path, "--version"], capture_output=True)
        return path

    try:
        CASES = [
            ("E1 worktree/feature -> code in the main tree", wt, os.path.join(repo, "code.go"), 2),
            ("E2 main tree -> code inside the worktree", repo, os.path.join(wt, "code.go"), 0),
            ("E3 new file in a missing directory (main)", wt, os.path.join(repo, "new", "deep", "x.go"), 2),
            ("E4 foreign repository on its own main", wt, os.path.join(foreign, "code.go"), 0),
            ("E5 path outside any repository", wt, os.path.join(tempfile.gettempdir(), "scratch-note.md"), 0),
            ("E6 planning in the main tree", wt, os.path.join(repo, "docs", "planning", "NEXT.md"), 0),
            ("S1 symlink worktree -> code in the main tree", wt, os.path.join(wt, "link-to-main.go"), 2),
            ("S2 symlink main tree -> file in the worktree", repo, os.path.join(repo, "link-to-wt.go"), 0),
            ("D1 detached HEAD of the target tree", wt, os.path.join(detached, "code.go"), 0),
            # W1 wiring: the script itself on a real main tree (the old "probe on current branch").
            ("W1 session in the main tree, code file", repo, os.path.join(repo, "code.go"), 2),
        ]
        for label, cwd, target, expected in CASES:
            rc, _ = run_hook(cwd, target)
            r.check(rc == expected, f"exit={rc} (expected {expected})  {label}")

        # CLAUDE_PROJECT_DIR is an accepted session anchor when the payload carries no cwd.
        rc, _ = run_hook(tempfile.gettempdir(), os.path.join(repo, "code.go"),
                         env={**ENV, "CLAUDE_PROJECT_DIR": repo})
        r.check(rc == 2, f"exit={rc} (expected 2)  A1 session anchor from CLAUDE_PROJECT_DIR")
        # Session in a non-repository dir: nothing to guard.
        rc, _ = run_hook(tempfile.gettempdir(), os.path.join(repo, "code.go"))
        r.check(rc == 0, f"exit={rc} (expected 0)  A2 session outside any repository")

        PAYLOAD_CASES = [
            # R1: base of a relative path taken from os.getcwd() instead of payload["cwd"].
            ("R1 relative path, base from payload.cwd", wt,
             {"cwd": repo, "tool_input": {"file_path": "code.go"}}, 2),
            ("R2 relative path, payload without cwd", repo,
             {"tool_input": {"file_path": "code.go"}}, 2),
            ("J1 broken payload, session in the main tree", repo, "not a json at all", 2),
            # J2: same broken input on a feature branch must NOT become a block.
            ("J2 broken payload, session in worktree/feature", wt, "not a json at all", 0),
        ]
        for label, cwd, payload, expected in PAYLOAD_CASES:
            rc, _ = run_hook(cwd, "", payload=payload)
            r.check(rc == expected, f"exit={rc} (expected {expected})  {label}")

        # P1 - an unreadable directory INSIDE the main tree: git answers `Permission denied`,
        # a non-zero code that is NOT "outside a repository" -> must fail closed.
        locked = os.path.join(repo, "locked")
        os.makedirs(locked, exist_ok=True)
        os.chmod(locked, 0o000)
        try:
            rc, err = run_hook(wt, os.path.join(locked, "x.go"))
            r.check(rc == 2 and "could not determine" in err.lower(),
                    f"exit={rc} (expected 2)  P1 unreadable directory inside the main tree")
        finally:
            os.chmod(locked, 0o755)

        # G1 - git answers the tree resolution and is SILENT on the branch query.
        partial = tempfile.mkdtemp()
        real_git = shutil.which("git")
        make_git_shim(partial,
                      f'#!/bin/sh\nfor a in "$@"; do [ "$a" = "branch" ] && exit 1; done\nexec {real_git} "$@"\n')
        res = subprocess.run(
            [sys.executable, GUARD],
            input=json.dumps({"tool_name": "Edit", "tool_input": {"file_path": os.path.join(repo, "code.go")}}),
            capture_output=True, text=True, cwd=wt,
            env={**ENV, "PATH": partial + os.pathsep + ENV.get("PATH", "")})
        r.check(res.returncode == 2 and "could not determine" in res.stderr.lower(),
                f"exit={res.returncode} (expected 2)  G1 git silent on the branch query")
        shutil.rmtree(partial, ignore_errors=True)

        # === TIME BUDGET === count ACTUAL git calls with a shim.
        def measure_git_calls():
            cnt_dir = tempfile.mkdtemp()
            try:
                log = os.path.join(cnt_dir, "calls.log")
                make_git_shim(cnt_dir, f'#!/bin/sh\necho "$@" >> "{log}"\nexec {shutil.which("git")} "$@"\n')
                os.remove(log)  # the warm-up wrote a line
                t0 = time.monotonic()
                res = subprocess.run(
                    [sys.executable, GUARD],
                    input=json.dumps({"tool_name": "Edit", "tool_input": {"file_path": os.path.join(repo, "code.go")}}),
                    capture_output=True, text=True, cwd=wt,
                    env={**ENV, "PATH": cnt_dir + os.pathsep + ENV.get("PATH", "")})
                lines = open(log).read().splitlines() if os.path.exists(log) else None
                return lines, res, time.monotonic() - t0
            finally:
                shutil.rmtree(cnt_dir, ignore_errors=True)

        # A count is valid only if the hook REACHED a verdict; "git did not answer" is a failed
        # measurement (up to 3 attempts), not a number of calls.
        for attempt in range(1, 4):
            lines, res, elapsed = measure_git_calls()
            unanswered = "could not determine" in res.stderr.lower()
            if not unanswered:
                break
        calls = len(lines or [])
        if unanswered:
            r.check(False, f"NOT MEASURED: the hook did not get git answers in 3 attempts "
                           f"(timeout {_mod.GIT_TIMEOUT_SECONDS}s)")
        else:
            r.check(res.returncode == 2 and "cannot edit" in res.stderr
                    and 0 < calls <= _mod.MAX_GIT_CALLS,
                    f"git calls: {calls} (limit {_mod.MAX_GIT_CALLS}), exit={res.returncode}"
                    + (f", attempt {attempt}" if attempt > 1 else ""))

        worst = _mod.MAX_GIT_CALLS * _mod.GIT_TIMEOUT_SECONDS
        r.check(worst < _mod.HOOK_TIMEOUT_SECONDS,
                f"worst case {worst}s < HOOK_TIMEOUT_SECONDS {_mod.HOOK_TIMEOUT_SECONDS}s")
        hooks_json = os.path.join(PLUGIN, "hooks", "hooks.json")
        if os.path.exists(hooks_json):
            with open(hooks_json) as fh:
                cfg = json.load(fh)
            timeouts = [h["timeout"] for grp in cfg.get("hooks", {}).get("PreToolUse", [])
                        for h in grp.get("hooks", [])
                        if "guard-main-branch.py" in h.get("command", "") and "timeout" in h]
            for t in timeouts:
                r.check(worst < t, f"worst case {worst}s < hooks.json timeout {t}s")
            r.check(bool(timeouts), "hooks.json declares a timeout for guard-main-branch.py")
        else:
            print("  skip  hooks.json not present yet: only HOOK_TIMEOUT_SECONDS was checked")
    finally:
        shutil.rmtree(area_root, ignore_errors=True)

    # ------------------------------------------------------------------ --staged mode
    print("\n=== F. --staged MODE ===")
    s_area = tempfile.mkdtemp(prefix="guard-main-staged-")
    try:
        s_repo = os.path.join(s_area, "repo")
        os.makedirs(os.path.join(s_repo, "docs", "planning"))
        subprocess.run(["git", "init", "-q", "-b", "main", s_repo], check=True, env=ENV)

        def sgit(*args, cwd=None):
            return subprocess.run(["git", "-C", cwd or s_repo, *args], capture_output=True,
                                  text=True, env=ENV)

        def swrite(rel, body="x\n"):
            path = os.path.join(s_repo, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(body)

        def staged(cwd=None, env=None):
            res = subprocess.run([sys.executable, GUARD, "--staged"], capture_output=True,
                                 text=True, cwd=cwd or s_repo, input="", env=env or ENV)
            return res.returncode, res.stderr + res.stdout

        swrite("docs/planning/NEXT.md", "# NEXT\n")
        sgit("add", "-A")
        sgit("commit", "-qm", "init")

        swrite("src/main.go", "package main\n")
        sgit("add", "src/main.go")
        rc, _ = staged()
        r.check(rc == 1, f"F1 main + src/main.go -> exit {rc} (expected 1)")

        sgit("reset", "-q")
        swrite("docs/planning/BUGS.md", "# BUGS\n")
        sgit("add", "docs/planning/BUGS.md")
        rc, _ = staged()
        r.check(rc == 0, f"F2 main + planning/** -> exit {rc} (expected 0)")

        sgit("reset", "-q")
        swrite("VERSION", "0.0.1\n")
        sgit("add", "VERSION")
        rc, _ = staged()
        r.check(rc == 0, f"F3 main + VERSION (in main_branch_extra_paths) -> exit {rc} (expected 0)")

        sgit("reset", "-q")
        sgit("checkout", "-q", "-b", "bugfix/probe")
        swrite("src/main.go", "package main // changed\n")
        sgit("add", "src/main.go")
        rc, _ = staged()
        r.check(rc == 0, f"F4 bugfix/ branch + code -> exit {rc} (expected 0)")

        # F5 - the branch is NOT taken via `rev-parse --abbrev-ref HEAD` (rc=128 without commits).
        fresh = os.path.join(s_area, "fresh")
        os.makedirs(fresh)
        subprocess.run(["git", "init", "-q", "-b", "main", fresh], check=True, env=ENV)
        with open(os.path.join(fresh, "code.go"), "w") as fh:
            fh.write("package main\n")
        subprocess.run(["git", "-C", fresh, "add", "code.go"], capture_output=True, env=ENV)
        rc, _ = staged(cwd=fresh)
        r.check(rc == 1, f"F5 repository WITHOUT commits, main + code -> exit {rc} (expected 1)")

        # F6 - backward compatibility: without arguments the hook reads stdin.
        res = subprocess.run([sys.executable, GUARD],
                             input=json.dumps({"tool_name": "Edit", "tool_input": {"file_path": "x.go"}}),
                             capture_output=True, text=True, cwd=s_repo, env=ENV)
        r.check(res.returncode in (0, 2), f"F6 no arguments reads stdin -> exit {res.returncode} (expected 0 or 2)")

        # F7 - unknown flag: "could not check" is not "clean". `== 3`, not `!= 0`.
        res = subprocess.run([sys.executable, GUARD, "--no-such-flag"], input="",
                             capture_output=True, text=True, cwd=s_repo, env=ENV)
        r.check(res.returncode == 3, f"F7 unknown flag -> exit {res.returncode} (expected 3)")
    finally:
        shutil.rmtree(s_area, ignore_errors=True)

    # ------------------------------------------------------------------ merge state
    print("\n=== G. MERGE STATE (staged != authored) ===")
    # A conflicting merge of a feature branch into the integration branch is the PRESCRIBED way
    # for code to get there; the rule "do not commit code directly" does not apply to it.
    g_area = tempfile.mkdtemp(prefix="guard-main-merge-")
    try:
        g_repo = os.path.join(g_area, "repo")
        os.makedirs(os.path.join(g_repo, "src"))
        subprocess.run(["git", "init", "-q", "-b", "main", g_repo], check=True, env=ENV)

        def ggit(*args):
            return subprocess.run(["git", "-C", g_repo, *args], capture_output=True, text=True, env=ENV)

        def gwrite(rel, body):
            path = os.path.join(g_repo, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(body)

        def grun():
            res = subprocess.run([sys.executable, GUARD, "--staged"], capture_output=True,
                                 text=True, cwd=g_repo, input="", env=ENV)
            return res.returncode

        gwrite("src/app.go", "package main // base\n")
        ggit("add", "-A")
        ggit("commit", "-qm", "init")
        ggit("checkout", "-q", "-b", "feature/task")
        gwrite("src/app.go", "package main // feature\n")
        ggit("commit", "-qam", "feat")
        ggit("checkout", "-q", "main")
        gwrite("src/app.go", "package main // main-side\n")
        ggit("commit", "-qam", "mainside")

        ggit("merge", "feature/task", "--no-edit")
        gwrite("src/app.go", "package main // resolved\n")
        ggit("add", "src/app.go")
        merge_head = ggit("rev-parse", "-q", "--verify", "MERGE_HEAD")
        rc = grun()
        r.check(rc == 0 and merge_head.returncode == 0,
                f"G1 conflicting merge feature->main -> exit {rc} (expected 0)")

        # G2 - control on the same area AFTER the merge: without it G1 would be green with the
        # gate fully removed.
        ggit("commit", "-qm", "merge done", "--no-verify")
        gwrite("src/app.go", "package main // direct edit on main\n")
        ggit("add", "src/app.go")
        rc2 = grun()
        r.check(rc2 == 1, f"G2 control: direct edit on main after the merge -> exit {rc2} (expected 1)")
    finally:
        shutil.rmtree(g_area, ignore_errors=True)

    # ------------------------------------------------------------------ branch unknown
    print("\n=== H. BRANCH UNKNOWN (detached HEAD != broken refs) ===")
    h_area = tempfile.mkdtemp(prefix="guard-main-headless-")
    try:
        h_repo = os.path.join(h_area, "repo")
        os.makedirs(os.path.join(h_repo, "src"))
        subprocess.run(["git", "init", "-q", "-b", "main", h_repo], check=True, env=ENV)
        with open(os.path.join(h_repo, "seed.txt"), "w") as fh:
            fh.write("seed\n")
        subprocess.run(["git", "-C", h_repo, "add", "-A"], capture_output=True, env=ENV)
        subprocess.run(["git", "-C", h_repo, "commit", "-qm", "init"], capture_output=True, env=ENV)
        with open(os.path.join(h_repo, "src", "main.go"), "w") as fh:
            fh.write("package main\n")
        subprocess.run(["git", "-C", h_repo, "add", "src/main.go"], capture_output=True, env=ENV)

        def hrun():
            return subprocess.run([sys.executable, GUARD, "--staged"], capture_output=True,
                                  text=True, cwd=h_repo, input="", env=ENV)

        # H1 - broken refs: the repository is readable but the branch name is not -> loud, 3.
        refs_dir = os.path.join(h_repo, ".git", "refs", "heads")
        os.chmod(refs_dir, 0o000)
        try:
            res = hrun()
        finally:
            os.chmod(refs_dir, 0o755)
        r.check(res.returncode == 3 and "VERDICT NOT REACHED" in res.stderr,
                f"H1 broken refs -> exit {res.returncode} (expected 3, loud)")

        # H2 - a real detached HEAD: no branch name by design, the rule does not apply.
        subprocess.run(["git", "-C", h_repo, "checkout", "-q", "--detach", "HEAD"], capture_output=True, env=ENV)
        subprocess.run(["git", "-C", h_repo, "add", "src/main.go"], capture_output=True, env=ENV)
        res2 = hrun()
        r.check(res2.returncode == 0, f"H2 detached HEAD -> exit {res2.returncode} (expected 0)")
    finally:
        shutil.rmtree(h_area, ignore_errors=True)

    # ------------------------------------------------------------------ failure branches
    print("\n=== I. FAILURE BRANCHES (crash, git unavailable) ===")
    # A crash of the guard must not read as a verdict. Codes differ BY MODE: a Claude hook
    # blocks only on exit 2, the --staged contract wants "verdict not reached" = 3.
    i_area = tempfile.mkdtemp(prefix="guard-main-failmodes-")
    try:
        i_repo = os.path.join(i_area, "repo")
        os.makedirs(os.path.join(i_repo, "src"))
        subprocess.run(["git", "init", "-q", "-b", "main", i_repo], check=True, env=ENV)
        with open(os.path.join(i_repo, "seed.txt"), "w") as fh:
            fh.write("seed\n")
        subprocess.run(["git", "-C", i_repo, "add", "-A"], capture_output=True, env=ENV)
        subprocess.run(["git", "-C", i_repo, "commit", "-qm", "init"], capture_output=True, env=ENV)
        with open(os.path.join(i_repo, "src", "main.go"), "w") as fh:
            fh.write("package main\n")
        subprocess.run(["git", "-C", i_repo, "add", "src/main.go"], capture_output=True, env=ENV)

        # A MUTATED COPY in a temporary plugin layout (hooks/ + bin/lib/): the real file is untouched.
        mut_plugin = os.path.join(i_area, "plugin")
        os.makedirs(os.path.join(mut_plugin, "hooks"))
        os.makedirs(os.path.join(mut_plugin, "bin", "lib"))
        shutil.copyfile(os.path.join(PLUGIN, "bin", "lib", "sk_config.py"),
                        os.path.join(mut_plugin, "bin", "lib", "sk_config.py"))
        mut_hook = os.path.join(mut_plugin, "hooks", "guard-main-branch.py")
        with open(GUARD, encoding="utf-8") as fh:
            src = fh.read()
        anchor = 'def decide(branch: str, root: str, file_path: str, pc=None) -> tuple[int, str]:'
        assert anchor in src, "decide() signature changed - update the injection anchor"
        body_start = src.index(anchor)
        doc_end = src.index('"""', src.index('"""', body_start) + 3) + 3  # end of decide()'s docstring
        with open(mut_hook, "w", encoding="utf-8") as fh:
            fh.write(src[:doc_end] + '\n    raise RuntimeError("probe crash")' + src[doc_end:])

        res = subprocess.run([sys.executable, mut_hook, "--staged"], capture_output=True,
                             text=True, cwd=i_repo, input="", env=ENV)
        r.check(res.returncode == 3 and "VERDICT NOT REACHED" in res.stderr,
                f"I1 crash in --staged -> exit {res.returncode} (expected 3, not 1)")

        res = subprocess.run([sys.executable, mut_hook],
                             input=json.dumps({"tool_name": "Edit", "tool_input": {"file_path": "src/main.go"}}),
                             capture_output=True, text=True, cwd=i_repo, env=ENV)
        r.check(res.returncode == 2 and "BLOCKED" in res.stderr,
                f"I2 crash in stdin mode -> exit {res.returncode} (expected 2)")

        # I3 - git entirely unavailable: "could not check" != "checked, clean".
        i_stub = os.path.join(i_area, "stub")
        os.makedirs(i_stub)
        fakegit = os.path.join(i_stub, "git")
        with open(fakegit, "w") as fh:
            fh.write("#!/bin/sh\nexit 1\n")
        os.chmod(fakegit, os.stat(fakegit).st_mode | stat.S_IEXEC)
        res = subprocess.run([sys.executable, GUARD, "--staged"], capture_output=True, text=True,
                             cwd=i_repo, input="", env={**ENV, "PATH": i_stub})
        r.check(res.returncode == 3, f"I3 git unavailable -> exit {res.returncode} (expected 3, not 0)")

        # I4 - rebase: a conflicting rebase is finished with a plain `git commit`; HEAD is
        # detached during it => not the integration branch => the rule does not apply.
        rb = os.path.join(i_area, "rb")
        os.makedirs(os.path.join(rb, "src"))
        subprocess.run(["git", "init", "-q", "-b", "main", rb], check=True, env=ENV)

        def rbgit(*a):
            return subprocess.run(["git", "-C", rb, *a], capture_output=True, text=True, env=ENV)

        def rbwrite(rel, body):
            path = os.path.join(rb, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(body)

        rbwrite("src/app.go", "package main // base\n")
        rbgit("add", "-A")
        rbgit("commit", "-qm", "base")
        rbgit("checkout", "-q", "-b", "topic")
        rbwrite("src/app.go", "package main // topic\n")
        rbgit("commit", "-qam", "topic")
        rbgit("checkout", "-q", "main")
        rbwrite("src/app.go", "package main // mainline\n")
        rbgit("commit", "-qam", "mainline")
        rbgit("checkout", "-q", "topic")
        rbgit("rebase", "main")
        rbwrite("src/app.go", "package main // rebased\n")
        rbgit("add", "src/app.go")
        res = subprocess.run([sys.executable, GUARD, "--staged"], capture_output=True, text=True,
                             cwd=rb, input="", env=ENV)
        r.check(res.returncode == 0, f"I4 conflicting rebase -> exit {res.returncode} (expected 0)")
    finally:
        shutil.rmtree(i_area, ignore_errors=True)

    print(f"\nTOTAL: {r.total - r.failures}/{r.total} ok"
          + ("" if r.failures == 0 else f", {r.failures} mismatches"))
    return r.failures


def test_guard_main_branch():
    assert run_all() == 0


if __name__ == "__main__":
    sys.exit(1 if run_all() else 0)
