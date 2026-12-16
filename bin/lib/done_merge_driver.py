#!/usr/bin/env python3
"""done_merge_driver.py - merge driver for DONE.md: merges only opposing insertions of closure lines.

The journal grows from the top, so two parallel closures always insert a line at the same
point and conflict although both sides are right. The driver resolves exactly that case. It
is registered per clone (see `templates/git/done.gitattributes`) and only wired in around a
`git merge` that you want it for.

A conflict is merged when the base is empty and both sides are only closure lines of the form
defined by `closure_decl.py` with disjoint `closes:` sets. Anything else - exit 1, i.e. an
ordinary conflict.

Why not `merge=union`: union glues ANY conflict. A release stamp next to an insertion leaves
the record in two revisions, a full rotation brings lines back from the archive, one slug is
closed twice. The merge is clean, and the pre-commit hook does not run.

`--marker-size` is large so that journal text cannot pretend to be a conflict marker.

Usage (git): done_merge_driver.py %O %A %B - the result is written to %A.
Exit codes: 0 - merged, 1 - the conflict stays.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from closure_decl import DECL_RE, closed_in_line  # noqa: E402

MARKER_SIZE = 40
OURS_MARK, BASE_MARK, SPLIT_MARK, END_MARK = ("<" * MARKER_SIZE, "|" * MARKER_SIZE, "=" * MARKER_SIZE, ">" * MARKER_SIZE)


def merge_hunk(base: list[str], ours: list[str], theirs: list[str]) -> list[str] | None:
    """Lines of the merged conflict; None - the conflict is not of the opposing-insertions class."""
    if base or not ours or not theirs:
        return None
    if not all(ln.endswith("\n") and DECL_RE.match(ln) for ln in ours + theirs):
        return None
    slugs_ours = set().union(*(closed_in_line(ln) or set() for ln in ours))
    slugs_theirs = set().union(*(closed_in_line(ln) or set() for ln in theirs))
    if slugs_ours & slugs_theirs:
        return None
    # The journal runs from newest to oldest. The sort is stable: on an equal date the merged
    # branch goes higher, it lands later.
    return sorted(theirs + ours, key=lambda ln: DECL_RE.match(ln).group(1), reverse=True)


def resolve(merged: str) -> tuple[str, int] | None:
    """Text without conflicts and the number merged; None - at least one conflict cannot be merged."""
    out: list[str] = []
    sections: dict[str, list[str]] = {}
    state = "text"
    resolved = 0
    for ln in merged.splitlines(keepends=True):
        if state == "text":
            if ln.startswith(OURS_MARK):
                sections, state = {"ours": [], "base": [], "theirs": []}, "ours"
            elif ln.startswith((BASE_MARK, SPLIT_MARK, END_MARK)):
                return None
            else:
                out.append(ln)
        elif state == "ours" and ln.startswith(BASE_MARK):
            state = "base"
        elif state == "base" and ln.startswith(SPLIT_MARK):
            state = "theirs"
        elif state == "theirs" and ln.startswith(END_MARK):
            hunk = merge_hunk(sections["base"], sections["ours"], sections["theirs"])
            if hunk is None:
                return None
            out.extend(hunk)
            resolved += 1
            state = "text"
        elif ln.startswith((OURS_MARK, BASE_MARK, SPLIT_MARK, END_MARK)):
            return None
        else:
            sections[state].append(ln)
    return ("".join(out), resolved) if state == "text" else None


def main(argv: list[str]) -> int:
    if argv[1:] in (["-h"], ["--help"]):
        print(__doc__)
        return 0
    if len(argv) != 4:
        print("usage: done_merge_driver.py <base> <ours> <theirs>", file=sys.stderr)
        return 1
    base, ours, theirs = argv[1:]
    res = subprocess.run(
        ["git", "merge-file", "-p", "--diff3", f"--marker-size={MARKER_SIZE}", ours, base, theirs],
        capture_output=True,
    )
    # git merge-file exit code: 0 - clean, 1..127 - number of conflicts, anything else - failure.
    if not 0 <= res.returncode <= 127:
        return 1
    try:
        got = resolve(res.stdout.decode("utf-8"))
    except UnicodeDecodeError:
        return 1
    if got is None:
        return 1
    text, resolved = got
    Path(ours).write_text(text, encoding="utf-8")
    if resolved:
        # The relaxation must be visible in the merge log.
        print(f"DONE.md: opposing closure-line insertions merged: {resolved}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
