#!/usr/bin/env python3
"""sk-addon <skill>: print the project add-on `.claude/solo-kanban/<skill>.md` for a skill.

Called from every SKILL.md through a `!` command, so its output lands in the model's
context before the skill text is read. Contract (project layer, v2.1):
  - file present  -> `## Project add-on (.claude/solo-kanban/<skill>.md)`, a blank line, the text;
  - file missing  -> one line `project add-on: none`;
  - anything else -> one line `project add-on: ERROR <reason>`.
Exit code is ALWAYS 0 and the output is never empty: a non-zero code aborts the skill, and
an empty output would be indistinguishable from "the command did not run".

ROOT = the tree of the working directory: `git rev-parse --show-toplevel` from the cwd, else
$CLAUDE_PROJECT_DIR, else the cwd. A session in a worktree reads the add-on of ITS tree. The
order is the reverse of `sk_config.repo_root()` (which takes $CLAUDE_PROJECT_DIR first) on
purpose: the add-on follows the cwd after a `cd` into another worktree.

The add-on is text for the model, never executed. Read with `O_NONBLOCK` + `S_ISREG` on the
descriptor (a FIFO must not hang the skill) and capped at 32 KiB. A symlink is followed only
inside ROOT: one that resolves outside the tree, or dangles, is an ERROR, not text or `none`.
"""
from __future__ import annotations

import os
import re
import stat
import subprocess
import sys

ADDON_DIR = ".claude/solo-kanban"
READ_LIMIT = 32 * 1024
NAME_RE = re.compile(r"^[a-z0-9-]+$")


def session_root() -> str:
    cwd = os.getcwd()
    try:
        res = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, timeout=5)
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return os.environ.get("CLAUDE_PROJECT_DIR") or cwd


def read_addon(path: str) -> str | None:
    """Text of the add-on; None if missing. Raises ValueError with a reason otherwise."""
    try:
        fd = os.open(os.path.realpath(path), os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ValueError(f"cannot open: {exc.strerror or exc}") from exc
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("not a regular file")
        chunks, size = [], 0
        while size <= READ_LIMIT:
            chunk = os.read(fd, READ_LIMIT + 1 - size)
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
    finally:
        os.close(fd)
    if size > READ_LIMIT:
        raise ValueError(f"larger than {READ_LIMIT} bytes")
    try:
        return b"".join(chunks).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("not valid UTF-8") from exc


USAGE = """Usage: sk-addon <skill>

Print the project add-on .claude/solo-kanban/<skill>.md of the session's tree for the skill's
context: the file under a heading, `project add-on: none`, or `project add-on: ERROR <reason>`.
Always exits 0."""


def main(argv: list[str]) -> str:
    if argv in (["--help"], ["-h"]):
        return USAGE
    if len(argv) != 1 or not NAME_RE.match(argv[0]):
        return "project add-on: ERROR invalid skill name"
    rel = f"{ADDON_DIR}/{argv[0]}.md"
    root = os.path.realpath(session_root())
    path = os.path.join(root, rel)
    try:
        # The add-on is committed content, and a symlink in it is committed too: one that
        # leads out of the tree (`-> ~/.aws/credentials`) would print a foreign file into
        # the model's context through a pre-approved command. Confine to the tree.
        if os.path.lexists(path) and not os.path.exists(path):
            raise ValueError("dangling symlink")
        if os.path.exists(path) and not os.path.realpath(path).startswith(root + os.sep):
            raise ValueError("resolves outside the repository")
        text = read_addon(path)
    except ValueError as exc:
        return f"project add-on: ERROR {rel}: {exc}"
    if text is None:
        return "project add-on: none"
    return f"## Project add-on ({rel})\n\n{text.rstrip()}"


if __name__ == "__main__":
    try:
        out = main(sys.argv[1:])
    except Exception as exc:  # noqa: BLE001 - exit 0 and a status line on ANY failure
        out = f"project add-on: ERROR {type(exc).__name__}: {exc}"
    print(out)
    sys.exit(0)
