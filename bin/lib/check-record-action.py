#!/usr/bin/env python3
"""check-record-action.py - a planning measurement record must carry a fork `⟹`.

The rule ("a record = an action"): a measurement after which nothing changes is not a
record. A record that waits on a measurement, an observation window or a verification states
four things: why (which decision waits on it), the criterion (what is measured, where the
threshold is), the fork (`<outcome> ⟹ <action>` for EVERY outcome) and the executor (who
or what picks it up, by which trigger). This gate catches the form: the record contains at
least one arrow `<outcome> ⟹ <action>` (the ASCII spelling `=>` is accepted too). It does
not judge the meaning of the action ("⟹ look into it" passes) - that stays with the rule.

What counts as a record:
  * `NEXT.md` - an item `- ⏰ ...` and its indented continuation lines;
  * the optional pending-registry file (default `PENDING.md`, env SOLO_KANBAN_PENDING_FILE),
    registry A - a block `> 📌 ...` up to the next `> 📌` or a line without `>`;
  * the same file, registry B - a second-level item `  - ...` and its lines indented by >= 4.
    The pending file is optional: when it does not exist it is simply not judged.

Both files live in the planning dir (`${user_config.planning_dir}`, see sk_config).

Modes:
  check-record-action.py                 # all records from disk (quality gate, audit)
  check-record-action.py --staged        # only records absent from HEAD verbatim (hook)
  check-record-action.py --repo <path>   # another repository (tests)

Note: `--staged` judges CHANGED and NEW records, not the whole file: an old record without
a fork does not block the commit of a neighbour who did not touch it - but if you touched
it, complete it. The content comes from the INDEX, the base from HEAD.
Note: during a merge (`MERGE_HEAD`/`CHERRY_PICK_HEAD`/`REVERT_HEAD`) `--staged` is silent:
the index carries someone else's work, and the predicate is about authorship.

Exit codes: 0 - clean, 1 - records without a fork, 3 - source not read (git did not answer).
"""
from __future__ import annotations  # `str | None` annotations on Python < 3.10

import argparse
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sk_config  # noqa: E402

NEXT_NAME = "NEXT.md"
PENDING_NAME = os.environ.get("SOLO_KANBAN_PENDING_FILE") or "PENDING.md"
ARROWS = ("⟹", "=>")


class SourceError(Exception):
    pass


def has_arrow(text: str) -> bool:
    return any(a in text for a in ARROWS)


def targets(repo: Path) -> tuple[str, str]:
    """(NEXT, pending) repo-relative paths in the planning dir of `repo`."""
    prefix = sk_config.planning_rel(repo)
    return f"{prefix}/{NEXT_NAME}", f"{prefix}/{PENDING_NAME}"


def records(path: str, text: str) -> list[tuple[int, str]]:
    """Records of a file: (number of the first line, record text)."""
    out: list[tuple[int, str]] = []
    cur: list[str] = []
    start = 0
    kind = ""
    gap = False  # registry A: a blank line followed the `> 📌` block
    is_next = os.path.basename(path) == NEXT_NAME

    def flush() -> None:
        nonlocal cur, kind, gap
        if cur:
            out.append((start, "\n".join(cur).rstrip()))
        cur, kind, gap = [], "", False

    for i, ln in enumerate(text.split("\n"), 1):
        # A quote paragraph after a blank line (`> **What to do:** ...`) continues the same
        # `📌` record: such tails exist in files, and without this rule an arrow in them would
        # not count, and deleting the record would leave the tail orphaned.
        if kind == "a" and not ln.strip():
            gap = True
            continue
        if kind == "a" and gap:
            if ln.startswith(">") and not ln.startswith("> 📌"):
                cur.append("")
                gap = False
            else:
                flush()
        if is_next:
            if ln.startswith("- ⏰"):
                flush()
                cur, start, kind = [ln], i, "next"
            elif kind == "next" and ln.startswith("  ") and ln.strip():
                cur.append(ln)
            else:
                flush()
        else:
            if ln.startswith("> 📌"):
                flush()
                cur, start, kind = [ln], i, "a"
            elif kind == "a" and ln.startswith(">"):
                cur.append(ln)
            elif ln.startswith("  - "):
                flush()
                cur, start, kind = [ln], i, "b"
            elif kind == "b" and ln.startswith("    ") and ln.strip():
                cur.append(ln)
            else:
                flush()
    flush()
    return out


def git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    except OSError as e:
        raise SourceError(f"git failed to start: {e}") from e


def show(repo: Path, rev_path: str) -> str | None:
    """Blob by `<rev>:<path>`; None - no such object (new file, empty HEAD)."""
    res = git(repo, "show", rev_path)
    if res.returncode == 0:
        return res.stdout
    if "does not exist" in res.stderr or "exists on disk, but not in" in res.stderr \
            or "invalid object name" in res.stderr.lower() or "bad revision" in res.stderr:
        return None
    raise SourceError(f"git show {rev_path}: {res.stderr.strip()}")


def in_merge(repo: Path) -> bool:
    res = git(repo, "rev-parse", "--absolute-git-dir")
    if res.returncode != 0:
        raise SourceError(f"git rev-parse: {res.stderr.strip()}")
    gd = Path(res.stdout.strip())
    return any((gd / h).exists() for h in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD"))


def judge_staged(repo: Path) -> list[tuple[str, int, str]]:
    if in_merge(repo):
        return []
    res = git(repo, "-c", "core.quotepath=false", "diff", "--cached", "--name-only",
              "--no-renames", "--diff-filter=AM")
    if res.returncode != 0:
        raise SourceError(f"git diff --cached: {res.stderr.strip()}")
    staged = set(res.stdout.split("\n"))
    bad = []
    for path in targets(repo):
        if path not in staged:
            continue
        new = show(repo, f":{path}")
        if new is None:
            raise SourceError(f"{path} is listed as staged but cannot be read from the index")
        old = show(repo, f"HEAD:{path}") or ""
        known = {t for _, t in records(path, old)}
        for line, t in records(path, new):
            if t not in known and not has_arrow(t):
                bad.append((path, line, t))
    return bad


def judge_disk(repo: Path) -> list[tuple[str, int, str]]:
    bad = []
    for path in targets(repo):
        p = repo / path
        if not p.exists():
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except OSError as e:
            raise SourceError(f"{path}: {e}") from e
        bad += [(path, line, t) for line, t in records(path, text) if not has_arrow(t)]
    return bad


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--staged", action="store_true")
    ap.add_argument("--repo", default=None,
                    help="repository root (default: the repository of $CLAUDE_PROJECT_DIR or the cwd)")
    a = ap.parse_args()
    repo = Path(a.repo).resolve() if a.repo else sk_config.repo_root()
    try:
        bad = judge_staged(repo) if a.staged else judge_disk(repo)
    except SourceError as e:
        print(f"WARNING: verdict not reached: {e}", file=sys.stderr)
        return 3
    for path, line, t in bad:
        head = t.split("\n", 1)[0][:110]
        print(f"VIOLATION: {path}:{line} measurement record without a fork «⟹»: {head}")
    if bad:
        print("   add `<outcome> ⟹ <action>` for every outcome or delete the record - "
              "the 'record = action' rule")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
