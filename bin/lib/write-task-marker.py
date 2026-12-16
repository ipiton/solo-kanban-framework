#!/usr/bin/env python3
"""Writes the task marker `<git_dir>/task-slug` of the current tree -- it arms the
review gate of the `guard-review-verdict.py` hook.

Usage: write-task-marker.py [--replace] <slug>
Run from any directory inside the tree whose marker is written.

WHY A SEPARATE HELPER AND NOT A ONE-LINER. The former form used by all writers:

    printf '%s\\n' "<slug>" > "$(git rev-parse --path-format=absolute --git-path task-slug)"

followed a symlink twice: `--path-format=absolute --git-path` resolves a symlink to
the file ITSELF and returns the target's path, and `>` follows a symlink on its own.
`task-slug -> /some/file` => the slug is written into `/some/file`. There is no safe
bash one-liner: `set -o noclobber` refuses on a symlink but lets a FIFO through
(a write into it hangs) and forbids the legitimate repeat of the same slug.

Discipline:
  - the path is `--absolute-git-dir` + `/task-slug`, same as the reader `read_task_marker()`;
  - reading is O_NONBLOCK|O_NOFOLLOW and the type comes from `fstat` on the
    descriptor (no TOCTOU); first line + strip, at most 4096 bytes -- the writer and
    the reader judge identically;
  - writing is a temp file in the same directory, then `link` (exclusive, EEXIST on
    an existing path) or `replace` (atomic, replaces the name, not the target).
    The reader never sees a truncated empty marker.

`--replace` -- overwrite a FOREIGN slug. Needed by the start-task step: one tree =
one task, the marker of a previous unfinalized task is stale by definition. A
coordinator-driven helper agent does not pass it: a foreign slug there means a
divergence from the coordinator => refusal. A symlink or any other non-regular
marker is not overwritten even with the flag -- it was planted, not left behind.

Outcomes (stdout on success, `STOP:` on stderr on refusal):
  0 -- `armed:` written / `already armed:` already equals slug / `replaced:` foreign overwritten
  3 -- foreign non-empty marker (without `--replace`) or marker is not a regular file
  4 -- bad arguments
  6 -- git did not answer or marker I/O failed
"""
import errno
import os
import re
import stat
import subprocess
import sys
import tempfile

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
IRREGULAR = object()


def stop(code: int, msg: str) -> None:
    print(f"STOP: {msg}", file=sys.stderr)
    sys.exit(code)


def read_marker(marker: str):
    """None -- no marker; IRREGULAR -- symlink/FIFO/directory; otherwise the first line."""
    try:
        fd = os.open(marker, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    except OSError as e:
        # A symlink under O_NOFOLLOW (ELOOP; EMLINK on some BSDs); a directory never
        # gives EISDIR on O_RDONLY, it is caught by fstat below.
        if e.errno in (errno.ELOOP, errno.EMLINK):
            return IRREGULAR
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return IRREGULAR
        raw = os.read(fd, 4096).decode("utf-8", "replace")
    finally:
        os.close(fd)
    lines = raw.splitlines()
    return lines[0].strip() if lines else ""


def write(marker: str, slug: str, replace: bool) -> str:
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(marker), prefix=".task-slug.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(slug + "\n")
        # Two attempts: between "no marker" and link a parallel writer may create it
        # -- then link gives EEXIST, and we judge what it wrote.
        for _ in range(2):
            current = read_marker(marker)
            if current is None:
                try:
                    os.link(tmp, marker)
                except FileExistsError:
                    continue
                return "armed"
            if current is IRREGULAR:
                return "irregular"
            if current == slug:
                return "already"
            if current == "" or replace:
                # replace() replaces the NAME: if a symlink got there by now, it is
                # replaced by the file and its target is untouched.
                os.replace(tmp, marker)
                return "armed" if current == "" else "replaced\t" + current
            return "foreign\t" + current
        raise RuntimeError("the marker was created and disappeared twice during the call")
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def main() -> None:
    args = sys.argv[1:]
    if any(a in ("-h", "--help") for a in args):
        print((__doc__ or "").strip())
        sys.exit(0)
    replace = "--replace" in args
    args = [a for a in args if a != "--replace"]
    if len(args) != 1:
        stop(4, f"expected: [--replace] <slug>, got {sys.argv[1:]}")
    slug = args[0]
    if not SLUG_RE.match(slug):
        stop(4, f"slug '{slug}' is invalid: expected ^[a-z0-9][a-z0-9-]*$")

    try:
        git_dir = subprocess.run(
            ["git", "rev-parse", "--absolute-git-dir"],
            capture_output=True, text=True, check=True, timeout=10,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError) as e:
        stop(6, f"git rev-parse --absolute-git-dir did not answer: {e}")
    marker = os.path.join(git_dir, "task-slug")

    try:
        outcome = write(marker, slug, replace)
    except (OSError, RuntimeError) as e:
        stop(6, f"reading/writing the marker {marker} failed: {e}")

    kind, _, found = outcome.partition("\t")
    if kind == "armed":
        print(f"armed: {marker} ({slug})")
    elif kind == "already":
        print(f"already armed: {marker} ({slug})")
    elif kind == "replaced":
        print(f"replaced: {marker} ({found} -> {slug})")
    elif kind == "irregular":
        stop(3, f"marker {marker} exists but is not a regular file (symlink/FIFO/directory) - "
                f"not touching it; sort it out and delete it by hand")
    else:
        stop(3, f"foreign marker {marker}: found '{found}', expected '{slug}'")


if __name__ == "__main__":
    main()
