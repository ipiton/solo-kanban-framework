#!/usr/bin/env python3
"""`bin/sk-addon <skill>` -- the project add-on printed into every SKILL.md (project layer, v2.1).

The CLI runs inside a `!` command of a skill, so two properties are load-bearing:
  - I6: exit 0 and a non-empty line on ANY input. A non-zero exit aborts the skill; an empty
    output cannot be told from "the command did not run".
  - the output names its state: heading + text / `none` / `ERROR <reason>`. A swallowed error
    that reads as `none` hides a broken add-on from the model.
Review D1: a symlink is followed only inside the tree. A committed `x.md -> ~/.aws/credentials`
would otherwise print a foreign file into the model's context through a pre-approved command.
Edge 10: the add-on comes from the SESSION's tree (a worktree), not from the main tree.

Every case runs the real script as a subprocess, the way the skill runs it.
"""
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
ADDON = os.path.join(PLUGIN, "bin", "sk-addon")
LIMIT = 32 * 1024

ENV = {k: v for k, v in os.environ.items()
       if not k.startswith(("SOLO_KANBAN_", "CLAUDE_PLUGIN_OPTION_", "CLAUDE_PROJECT_DIR", "GIT_"))}
ENV.update({"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


def run(cwd, *args, **env_over):
    res = subprocess.run([ADDON, *args], cwd=str(cwd), capture_output=True, text=True,
                         env={**ENV, **env_over}, timeout=15)
    # I6 holds for every call in this file, so it is asserted here once.
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip(), "output must never be empty"
    return res.stdout


def repo(path):
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True, env=ENV)
    os.makedirs(os.path.join(path, ".claude", "solo-kanban"))
    return path


def addon_path(root, skill="spec"):
    return os.path.join(root, ".claude", "solo-kanban", f"{skill}.md")


def put(root, body, skill="spec"):
    mode = "wb" if isinstance(body, bytes) else "w"
    with open(addon_path(root, skill), mode) as fh:
        fh.write(body)


# --- the three states ---------------------------------------------------------------

def test_present_addon_is_printed_under_a_heading(tmp_path):
    r = repo(tmp_path / "r")
    put(r, "MARKER-LINE step 3 extra\n")
    out = run(r, "spec")
    assert out == "## Project add-on (.claude/solo-kanban/spec.md)\n\nMARKER-LINE step 3 extra\n"


def test_missing_addon_is_none(tmp_path):
    r = repo(tmp_path / "r")
    assert run(r, "spec") == "project add-on: none\n"


def test_empty_addon_is_heading_not_error(tmp_path):
    # Edge 9: an empty file is a valid (if useless) add-on, not `none` and not an ERROR.
    r = repo(tmp_path / "r")
    put(r, "")
    assert run(r, "spec").startswith("## Project add-on (.claude/solo-kanban/spec.md)")


@pytest.mark.parametrize("args", [[], ["Spec"], ["../spec"], ["spec/x"], ["spec", "x"],
                                  ["spec.md"], [""], ["sp ec"]])
def test_invalid_skill_name_is_an_error_line(tmp_path, args):
    # Catches a name turning into a path: `../x` would read outside the add-on directory.
    r = repo(tmp_path / "r")
    assert run(r, *args) == "project add-on: ERROR invalid skill name\n"


def test_help_exits_zero(tmp_path):
    assert run(tmp_path, "--help").startswith("Usage: sk-addon <skill>")


# --- unreadable add-ons are named errors ---------------------------------------------

def test_too_large_addon_is_an_error(tmp_path):
    # Catches a missing cap: the whole file would land in the model's context.
    r = repo(tmp_path / "r")
    put(r, "x" * (LIMIT + 1))
    assert f"ERROR .claude/solo-kanban/spec.md: larger than {LIMIT} bytes" in run(r, "spec")


def test_addon_at_the_limit_is_printed(tmp_path):
    r = repo(tmp_path / "r")
    put(r, "x" * LIMIT)
    assert run(r, "spec").startswith("## Project add-on")


def test_invalid_utf8_is_an_error(tmp_path):
    r = repo(tmp_path / "r")
    put(r, b"\xff\xfe broken")
    assert "ERROR .claude/solo-kanban/spec.md: not valid UTF-8" in run(r, "spec")


def test_directory_is_an_error(tmp_path):
    r = repo(tmp_path / "r")
    os.makedirs(addon_path(r))
    assert "ERROR .claude/solo-kanban/spec.md: not a regular file" in run(r, "spec")


def test_fifo_does_not_hang(tmp_path):
    # Catches `open()` without O_NONBLOCK: the skill would hang on a FIFO until killed.
    # `run()` carries a timeout, so a regression fails instead of hanging.
    r = repo(tmp_path / "r")
    os.mkfifo(addon_path(r))
    assert "ERROR .claude/solo-kanban/spec.md: not a regular file" in run(r, "spec")


# --- review D1: symlinks are confined to the tree ------------------------------------

def test_symlink_outside_the_tree_is_an_error(tmp_path):
    r = repo(tmp_path / "r")
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET\n")
    os.symlink(secret, addon_path(r))
    out = run(r, "spec")
    assert "TOP-SECRET" not in out
    assert out == "project add-on: ERROR .claude/solo-kanban/spec.md: resolves outside the repository\n"


def test_relative_symlink_climbing_out_is_an_error(tmp_path):
    # Same escape written as `../../..`: the check must use realpath, not the link text.
    r = repo(tmp_path / "r")
    (tmp_path / "secret.txt").write_text("TOP-SECRET\n")
    os.symlink("../../../secret.txt", addon_path(r))
    assert "resolves outside the repository" in run(r, "spec")


def test_symlink_to_a_sibling_prefix_dir_is_outside(tmp_path):
    # Catches a prefix check without the trailing separator: `<root>-evil/x` starts with
    # `<root>` as a string but lies outside the tree.
    r = repo(tmp_path / "r")
    evil = tmp_path / "r-evil"
    evil.mkdir()
    (evil / "x.md").write_text("TOP-SECRET\n")
    os.symlink(evil / "x.md", addon_path(r))
    assert "resolves outside the repository" in run(r, "spec")


def test_dangling_symlink_is_an_error_not_none(tmp_path):
    # Catches a dangling link reading as `none`: the project MEANT an add-on, it is broken.
    r = repo(tmp_path / "r")
    os.symlink(tmp_path / "nowhere.md", addon_path(r))
    assert run(r, "spec") == "project add-on: ERROR .claude/solo-kanban/spec.md: dangling symlink\n"


def test_symlink_inside_the_tree_is_followed(tmp_path):
    # Control for the three above: sharing one add-on between skills by a symlink is legitimate.
    r = repo(tmp_path / "r")
    os.makedirs(os.path.join(r, "docs"))
    with open(os.path.join(r, "docs", "shared.md"), "w") as fh:
        fh.write("SHARED-TEXT\n")
    os.symlink(os.path.join("..", "..", "docs", "shared.md"), addon_path(r))
    assert run(r, "spec").endswith("SHARED-TEXT\n")


# --- which tree: Edge 10 and the root order ------------------------------------------

def _worktree(tmp_path):
    main = repo(tmp_path / "main")
    subprocess.run(["git", "-C", str(main), "commit", "-q", "--allow-empty", "-m", "base"],
                   check=True, env=ENV)
    wt = tmp_path / "wt"
    subprocess.run(["git", "-C", str(main), "worktree", "add", "-q", "-b", "feature/x", str(wt)],
                   check=True, env=ENV)
    return main, wt


def test_worktree_session_does_not_read_the_main_tree_addon(tmp_path):
    # Edge 10: add-ons follow the session's tree, like the planning files.
    main, wt = _worktree(tmp_path)
    put(main, "MAIN-ONLY\n")
    assert run(wt, "spec") == "project add-on: none\n"


def test_worktree_session_reads_its_own_addon(tmp_path):
    main, wt = _worktree(tmp_path)
    put(main, "MAIN-ONLY\n")
    os.makedirs(os.path.join(wt, ".claude", "solo-kanban"))
    put(wt, "WORKTREE-TEXT\n")
    out = run(wt, "spec")
    assert "WORKTREE-TEXT" in out and "MAIN-ONLY" not in out


def test_cwd_tree_wins_over_claude_project_dir(tmp_path):
    # The order is the reverse of sk_config.repo_root() on purpose (review A2): after a `cd`
    # into another worktree the add-on follows the cwd.
    main, wt = _worktree(tmp_path)
    put(main, "MAIN-ONLY\n")
    os.makedirs(os.path.join(wt, ".claude", "solo-kanban"))
    put(wt, "WORKTREE-TEXT\n")
    assert "WORKTREE-TEXT" in run(wt, "spec", CLAUDE_PROJECT_DIR=str(main))


def test_outside_git_falls_back_to_claude_project_dir(tmp_path):
    proj = repo(tmp_path / "proj")
    put(proj, "PROJECT-TEXT\n")
    outside = tmp_path / "outside"
    outside.mkdir()
    assert "PROJECT-TEXT" in run(outside, "spec", CLAUDE_PROJECT_DIR=str(proj))


def test_outside_git_without_project_dir_uses_cwd(tmp_path):
    os.makedirs(tmp_path / ".claude" / "solo-kanban")
    put(tmp_path, "CWD-TEXT\n")
    assert "CWD-TEXT" in run(tmp_path, "spec")


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
