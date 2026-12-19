#!/usr/bin/env python3
"""Tests for bin/sk-install-git-hooks.

Runs as a script (`python3 tests/test_install_git_hooks.py`, exit 0 = green) and under pytest.

Most cases run the installer from a TEMPORARY plugin layout whose sk-plan /
sk-check-record-action / sk-closure are stubs that log their calls and fail on a staged line
starting with `+BAD`: this checks the installer and the generated hook (trigger, order, fail
closed, paths) independently of the real tools. A separate case uses the REAL sk-plan when it
exists in bin/, and is reported as skipped otherwise.
"""
import os
import shutil
import stat
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
REAL_BIN = os.path.join(PLUGIN, "bin")

ENV = {k: v for k, v in os.environ.items()
       if not k.startswith(("SOLO_KANBAN_", "CLAUDE_PLUGIN_OPTION_", "CLAUDE_PROJECT_DIR", "GIT_"))}
ENV.update({"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "HOME": tempfile.gettempdir(),
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
            "SOLO_KANBAN_PLANNING_DIR": "docs/planning", "SOLO_KANBAN_TASKS_DIR": "tasks"})

STUB = """#!/bin/sh
echo "$(basename "$0") $*" >> "$SK_STUB_LOG"
git diff --cached | grep -q '^+BAD' && { echo "stub $(basename "$0"): BAD line staged" >&2; exit 1; }
exit 0
"""

# The editor guards run on every commit; their stubs only log (pass/fail of the real guards
# is covered by their own tests), so a `+BAD` line still fails at the planning gate.
GUARD_STUB = """#!/bin/sh
echo "$(basename "$0") $*" >> "$SK_STUB_LOG"
exit 0
"""
GUARDS = ["guard-main-branch.py --staged", "guard-review-verdict.py --staged"]


class Report:
    failures = 0
    total = 0
    skipped = []

    def check(self, ok, line):
        self.total += 1
        self.failures += 0 if ok else 1
        print(f"  {'ok    ' if ok else 'MISS  '} {line}")


def sh(args, cwd, env=None, **kw):
    return subprocess.run(args, cwd=cwd, env=env or ENV, capture_output=True, text=True, **kw)


def make_plugin(root):
    """Temporary plugin layout: the real installer + sk_config, stub sk-* tools."""
    bin_dir = os.path.join(root, "plugin", "bin")
    os.makedirs(os.path.join(bin_dir, "lib"))
    shutil.copyfile(os.path.join(REAL_BIN, "sk-install-git-hooks"), os.path.join(bin_dir, "sk-install-git-hooks"))
    os.chmod(os.path.join(bin_dir, "sk-install-git-hooks"), 0o755)
    shutil.copyfile(os.path.join(REAL_BIN, "lib", "sk_config.py"), os.path.join(bin_dir, "lib", "sk_config.py"))
    for name in ("sk-plan", "sk-check-record-action", "sk-closure"):
        path = os.path.join(bin_dir, name)
        with open(path, "w") as fh:
            fh.write(STUB)
        os.chmod(path, 0o755)
    hooks_dir = os.path.join(root, "plugin", "hooks")
    os.makedirs(hooks_dir)
    for name in ("guard-main-branch.py", "guard-review-verdict.py"):
        path = os.path.join(hooks_dir, name)
        with open(path, "w") as fh:
            fh.write(GUARD_STUB)
        os.chmod(path, 0o755)
    return bin_dir


def make_repo(path):
    os.makedirs(path)
    sh(["git", "init", "-q", "-b", "main", path], cwd=path)
    write(path, "README.md", "seed\n")
    sh(["git", "add", "-A"], cwd=path)
    sh(["git", "commit", "-qm", "init"], cwd=path)


def write(repo, rel, body):
    p = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as fh:
        fh.write(body)


