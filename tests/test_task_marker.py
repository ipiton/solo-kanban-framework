#!/usr/bin/env python3
"""Tests for write-task-marker.py: the marker `<git_dir>/task-slug`.

Fixtures are temp git repositories; the developer's global git config is not used.

Run: `python3 tests/test_task_marker.py` (standalone; also collectable by pytest).
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "bin" / "lib" / "write-task-marker.py"


def env():
    e = {k: v for k, v in os.environ.items()
         if not k.startswith(("SOLO_KANBAN_", "CLAUDE_PLUGIN_OPTION_", "GIT_"))}
    e.update({"HOME": tempfile.gettempdir(), "GIT_CONFIG_GLOBAL": os.devnull,
              "GIT_CONFIG_SYSTEM": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})
    return e


def git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, env=env())


def init_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-q")
    git(path, "-c", "user.name=t", "-c", "user.email=t@example.com",
        "commit", "-q", "--allow-empty", "-m", "init")
    return path


def run(cwd, *args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=str(cwd),
                          capture_output=True, text=True, env=env(), timeout=60)


def marker_of(repo: Path) -> Path:
    out = subprocess.run(["git", "-C", str(repo), "rev-parse", "--absolute-git-dir"],
                         capture_output=True, text=True, check=True, env=env()).stdout.strip()
    return Path(out) / "task-slug"


def test_writes_marker_and_is_idempotent():
    with tempfile.TemporaryDirectory() as tmp:
        repo = init_repo(Path(tmp).resolve() / "r")
        res = run(repo, "my-task-1")
        assert res.returncode == 0 and res.stdout.startswith("armed:"), res
        assert marker_of(repo).read_text(encoding="utf-8") == "my-task-1\n"
        res = run(repo, "my-task-1")
        assert res.returncode == 0 and res.stdout.startswith("already armed:"), res
        # also from a subdirectory
        sub = repo / "a" / "b"
        sub.mkdir(parents=True)
        assert run(sub, "my-task-1").returncode == 0


def test_rejects_bad_slug_and_bad_args():
    with tempfile.TemporaryDirectory() as tmp:
        repo = init_repo(Path(tmp).resolve() / "r")
        for bad in ("Bad", "-x", "a b", "a/b", "a_b", ".x", ""):
            res = run(repo, bad)
            assert res.returncode == 4, (bad, res)
            assert "STOP:" in res.stderr
        assert run(repo).returncode == 4
        assert run(repo, "a", "b").returncode == 4
        assert not marker_of(repo).exists()


def test_foreign_marker_needs_replace():
    with tempfile.TemporaryDirectory() as tmp:
        repo = init_repo(Path(tmp).resolve() / "r")
        assert run(repo, "first").returncode == 0
        res = run(repo, "second")
        assert res.returncode == 3 and "foreign marker" in res.stderr, res
        assert marker_of(repo).read_text(encoding="utf-8") == "first\n"
        res = run(repo, "--replace", "second")
        assert res.returncode == 0 and res.stdout.startswith("replaced:"), res
        assert marker_of(repo).read_text(encoding="utf-8") == "second\n"


def test_symlink_marker_is_not_followed_or_replaced():
    with tempfile.TemporaryDirectory() as tmp:
        repo = init_repo(Path(tmp).resolve() / "r")
        target = Path(tmp).resolve() / "victim.txt"
        target.write_text("untouched\n", encoding="utf-8")
        marker_of(repo).symlink_to(target)
        for args in (("evil",), ("--replace", "evil")):
            res = run(repo, *args)
            assert res.returncode == 3 and "not a regular file" in res.stderr, res
        assert target.read_text(encoding="utf-8") == "untouched\n"


def test_worktree_git_dir_is_honoured():
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        main = init_repo(base / "main")
        wt = base / "wt"
        git(main, "worktree", "add", "-q", "-b", "feature/x", str(wt))
        res = run(wt, "wt-task")
        assert res.returncode == 0, res
        wt_marker = marker_of(wt)
        # the worktree git dir is `<main>/.git/worktrees/<name>`, not the main `.git`
        assert wt_marker.parent != marker_of(main).parent
        assert "worktrees" in wt_marker.parts
        assert wt_marker.read_text(encoding="utf-8") == "wt-task\n"
        assert not marker_of(main).exists()


def test_help_works_outside_git():
    with tempfile.TemporaryDirectory() as tmp:
        res = run(Path(tmp), "--help")
        assert res.returncode == 0 and "task-slug" in res.stdout, res
        res = run(Path(tmp).resolve(), "some-slug")
        assert res.returncode == 6, res


def main() -> int:
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failures = 0
    for name, fn in tests:
        try:
            fn()
            print(f"ok   {name}")
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"FAIL {name}: {type(exc).__name__}: {exc}")
    print(f"\nTOTAL: {len(tests) - failures}/{len(tests)} passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
