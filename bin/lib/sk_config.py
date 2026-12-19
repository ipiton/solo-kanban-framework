"""Shared configuration for solo-kanban scripts.

Every value can come from (highest priority first):
  1. env SOLO_KANBAN_<KEY>            (CLI / tests / git hooks outside Claude Code)
  2. env CLAUDE_PLUGIN_OPTION_<KEY>   (plugin userConfig, exported by Claude Code)
  3. the default below

KEYs: PLANNING_DIR, INTEGRATION_BRANCH, MAIN_BRANCH_EXTRA_PATHS, TASKS_DIR.
A relative PLANNING_DIR / TASKS_DIR is resolved against the repository root
(`git rev-parse --show-toplevel` from $CLAUDE_PROJECT_DIR or the cwd), so every
git worktree sees its own copy of the planning files.

PROJECT LAYER (v2.1). A repository may carry `.claude/solo-kanban/config.json` with hook
extensions that userConfig cannot express: exact files allowed on the integration branch
and worktree directories exempt from the review gate. Scalar keys stay in userConfig: the
skill texts substitute `${user_config.*}`, and a second source of the same values would
let the skill text and the scripts disagree. See `parse_project_config()`.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
from pathlib import Path
from typing import NamedTuple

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


# --- project layer: .claude/solo-kanban/config.json -------------------------------------

PROJECT_CONFIG_REL = ".claude/solo-kanban/config.json"
CONFIG_READ_LIMIT = 64 * 1024
CONFIG_SCHEMA = 1
# Section -> known list keys. An unknown key INSIDE a known section is an error, not a
# warning: a typo (`extra_file`) would otherwise switch the extension off silently, and
# the stderr of an Edit hook that exits 0 is seen by nobody.
CONFIG_SECTIONS = {
    "main_branch": ("extra_dirs", "extra_files"),
    "review_gate": ("exempt_worktree_dirs",),
}


class ProjectConfig(NamedTuple):
    """Parsed project config. `error` set => the file is rejected as a whole and every
    list is empty: a broken config never weakens a gate, it only loses its extensions."""
    extra_dirs: list = []
    extra_files: list = []
    exempt_worktree_dirs: list = []
    error: str | None = None
    warnings: list = []
    path: str = ""


def _valid_rel_path(p) -> bool:
    """Repo-relative POSIX path: non-empty, not absolute, no `..`/`.`/empty segment,
    no trailing `/`, no backslash or NUL, encodable as UTF-8. Every config path goes
    through this one check. The encoding test matters: JSON admits a lone surrogate
    (`"\\ud800"`), and `os.path.realpath` would raise `UnicodeEncodeError` on it later,
    in the hook, as a crash instead of a named `config error`."""
    if not isinstance(p, str) or not p or p.startswith("/") or p.endswith("/"):
        return False
    if "\\" in p or "\0" in p:
        return False
    try:
        p.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return all(seg not in ("", ".", "..") for seg in p.split("/"))


def _rejected(path: str, reason: str, warnings: list | None = None) -> ProjectConfig:
    return ProjectConfig(error=reason, warnings=warnings or [], path=path)


def parse_project_config(text: str, path: str) -> ProjectConfig:
    """Pure parse of the config text (also used by `--staged` on `git show` output).

    Never raises: every failure becomes `error`. Table of outcomes:
      not JSON / root not an object / wrong types / schema != 1 / invalid path -> error;
      unknown top-level key -> warning, known keys apply;
      unknown key inside a known section -> error.
    """
    try:
        data = json.loads(text)
    except RecursionError:
        return _rejected(path, "nesting too deep")
    except ValueError as exc:
        return _rejected(path, f"not valid JSON: {exc}")
    if not isinstance(data, dict):
        return _rejected(path, "root must be a JSON object")

    schema = data.get("schema")
    if isinstance(schema, bool) or not isinstance(schema, int):
        return _rejected(path, f"`schema` must be the integer {CONFIG_SCHEMA}")
    if schema > CONFIG_SCHEMA:
        return _rejected(path, f"config requires a newer plugin (schema {schema})")
    if schema != CONFIG_SCHEMA:
        return _rejected(path, f"`schema` must be the integer {CONFIG_SCHEMA}")

    warnings = [f"unknown top-level key `{k}` ignored"
                for k in data if k != "schema" and k not in CONFIG_SECTIONS]
    lists: dict = {}
    for section, keys in CONFIG_SECTIONS.items():
        if section not in data:
            continue
        body = data[section]
        if not isinstance(body, dict):
            return _rejected(path, f"`{section}` must be an object", warnings)
        for key, value in body.items():
            if key not in keys:
                return _rejected(path, f"unknown key `{section}.{key}` "
                                       f"(known: {', '.join(keys)})", warnings)
            if not isinstance(value, list):
                return _rejected(path, f"`{section}.{key}` must be an array of strings",
                                 warnings)
            for item in value:
                if not _valid_rel_path(item):
                    return _rejected(path, f"`{section}.{key}`: invalid path {item!r} "
                                           "(relative POSIX, no `..`/`.`, no trailing `/`)",
                                     warnings)
            lists[key] = list(value)
    return ProjectConfig(extra_dirs=lists.get("extra_dirs", []),
                         extra_files=lists.get("extra_files", []),
                         exempt_worktree_dirs=lists.get("exempt_worktree_dirs", []),
                         warnings=warnings, path=path)


def load_project_config(root) -> ProjectConfig:
    """`<root>/.claude/solo-kanban/config.json`, read safely, then parsed. Never raises.

    No subprocess (callers sit on the PreToolUse path, where a timeout ALLOWS the action).
    Same technique as the review guard's `read_bounded_text`: `O_NONBLOCK` + `S_ISREG` on
    the DESCRIPTOR. A plain `open()` on a FIFO blocks until a writer appears, the harness
    kills the hook, and a killed hook means ALLOW. Missing file -> empty config (v2.0.0).
    """
    path = os.path.join(str(root), PROJECT_CONFIG_REL)
    try:
        try:
            fd = os.open(os.path.realpath(path), os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
        except FileNotFoundError:
            return ProjectConfig(path=path)
        except OSError as exc:
            return _rejected(path, f"cannot open: {exc.strerror or exc}")
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return _rejected(path, "not a regular file")
            chunks, size = [], 0
            while size <= CONFIG_READ_LIMIT:
                chunk = os.read(fd, CONFIG_READ_LIMIT + 1 - size)
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
        finally:
            os.close(fd)
        if size > CONFIG_READ_LIMIT:
            return _rejected(path, f"larger than {CONFIG_READ_LIMIT} bytes")
        text = b"".join(chunks).decode("utf-8")  # strict: invalid UTF-8 -> error below
        return parse_project_config(text, path)
    except UnicodeDecodeError:
        return _rejected(path, "not valid UTF-8")
    except Exception as exc:  # noqa: BLE001 - "never raises" is the contract
        return _rejected(path, f"{type(exc).__name__}: {exc}")


# `git show <ref>:<path>` texts that mean "no such file / no such ref" -- the only
# failures read as "no config". Anything else (lock, corrupt object, git not starting)
# is an `error`: still no extensions, but the reason is named instead of looking like
# an ordinary refusal.
_GIT_SHOW_MISSING = ("does not exist in", "exists on disk, but not in", "invalid object name")


def load_project_config_from_git(repo, ref: str) -> ProjectConfig:
    """`<ref>:.claude/solo-kanban/config.json` from git, parsed. Never raises.

    Used by both hooks in `--staged` (pre-commit), where the config must come from the
    committed tree, not from disk: an uncommitted config written through Bash must not
    widen what the commit may contain. Same size limit and strict UTF-8 as the disk read.
    """
    spec = f"{ref}:{PROJECT_CONFIG_REL}"
    try:
        # LC_ALL=C: `_GIT_SHOW_MISSING` matches git's English texts; under another locale
        # "no file" would read as a failure and print a false `config error`.
        res = subprocess.run(["git", "-C", str(repo), "show", spec], capture_output=True,
                             env={**os.environ, "LC_ALL": "C"})
    except OSError as exc:
        return _rejected(spec, f"git did not start: {exc}")
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", "replace").strip()
        if any(s in err for s in _GIT_SHOW_MISSING):
            return ProjectConfig(path=spec)
        return _rejected(spec, f"git show failed (exit {res.returncode}): "
                               f"{err.splitlines()[0] if err else 'no message'}")
    if len(res.stdout) > CONFIG_READ_LIMIT:
        return _rejected(spec, f"larger than {CONFIG_READ_LIMIT} bytes")
    try:
        text = res.stdout.decode("utf-8")
    except UnicodeDecodeError:
        return _rejected(spec, "not valid UTF-8")
    return parse_project_config(text, spec)