def run_all() -> int:
    r = Report()
    area = tempfile.mkdtemp(prefix="sk-install-hooks-")
    try:
        bin_dir = make_plugin(area)
        installer = os.path.join(bin_dir, "sk-install-git-hooks")
        log = os.path.join(area, "stub.log")
        env = {**ENV, "SK_STUB_LOG": log}
        repo = os.path.join(area, "repo")
        make_repo(repo)

        print("=== installer CLI ===")
        res = sh([installer, "--help"], cwd=repo)
        r.check(res.returncode == 0 and "Usage" in res.stdout, f"--help exits 0 (rc={res.returncode})")
        res = sh([installer, "--bogus"], cwd=repo)
        r.check(res.returncode == 2, f"unknown argument -> exit 2 (rc={res.returncode})")
        res = sh([installer], cwd=area)
        r.check(res.returncode == 1 and "not inside a git repository" in res.stderr,
                f"outside a repository -> named refusal (rc={res.returncode})")

        print("=== install ===")
        res = sh([installer], cwd=repo)
        hook = os.path.join(repo, ".git", "hooks", "pre-commit")
        r.check(res.returncode == 0 and os.path.isfile(hook) and os.access(hook, os.X_OK),
                f"installs an executable .git/hooks/pre-commit (rc={res.returncode})")
        text = open(hook).read()
        r.check(bin_dir in text, "hook records the absolute plugin bin dir")
        r.check(text.count("\n") < 120, "generated hook is small")
        res = sh([installer], cwd=repo)
        r.check(res.returncode == 0, "re-install over our own hook is allowed")

        print("=== commits ===")
        write(repo, "src/app.txt", "code\n")
        sh(["git", "add", "-A"], cwd=repo)
        res = sh(["git", "commit", "-qm", "code only"], cwd=repo, env=env)
        calls = open(log).read().splitlines() if os.path.exists(log) else []
        r.check(res.returncode == 0 and calls == GUARDS,
                f"commit without planning files passes, only the editor guards run: {calls}")
        os.remove(log)

        write(repo, "docs/planning/entries/backlog/GOOD.md", "good\n")
        sh(["git", "add", "-A"], cwd=repo)
        res = sh(["git", "commit", "-qm", "good entry"], cwd=repo, env=env)
        calls = open(log).read().splitlines() if os.path.exists(log) else []
        r.check(res.returncode == 0, f"good planning commit passes (rc={res.returncode})")
        r.check([c.split()[0] for c in calls] == ["guard-main-branch.py", "guard-review-verdict.py",
                                                  "sk-plan", "sk-check-record-action", "sk-closure"],
                f"gates run in order: {calls}")
        r.check(calls[:3] == GUARDS + ["sk-plan validate --staged"] and "sk-check-record-action --staged" in calls
                and "sk-closure check --staged" in calls, "gates get the staged flags")

        write(repo, "docs/planning/entries/backlog/BAD.md", "BAD entry\n")
        sh(["git", "add", "-A"], cwd=repo)
        head = sh(["git", "rev-parse", "HEAD"], cwd=repo).stdout
        res = sh(["git", "commit", "-qm", "bad entry"], cwd=repo, env=env)
        r.check(res.returncode != 0 and "gate 'entry catalog integrity' failed" in res.stderr,
                f"bad entry is blocked with a named gate (rc={res.returncode})")
        r.check(sh(["git", "rev-parse", "HEAD"], cwd=repo).stdout == head, "blocked commit created no commit")
        sh(["git", "reset", "-q"], cwd=repo)
        os.remove(os.path.join(repo, "docs/planning/entries/backlog/BAD.md"))

        print("=== fail closed ===")
        # Missing gate tool -> named refusal, not a silent pass.
        os.rename(os.path.join(bin_dir, "sk-closure"), os.path.join(bin_dir, "sk-closure.off"))
        write(repo, "docs/planning/NEXT.md", "x\n")
        sh(["git", "add", "-A"], cwd=repo)
        res = sh(["git", "commit", "-qm", "planning"], cwd=repo, env=env)
        r.check(res.returncode != 0 and "missing or not executable" in res.stderr,
                f"missing tool blocks with a named reason (rc={res.returncode})")
        os.rename(os.path.join(bin_dir, "sk-closure.off"), os.path.join(bin_dir, "sk-closure"))
        # python3 missing -> named refusal. The hook is run directly with a PATH that has only git.
        nopy = os.path.join(area, "nopy")
        os.makedirs(nopy)
        os.symlink(shutil.which("git"), os.path.join(nopy, "git"))
        res = sh(["/bin/sh", hook], cwd=repo, env={**env, "PATH": nopy})
        r.check(res.returncode == 1 and "python3 not found" in res.stderr,
                f"python3 missing -> blocked with a named reason (rc={res.returncode}, {res.stderr.strip()[:60]!r})")
        sh(["git", "reset", "-q"], cwd=repo)

        print("=== foreign hook, --force ===")
        repo2 = os.path.join(area, "repo2")
        make_repo(repo2)
        hook2 = os.path.join(repo2, ".git", "hooks", "pre-commit")
        with open(hook2, "w") as fh:
            fh.write("#!/bin/sh\necho mine\n")
        os.chmod(hook2, 0o755)
        res = sh([installer], cwd=repo2)
        r.check(res.returncode != 0 and "refusing to overwrite" in res.stderr and "echo mine" in open(hook2).read(),
                f"foreign pre-commit is not overwritten (rc={res.returncode})")
        res = sh([installer, "--force"], cwd=repo2)
        backups = [f for f in os.listdir(os.path.dirname(hook2)) if f.startswith("pre-commit.bak.")]
        r.check(res.returncode == 0 and len(backups) == 1
                and "echo mine" in open(os.path.join(os.path.dirname(hook2), backups[0])).read()
                and "sk-install-git-hooks" in open(hook2).read(),
                f"--force backs the foreign hook up and replaces it (backups={backups})")

        print("=== core.hooksPath and worktrees ===")
        repo3 = os.path.join(area, "repo3")
        make_repo(repo3)
        sh(["git", "config", "core.hooksPath", ".githooks"], cwd=repo3)
        res = sh([installer], cwd=repo3)
        r.check(res.returncode == 0 and os.path.isfile(os.path.join(repo3, ".githooks", "pre-commit"))
                and not os.path.exists(os.path.join(repo3, ".git", "hooks", "pre-commit")),
                "core.hooksPath is honoured")
        repo4 = os.path.join(area, "repo4")
        make_repo(repo4)
        wt = os.path.join(area, "wt4")
        sh(["git", "worktree", "add", "-q", wt, "-b", "feature/x"], cwd=repo4)
        res = sh([installer], cwd=wt)
        shared = os.path.join(repo4, ".git", "hooks", "pre-commit")
        r.check(res.returncode == 0 and os.path.isfile(shared), f"worktree install lands in the common hooks dir (rc={res.returncode})")
        write(wt, "docs/planning/entries/backlog/BAD.md", "BAD\n")
        sh(["git", "add", "-A"], cwd=wt)
        res = sh(["git", "commit", "-qm", "bad"], cwd=wt, env=env)
        r.check(res.returncode != 0, f"commit in the linked worktree is gated (rc={res.returncode})")

        print("=== real tools ===")
        real_plan = os.path.join(REAL_BIN, "sk-plan")
        if not os.access(real_plan, os.X_OK):
            r.skipped.append("real sk-plan case: bin/sk-plan not present yet")
            print("  skip  real sk-plan not present yet (catalog-dependent case skipped)")
        else:
            repo5 = os.path.join(area, "repo5")
            make_repo(repo5)
            res = sh([os.path.join(REAL_BIN, "sk-install-git-hooks")], cwd=repo5)
            ok = res.returncode == 0
            write(repo5, "docs/planning/entries/backlog/garbage.md", "not a canonical entry\n")
            sh(["git", "add", "-A"], cwd=repo5)
            res = sh(["git", "commit", "-qm", "garbage entry"], cwd=repo5)
            r.check(ok and res.returncode != 0, f"real sk-plan rejects a garbage entry (rc={res.returncode})")
    finally:
        shutil.rmtree(area, ignore_errors=True)

    for s in r.skipped:
        print("SKIPPED:", s)
    print(f"\nTOTAL: {r.total - r.failures}/{r.total} ok" + ("" if not r.failures else f", {r.failures} mismatches"))
    return r.failures


def test_install_git_hooks():
    assert run_all() == 0


if __name__ == "__main__":
    sys.exit(1 if run_all() else 0)
