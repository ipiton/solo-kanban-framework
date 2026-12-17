"""Shared configuration for solo-kanban scripts.

Every value can come from (highest priority first):
  1. env SOLO_KANBAN_<KEY>            (CLI / tests / git hooks outside Claude Code)
  2. env CLAUDE_PLUGIN_OPTION_<KEY>   (plugin userConfig, exported by Claude Code)
  3. the default below

KEYs: PLANNING_DIR, INTEGRATION_BRANCH, MAIN_BRANCH_EXTRA_PATHS, TASKS_DIR.
A relative PLANNING_DIR / TASKS_DIR is resolved against the repository root
(`git rev-parse --show-toplevel` from $CLAUDE_PROJECT_DIR or the cwd), so every
git worktree sees its own copy of the planning files.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

DEFAULTS = {
    "PLANNING_DIR": "docs/planning",
    "INTEGRATION_BRANCH": "main",
    "MAIN_BRANCH_EXTRA_PATHS": "",
    "TASKS_DIR": "tasks",
}


def get(key: str) -> str:
    for name in (f"SOLO_KANBAN_{key}", f"CLAUDE_PLUGIN_OPTION_{key}"):
        val = os.environ.get(name)
        if val is not None and val != "":
            return val
    return DEFAULTS[key]


def repo_root(start: str | os.PathLike | None = None) -> Path:
    """Top level of the working tree containing `start` (default: $CLAUDE_PROJECT_DIR or cwd)."""
    base = str(start or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    res = subprocess.run(["git", "-C", base, "rev-parse", "--show-toplevel"],
                         capture_output=True, text=True)
    if res.returncode == 0 and res.stdout.strip():
        return Path(res.stdout.strip())
    return Path(base).resolve()


def planning_dir(root: Path | None = None) -> Path:
    p = Path(get("PLANNING_DIR"))
    return p if p.is_absolute() else (root or repo_root()) / p


def planning_rel(root: Path | None = None) -> str:
    """Planning dir relative to the repository root, POSIX style, no trailing slash."""
    root = root or repo_root()
    p = planning_dir(root)
    try:
        return p.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return p.as_posix()


def tasks_dir(root: Path | None = None) -> Path:
    p = Path(get("TASKS_DIR"))
    return p if p.is_absolute() else (root or repo_root()) / p


def tasks_rel() -> str:
    return Path(get("TASKS_DIR")).as_posix().rstrip("/")


def integration_branch() -> str:
    return get("INTEGRATION_BRANCH")


def main_extra_paths() -> list[str]:
    """Path prefixes (repo-relative) that may be edited directly on the integration branch."""
    return [x.strip() for x in get("MAIN_BRANCH_EXTRA_PATHS").split(",") if x.strip()]
