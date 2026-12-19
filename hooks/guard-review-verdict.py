#!/usr/bin/env python3
"""PreToolUse hook: do not let tests be written until the review verdict is an artifact.

WHY. The Step Matrix requires `/deep-review` BEFORE `/write-tests`: the quality gates
check consistency and are blind to a wrong premise -- tests written after the code
encode the same model of the world as the code. Keeping that order used to depend on
the goodwill of the model that ran the review itself. That same model reads the exit
code of the triage step and decides what it means -- and `exit 2` ("the review
pipeline degenerated") routinely gets read as "clean". Class of defect: a verdict
exists, a gate does not; the rule is declared in markdown and ends there.

The hook closes the gap one level up the enforcement hierarchy: the decision is made
not by the model but by the harness, and it is made from an ARTIFACT --
`<tasks_dir>/<slug>/review-verdict.json`, written by `sk-review-gate` (bin/lib/gate.py).
The producer + consumer pair is required as a whole: gate invariant W1 (the artifact
is written in ALL outcomes, including timeout and crash) is the only thing that makes
"verdict blocked" distinguishable from "no verdict at all". Without W1 a silent file
would be indistinguishable from "not run yet" and the consumer would have to choose
between fail-open and denying everything.

BOUNDARY -- TEST FILES, not diffs in general. The hook sits at the seam
`/deep-review` -> `/write-tests`, so it judges exactly the writes that cross that
seam (`TEST_PATTERNS`). An edit to `src/handler.go` passes silently: it belongs to
`/implement`, which has its own gates. A whitelist by file name, not a blacklist.

Inside test files the NATURE of the write is judged (rule 4-bis): what is forbidden is
creating a test file or an edit that increases the number of test declarations
(`TEST_DECL_PATTERNS`). Editing an existing file without new declarations is a sync
performed during `/implement` (an import after a package move) and passes. Residual
bypass, accepted: extending the body or table of an existing test, replacing test A by
test B in one edit, a declaration form outside the regex. Nature of the write unknown
=> the old behaviour (deny without a verdict).

EXEMPT WORKTREES (project layer, v2.1). `.claude/solo-kanban/config.json` of the MAIN tree
may list `review_gate.exempt_worktree_dirs`: worktrees created exactly one level inside such
a directory (a pipeline without `/deep-review`, e.g. an autonomous runner) are not armed.
See `is_exempt_worktree()`: location is verified through git files, the list is read only
from the main tree (a worktree cannot exempt itself), a confirmed task marker cancels the
exemption, and any failure means "not exempt".

ARMING -- POSITIVE EVIDENCE. The hook wakes up only if the target file's tree has a
`<tasks_dir>/<slug>/` directory, i.e. the task has been started in the pipeline. An
ad-hoc test edit on a branch without a task is not a "gate bypass" but work to which
the rule does not apply: there is no review whose verdict could be demanded. This is a
deliberate boundary, not a hole. Weak spot, stated explicitly: deleting the task
directory disarms the task.

NO SUBPROCESS -- ON PURPOSE. A hook that does not finish within the harness `timeout`
is killed and the action is ALLOWED, so exceeding the budget = silently switching the
gate off. Here both the tree root and the branch are obtained by reading files (`.git`,
`HEAD`, `gitdir:`), so the "git hangs" axis does not exist by construction. (The
`--staged` mode, used from a pre-commit hook, may call git: pre-commit has no timeout.)

FAIL-CLOSED ON EVERY AXIS OF UNCERTAINTY. Task armed, file is a test, verdict is
missing / unreadable / corrupt / foreign / has a `gate` value outside the contract =>
deny. An unverifiable PASS is exactly the outcome this whole mechanism exists to
prevent. `main()` is wrapped in `try/except` returning 2: a crash of the hook itself
must not turn into permission.

Input: hook JSON on stdin (`tool_input.file_path`, optionally `cwd`, `tool_name`).
Output: 0 -- pass silently; 2 -- deny + diagnostics on stderr (starts with "BLOCKED").
Mode `--staged` (for pre-commit): 0 clean, 1 violation, 3 verdict not issued.

The decision is split into two layers so the tests hit both:
  - `decide(file_path, repo_root, verdict_loader)` -- the pure decision table over an
    already-read verdict (injected, not read from the filesystem);
  - `load_verdict()` / `read_task_marker()` / `find_repo_root()` -- I/O: whose tree,
    which task, what lies in the artifact.
"""
from __future__ import annotations  # `str | None` annotations on Python < 3.10

import fnmatch
import json
import os
import re
import stat
import sys
from pathlib import Path

SCHEMA_VERSION = 1
VERDICT_FILENAME = "review-verdict.json"
# Task marker in the TREE's git-dir (`<git rev-parse --absolute-git-dir>/task-slug`),
# written by `sk-task-marker`. It lives outside the working tree => it is not committed
# and needs no .gitignore line; it is personal to each worktree. Format: the first line
# is the slug; later lines may be appended (forward-compatible).
TASK_MARKER_FILENAME = "task-slug"

# The only gate state in which tests may be written. The other two (`fix_required`,
# `blocked`) come from the contract of bin/lib/gate.py; listing them is what lets us
# tell a "known non-pass" from garbage in the field.
PASS_GATE = "pass"
# The only non-pass state from which unblocking is possible (rule 9-bis). `blocked` is
# excluded on purpose: there the review pipeline itself degenerated and its verdict
# says nothing, including about where the findings live.
FIX_REQUIRED_GATE = "fix_required"
KNOWN_GATES = ("pass", "fix_required", "blocked")

# Branch prefixes. `feature/my-task` => candidate slug `my-task`.
# The list must be a SUPERSET of the prefixes the pipeline's start step hands out;
# otherwise a whole class of branches silently disarms the gate.
BRANCH_PREFIXES = ("feature/", "bugfix/", "hotfix/", "refactor/", "docs/", "release/")

# Matched against the FILE NAME, not the path: the test directory differs between
# repositories (`tests/`, `__tests__/`, next to the source), while the file name is a
# stable convention of each stack. The list is closed: a whitelist of what
# `/write-tests` creates. Extend it when a new stack appears; do not widen it to
# `*test*` -- that would catch `testdata/fixture.go` and `latest_test_report.md`.
TEST_PATTERNS = (
    "*_test.go",          # Go
    "test_*.py",          # Python (pytest/unittest)
    "*_test.py",
    "*.test.ts",          # TS/JS
    "*.test.tsx",
    "*.test.js",
    "*.test.jsx",
    "*.spec.ts",
    "*.spec.tsx",
    "*.spec.js",
    "*.spec.jsx",
    "*_test.sh",          # shell gates
)

# Test declarations per stack -- for rule 4-bis of `decide()`: editing an existing test
# file without increasing their number is a sync, not writing a test.
# Extend in ONE commit together with `TEST_PATTERNS`: a declaration form the regex does
# not see turns "adding a test" into a "sync" silently (fail-open on that form).
# Only `[ \t]`, never `\s` next to `^`: under re.MULTILINE `\s*` crosses `\n` and the
# search becomes quadratic (measured: 20 000 empty lines took 6 s with `timeout: 5`,
# and exceeding the budget of a PreToolUse hook = ALLOWING the write).
_GO_DECL = re.compile(
    r"^func[ \t]+(\([^)\n]*\)[ \t]*)?(Test|Benchmark|Fuzz|Example)\w*[ \t]*\(", re.MULTILINE)
_PY_DECL = re.compile(
    r"^[ \t]*(async[ \t]+)?def[ \t]+test\w*[ \t]*\(|^[ \t]*class[ \t]+Test\w*", re.MULTILINE)
# `[(`]` -- tagged template: test.each`table`('name', fn).
_TS_DECL = re.compile(r"^[ \t]*(it|test|describe)(\.\w+)*[ \t]*[(`]", re.MULTILINE)
# `*_test.sh` is absent on purpose: shell gates have no declaration convention => 4-bis
# does not apply to them, behaviour is unchanged.
TEST_DECL_PATTERNS = {
    "*_test.go": _GO_DECL,
    "test_*.py": _PY_DECL,
    "*_test.py": _PY_DECL,
    **{pat: _TS_DECL for pat in TEST_PATTERNS if pat.startswith(("*.test.", "*.spec."))},
}

# Read limit for a test file from disk (rule 4-bis). Larger => `None` => the old
# denial: a false red, not a hole.
READ_LIMIT = 256 * 1024

RULE_REF = (
    "Rule: Step Matrix -- /deep-review BEFORE /write-tests.\n"
    "Read the verdict from the artifact, not from chat: exit 2 of sk-review-triage =\n"
    "'review pipeline degenerated', not 'clean'.\n"
)


def _sk_config():
    """Import the shared config lazily: a failed import must land inside the guarded
    `main()` (=> exit 2), not at module import time (=> exit 1 = fail-open)."""
    lib = str(Path(__file__).resolve().parent.parent / "bin" / "lib")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    import sk_config  # noqa: PLC0415
    return sk_config


def tasks_root(repo_root: str) -> str:
    """Directory holding `<slug>/` task folders. A relative TASKS_DIR resolves against
    the tree root (no git call: file-reading only, see § NO SUBPROCESS)."""
    raw = _sk_config().get("TASKS_DIR")
    return raw if os.path.isabs(raw) else os.path.join(repo_root, raw)


def is_test_path(path: str) -> bool:
    """The file name matches `TEST_PATTERNS`.

    `fnmatchcase`, not `fnmatch`: the latter runs both sides through
    `os.path.normcase`, so on case-insensitive filesystems the same input could yield
    a different verdict per platform. A gate whose decision depends on the OS is not a gate.
    """
    name = os.path.basename(path)
    return any(fnmatch.fnmatchcase(name, pat) for pat in TEST_PATTERNS)


def count_test_decls(path: str, text: str) -> int | None:
    """Number of test declarations in the text. None -- the file's stack has no declaration convention."""
    name = os.path.basename(path)
    for pat, regex in TEST_DECL_PATTERNS.items():
        if fnmatch.fnmatchcase(name, pat):
            return sum(1 for _ in regex.finditer(text))
    return None


def read_bounded_text(path: str) -> str | None:
    """File text for 4-bis. `FileNotFoundError` is re-raised -- that means "creation";
    None -- cannot be read (not a regular file, larger than `READ_LIMIT`, other failure).

    Same technique as `read_task_marker`: `O_NONBLOCK` + `S_ISREG` on the DESCRIPTOR --
    a FIFO at a test path (including behind a symlink: `os.open` follows it) must not
    hang the hook, because a hung PreToolUse hook = silent permission on timeout.
    """
    try:
        fd = os.open(os.path.realpath(path), os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    except FileNotFoundError:
        raise
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        chunks, size = [], 0
        while size <= READ_LIMIT:
            chunk = os.read(fd, READ_LIMIT + 1 - size)
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
        if size > READ_LIMIT:
            return None
        return b"".join(chunks).decode("utf-8", "replace")
    except OSError:
        return None
    finally:
        os.close(fd)


def find_repo_root(target: str) -> str | None:
    """Root of the tree that owns the TARGET file. None -- the file is outside git.

    The tree is taken from the file, not from the process cwd: substituting the cwd
    once disabled a sibling main-branch guard for every worktree session (same input,
    different verdict depending on where the session was launched from).

    The root is recognised by the presence of `.git`: a directory in the main tree, a
    pointer file (`gitdir: ...`) in a worktree. Both forms matter.
    """
    probe = os.path.dirname(target)
    while True:
        if os.path.exists(os.path.join(probe, ".git")):
            return probe
        parent = os.path.dirname(probe)
        if parent == probe:  # reached the filesystem root
            return None
        probe = parent


def resolve_git_dir(repo_root: str) -> str | None:
    """Git state directory of THIS tree -- what `git rev-parse --git-path .` returns.

    Both `.git` forms are required -- a directory in the main tree, a `gitdir: ...`
    pointer file in a worktree. For a worktree the pointer leads to
    `<common>/.git/worktrees/<name>`, a directory **personal to the tree**, not shared;
    that is what makes it a suitable carrier for the marker: sibling worktrees do not
    see each other's markers.
    """
    dot_git = os.path.join(repo_root, ".git")
    try:
        if os.path.isdir(dot_git):
            return dot_git
        with open(dot_git, encoding="utf-8") as fh:
            pointer = fh.read().strip()
    except OSError:
        return None
    if not pointer.startswith("gitdir:"):
        return None
    git_dir = pointer[len("gitdir:"):].strip()
    if not os.path.isabs(git_dir):
        git_dir = os.path.join(repo_root, git_dir)
    return git_dir


def read_task_marker(repo_root: str) -> str | None:
    """Task slug from the marker `<git_dir>/task-slug`. None -- no marker or it is unusable.

    WHY. Task identity used to be derived EXCLUSIVELY from the branch name, and branch
    names are chosen by people and sessions: `claude/<topic>-<hash>` carries no slug at
    all, and `bugfix/<symptom>` is routinely shorter than the task directory. The
    mismatch disarmed the gate SILENTLY (`armed: False`, `exit 0` without diagnostics),
    and "the rule does not apply" could not be told from "the task was not recognised".

    The marker is written by `sk-task-marker` (`<absolute-git-dir>/task-slug`), and
    HERE the same path is resolved by READING FILES: the "no subprocess" invariant is
    load-bearing (see module docstring).

    The marker is NOT authoritative: it is only a candidate that, like the others, must
    be confirmed by `<tasks_dir>/<slug>/` existing in `load_verdict()`. Making it
    decisive ("marker present, directory absent => deny") is impossible -- after
    `/finalize` the directory moves to an archive and an authoritative marker would
    block all further work in a reused tree.

    Any failure => None => fall back to the branch name, i.e. the behaviour before the
    marker existed. Fail-closed would be wrong here: tasks started earlier must keep working.

    The content is untrusted input (a plain file on disk) and it resolves into a path
    => exactly one name segment is accepted: `..`, `.` and any separators are rejected,
    otherwise `<tasks_dir>/<slug>` would lead the directory check outside the tree.
    """
    git_dir = resolve_git_dir(repo_root)
    if git_dir is None:
        return None
    # O_NONBLOCK + S_ISREG check on the DESCRIPTOR, not `open()` and not `stat()` by
    # name. A plain `open()` on a FIFO blocks until a writer appears -- `mkfifo` at this
    # path made the hook hang until the harness killed it and ALLOWED the action. The
    # 4096-byte read limit does not help: the hang happens at open, before the first
    # byte. `task-slug` is an ordinary path that any local process (including the
    # executing agent, i.e. exactly the party the gate restricts) may create as
    # anything. `fstat` after open, not `stat` before: a by-name check leaves a TOCTOU window.
    try:
        fd = os.open(os.path.join(git_dir, TASK_MARKER_FILENAME),
                     os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        # The marker is one line. The limit matters here too: a planted huge regular
        # file would eat the hook budget, and exceeding the budget means ALLOWING.
        raw = os.read(fd, 4096).decode("utf-8", "replace")
    except OSError:
        return None
    finally:
        os.close(fd)
    # First line, not the whole text: the format must be extensible FORWARD. With
    # `raw.strip()` any future second line (branch, id, timestamp) would not be rejected
    # loudly by today's reader but silently fall to `None` => fall back to the name =>
    # exactly the silent defect the marker was introduced against.
    lines = raw.splitlines()
    slug = lines[0].strip() if lines else ""
    if not slug or slug in (".", ".."):
        return None
    # `basename` catches `os.sep`; `/` and `\` are checked explicitly because on posix
    # `os.path.basename("a\\b")` returns the whole string, yet a path with a backslash
    # is still not a single segment.
    if os.path.basename(slug) != slug or "/" in slug or "\\" in slug:
        return None
    return slug


def read_branch(repo_root: str) -> str | None:
    """Current branch name of the tree -- by reading `HEAD`, no git call.

    Detached HEAD (`HEAD` holds a sha, not `ref:`) yields None: there is no branch name
    to derive a slug from. Not a failure -- one of the sources is simply unavailable.
    """
    head_dir = resolve_git_dir(repo_root)
    if head_dir is None:
        return None
    try:
        with open(os.path.join(head_dir, "HEAD"), encoding="utf-8") as fh:
            head = fh.read().strip()
    except OSError:
        return None
    if not head.startswith("ref:"):
        return None
    ref = head[len("ref:"):].strip()
    prefix = "refs/heads/"
    return ref[len(prefix):] if ref.startswith(prefix) else None


def name_slug_candidates(repo_root: str) -> list[str]:
    """Candidates derived FROM A NAME, in descending order of reliability:

      1. the branch without its prefix (`feature/foo` -> `foo`);
      2. the whole branch -- for a branch named by the slug without a prefix;
      3. the tree directory name -- a worktree is often named exactly by the task slug,
         and this is the only anchor on a detached HEAD.

    All three share one premise: task identity is derived from a NAME that people and
    sessions choose. The premise is false for whole classes of launches (a session
    names the branch `claude/<topic>-<hash>`, with no slug at all), which is why the
    fourth source -- the marker `<git_dir>/task-slug` (`read_task_marker`) -- exists
    and is read separately from this list.

    The function deliberately returns NAMES ONLY: `load_verdict()` must tell "slug
    confirmed by the tree name" from "slug came from the marker only"; a disagreement
    between those two answers is an axis of identity uncertainty and is resolved by
    refusal, not by preference (row 5-bis of the `decide` table).
    """
    out = []
    branch = read_branch(repo_root)
    if branch:
        for prefix in BRANCH_PREFIXES:
            if branch.startswith(prefix):
                out.append(branch[len(prefix):])
                break
        out.append(branch)
    out.append(os.path.basename(os.path.normpath(repo_root)))
    # dict.fromkeys -- order-preserving dedup (a branch without its prefix often
    # coincides with the worktree directory name).
    return [c for c in dict.fromkeys(out) if c]


def main_tree_of_worktree(repo_root: str) -> str | None:
    """Root of the MAIN tree for a linked worktree, by reading git files. None otherwise.

    The tree must be a worktree (`.git` is a pointer file), its `commondir` must lead to
    `<main>/.git` (a directory named `.git`; a bare repository has no main tree => None).
    """
    if not os.path.isfile(os.path.join(repo_root, ".git")):
        return None
    git_dir = resolve_git_dir(repo_root)
    if git_dir is None:
        return None
    # `read_bounded_text`, not `open()`: this runs on the PreToolUse path, and a FIFO in
    # place of `commondir` would hang the hook (a killed hook = ALLOW).
    try:
        common = read_bounded_text(os.path.join(git_dir, "commondir"))
    except FileNotFoundError:
        return None
    if common is None:
        return None
    common = common.strip()
    if not common:
        return None
    if not os.path.isabs(common):
        common = os.path.join(git_dir, common)
    common = os.path.realpath(common)
    if os.path.basename(common) != ".git" or not os.path.isdir(common):
        return None
    return os.path.dirname(common)


def exempt_worktree_dir(repo_root: str, pc_loader=None) -> str | None:
    """The `exempt_worktree_dirs` entry that exempts this tree, or None.

    THE SIGN IS LOCATION, VERIFIED THROUGH GIT, NOT A PATH NAME: the tree must be a
    linked worktree of THIS repository and its
    directory must lie exactly in `<main>/<dir>/`. A directory merely named
    `<dir>/x` with its own `.git` (a separate `git init`), a worktree nested deeper, or a
    worktree of another repository does not qualify.

    The list is read from the MAIN tree's config through `pc_loader(main_root)` (default:
    `load_project_config`; `--staged` passes a loader that reads the integration branch
    from git). A worktree's own copy of config.json is never consulted, so a worktree
    cannot exempt itself. A rejected config (error) exempts nothing. Any failure => None
    => ordinary arming: no weakening by mistake. File reads only, no subprocess.
    """
    return exempt_lookup(repo_root, pc_loader)[0]


def exempt_lookup(repo_root: str, pc_loader=None) -> tuple[str | None, str | None]:
    """`(exempting dir or None, config error or None)` -- see `exempt_worktree_dir()`.

    The error is returned, not swallowed: a rejected config arms an exempt tree, and the
    block message must say why, or the operator sees "run /deep-review" in a tree that
    the project meant to exempt and looks for the cause in the wrong place.
    """
    try:
        main_root = main_tree_of_worktree(repo_root)
        if main_root is None:
            return None, None
        if pc_loader is None:
            pc_loader = _sk_config().load_project_config
        pc = pc_loader(main_root)
        if pc.error is not None:
            return None, f"{pc.path}: {pc.error}"
        parent = os.path.dirname(os.path.realpath(repo_root))
        for d in pc.exempt_worktree_dirs:
            if parent == os.path.realpath(os.path.join(main_root, d)):
                return d, None
        return None, None
    except Exception:  # noqa: BLE001 - any failure means "not exempt"
        return None, None


def is_exempt_worktree(repo_root: str, pc_loader=None) -> bool:
    """The tree is exempt from the review gate by the main tree's project config."""
    return exempt_worktree_dir(repo_root, pc_loader) is not None


def load_verdict(repo_root: str, pc_loader=None) -> dict:
    """I/O for `decide`: is the task armed and what lies in the artifact.

    Returns an extract; the interpretation is `decide`'s, here is only reading:
      armed   -- `<tasks_dir>/<slug>/` was found, i.e. the task is started in the pipeline;
      slug    -- the candidate confirmed by the directory;
      path    -- where the verdict was looked for (needed in diagnostics);
      verdict -- the parsed JSON or None;
      error   -- `missing` | `unreadable` | `corrupt` | `identity_conflict`.

    `unreadable` and `corrupt` are separated on purpose: "the file could not be read"
    and "the file is not JSON" lead to the same denial but to different operator
    actions, and a merged message sends them to fix the wrong thing.
    """
    troot = tasks_root(repo_root)

    def confirmed(slug):
        return bool(slug) and os.path.isdir(os.path.join(troot, slug))

    marker = read_task_marker(repo_root)
    marker_ok = confirmed(marker)

    # Exempt worktree -- here, not in `decide()`: the decision table stays pure and the
    # outcome is the same as row 5 ("nobody to demand a verdict from"). ONLY WITHOUT A
    # CONFIRMED MARKER: the marker is written by the human pipeline (`sk-task-marker`); a
    # marker in an exempt tree means `/deep-review` -> `/review-fix` runs there, and the
    # premise "this pipeline has no review" does not hold for that session.
    config_note = None
    if not marker_ok:
        exempt, config_note = exempt_lookup(repo_root, pc_loader)
        if exempt is not None:
            return {"armed": False, "slug": None, "path": None,
                    "verdict": None, "error": None, "detail": "exempt_worktree",
                    "exempt_dir": exempt, "from_marker": False, "branch": None}
    name_hit = next((c for c in name_slug_candidates(repo_root) if confirmed(c)), None)

    # MARKER vs TREE DISAGREEMENT -- REFUSAL, NOT PICKING THE FIRST.
    # A marker left in the git-dir by ANOTHER task would otherwise steer the gate to
    # that task's `review-verdict.json`: with `gate: pass` there, writing a test would
    # be allowed although the verdict of the current branch is `fix_required` or
    # missing. A source introduced against "silently not armed" must not produce the
    # mirror defect "silently armed by the WRONG task" -- that is worse: it hands out
    # someone else's PASS as one's own. Two sources named DIFFERENT live tasks => we do
    # not know which one is ours and we do not guess.
    if marker_ok and name_hit and marker != name_hit:
        return {"armed": True, "slug": None, "path": None, "verdict": None,
                "error": "identity_conflict",
                "detail": f"marker names {marker!r}, tree names {name_hit!r}",
                "from_marker": True, "branch": read_branch(repo_root),
                "config_note": config_note}

    slug = marker if marker_ok else name_hit
    if slug is not None:
        task_dir = os.path.join(troot, slug)
        path = os.path.join(task_dir, VERDICT_FILENAME)
        record = {"armed": True, "slug": slug, "path": path,
                  "verdict": None, "error": None, "detail": "",
                  "from_marker": marker_ok and slug != name_hit,
                  "branch": read_branch(repo_root), "config_note": config_note}
        try:
            with open(path, encoding="utf-8") as fh:
                record["verdict"] = json.load(fh)
        except FileNotFoundError:
            record["error"] = "missing"
        except json.JSONDecodeError as exc:
            record["error"] = "corrupt"
            record["detail"] = str(exc)
        except OSError as exc:
            record["error"] = "unreadable"
            record["detail"] = str(exc)
        return record
    return {"armed": False, "slug": None, "path": None,
            "verdict": None, "error": None, "detail": "",
            "from_marker": False, "branch": None}


def _block(record: dict, headline: str, detail: str, file_path: str) -> tuple[int, str]:
    """Diagnostics: what is violated, where to look, what to do.

    A blind `exit 2` is useless: the agent sees only "action rejected" and goes looking
    for a workaround instead of running the review. So the message always carries the
    artifact address and a ready command.
    """
    slug = record.get("slug") or "<not determined>"
    path = record.get("path") or f"{_sk_config().tasks_rel()}/<slug>/{VERDICT_FILENAME}"
    lines = [
        f"BLOCKED: {headline}\n",
        f"Task: {slug}\n",
        f"Verdict artifact: {path}\n",
    ]
    if detail:
        lines.append(f"Reason: {detail}\n")
    if record.get("config_note"):
        # Without this line a tree the project meant to exempt looks like an ordinary block.
        lines.append(f"Project config rejected, exempt_worktree_dirs NOT applied: "
                     f"{record['config_note']}\n")
    if record.get("change_detail"):
        # Without this line an agent in /implement will not understand why an import edit was rejected.
        lines.append(f"{record['change_detail']}\n")
    if file_path:
        lines.append(f"Write requested: {file_path}\n")
    lines.append(
        "What to do: run /deep-review and record the verdict with the gate --\n"
        f"  sk-review-gate --findings <findings.json> --slug {slug}\n"
        "The gate returns 0/1/2 and stores the verdict in the artifact; tests may be\n"
        "written only when gate=pass.\n"
    )
    lines.append(RULE_REF)
    return 2, "".join(lines)


def decide(file_path: str, repo_root: str, verdict_loader,
           change: tuple[str | None, str] | None = None) -> tuple[int, str]:
    """Pure decision table. Returns (exit_code, message for stderr).

    The verdict comes through `verdict_loader(repo_root)` and is not read from here: the
    table must be testable without a filesystem, otherwise a test would measure
    directory layouts instead of rules.

    `change` is the nature of the write, supplied by the adapters: None -- unknown
    (behaviour before 4-bis), otherwise `(before, after)` full file texts;
    `before is None` -- the file is being created.

     #  Condition                                              Outcome
     1  path not parsed, task armed                            2 (fail-loud)
     2  path not parsed, task not armed                        0
     3  file outside the task's tree                           0 (not our jurisdiction)
     4  file name not in TEST_PATTERNS                         0 (silent)
   4-bis file existed and test declarations did not grow       0 (sync, no I/O)
     5  task not armed (no <tasks_dir>/<slug>/)                0 (rule not applicable)
   5-bis marker and tree name DIFFERENT live tasks             2 (identity unknown)
     6  artifact missing                                       2 (review was not run)
   6-bis slug only from marker, tree_branch != this branch     2 (verdict of another tree)
     7  artifact unreadable or does not parse                  2 (fail-closed)
     8  schema_version/slug/gate outside the contract          2 (fail-closed)
   9-bis gate = fix_required and all fix_paths are tests       0 (cycle broken)
     9  gate = fix_required | blocked                          2 (too early to write tests)
    10  gate = pass                                            0

    Rows 6-8 MUST give the SAME outcome as 9: "no verdict" and "negative verdict" differ
    only in the diagnostics text. Collapsing any of them to 0 brings back exactly the
    defect the hook was written for -- a gate that only fires when it is being obeyed anyway.
    """
    # 1-2. No path => no subject of the decision. In an unarmed task that is none of our
    # business; in an armed one a silent pass of an unintelligible write is worse than a
    # false denial.
    if not file_path:
        record = verdict_loader(repo_root)
        if not record.get("armed"):
            return 0, ""
        return _block(record, "write without a parsed path in an armed task.",
                      "no tool_input.file_path in hook input", "")

    root_real = os.path.realpath(repo_root)
    target = os.path.realpath(
        file_path if os.path.isabs(file_path) else os.path.join(root_real, file_path)
    )

    # 3. A file outside the task's tree (scratchpad, ~/.claude/**, a sibling repository):
    # it cannot be committed here, the verdict of this task does not concern it.
    # Traversal inward is caught: realpath brings the path into the tree and the rules below decide.
    if not target.startswith(root_real + os.sep):
        return 0, ""

    # 4. Not a test -- not our seam. The bulk of writes leaves here, before any I/O.
    if not is_test_path(target):
        return 0, ""

    # 4-bis. Editing an existing test file without new declarations is a sync (import,
    # symbol rename, helper signature), not writing a test: it is required by
    # `/implement`, which comes BEFORE `/deep-review`. Decided before the verdict is
    # read -- no extra I/O. Creation (`before is None`), growth, unknown `change` and
    # stacks without a declaration convention go through rows 5-10 as before.
    change_detail = ""
    if change is not None and change[0] is not None:
        before = count_test_decls(target, change[0])
        after = count_test_decls(target, change[1])
        if before is not None and after is not None:
            if after <= before:
                return 0, ""
            change_detail = f"The edit adds test declarations: was {before}, now {after}"

    record = verdict_loader(repo_root)
    if change_detail:
        record = {**record, "change_detail": change_detail}

    # 5. Task not started => nobody to demand a verdict from (see ARMING).
    if not record.get("armed"):
        return 0, ""

    error = record.get("error")
    if error == "identity_conflict":
        # 5-bis. Two identity sources named different existing tasks. A silent
        # preference of either is guessing; see `load_verdict`.
        return _block(record, "task identity is ambiguous -- marker and tree disagree.",
                      f"{record.get('detail', '')}; remove the stale marker "
                      f"(`$(git rev-parse --absolute-git-dir)/task-slug`) or align it with the current task",
                      file_path)
    if error == "missing":
        # 6. The most common case: /write-tests ran before /deep-review.
        return _block(record, "tests are being written before the review verdict: artifact missing.",
                      "/deep-review was not run or its verdict was not recorded by the gate",
                      file_path)
    if error in ("unreadable", "corrupt"):
        # 7. Half a JSON or a locked file is indistinguishable from "no verdict".
        detail = ("artifact is unreadable" if error == "unreadable"
                  else "artifact does not parse as JSON")
        return _block(record, "review verdict is unreadable -- treated as absent.",
                      f"{detail}: {record.get('detail', '')}".strip(), file_path)

    verdict = record.get("verdict")
    if not isinstance(verdict, dict):
        return _block(record, "review verdict is not a JSON object.",
                      f"the artifact holds {type(verdict).__name__}, an object was expected", file_path)

    # 8. Artifact contract (bin/lib/gate.py). An unfamiliar schema is a verdict whose
    # fields mean who knows what; a foreign slug is the verdict of another task.
    if verdict.get("schema_version") != SCHEMA_VERSION:
        return _block(record, "review verdict was written by an incompatible schema.",
                      f"schema_version={verdict.get('schema_version')!r}, "
                      f"expected {SCHEMA_VERSION}", file_path)
    if verdict.get("slug") != record.get("slug"):
        return _block(record, "review verdict belongs to another task.",
                      f"slug in the artifact {verdict.get('slug')!r}, "
                      f"task of the tree {record.get('slug')!r}", file_path)
    # 6-bis. The slug came ONLY from the marker (the tree name does not confirm it) --
    # so the only ground for believing the verdict is ours is the marker itself. The
    # artifact must confirm that the review ran on THIS branch.
    #
    # A MISSING `tree_branch` IS ALSO A DENIAL. Treating a missing field as "no check
    # was made" and passing would be fail-open: a session on a branch with a foreign
    # marker pointing at a task with `gate: pass` and no `tree_branch` would be
    # ALLOWED. The requirement is safe: `gate.py` always fills `tree_branch` with the
    # actual branch when git answered; it is empty only for `unverifiable`, where the
    # verdict is `blocked` anyway. Artifacts without the field at all belong to older
    # schemas and to tasks started before the marker => their `from_marker` is never true.
    if record.get("from_marker"):
        tree_branch = verdict.get("tree_branch")
        branch = record.get("branch")
        if not tree_branch or not branch:
            # Nothing to compare with: either the gate did not record the branch, or
            # the tree is on a detached HEAD. Both are "no confirmation", which per
            # FAIL-CLOSED ON EVERY AXIS OF UNCERTAINTY means denial. (The `not branch`
            # leg was added after a mutation measurement: without it a detached HEAD
            # gave `exit 0`, a silent hole in the marker path.)
            missing = "tree_branch in the artifact" if not tree_branch else "the tree branch (detached HEAD)"
            return _block(record, "marker-based verdict does not confirm the branch.",
                          f"cannot compare: could not read {missing}; the slug was recognised only "
                          f"by the marker -- rerun the gate from the branch's tree, passing the "
                          f"branch field in findings.json",
                          file_path)
        if tree_branch != branch:
            return _block(record, "marker-based verdict was taken from another branch.",
                          f"the artifact claims branch {tree_branch!r}, the tree is on {branch!r}",
                          file_path)

    gate = verdict.get("gate")
    if gate not in KNOWN_GATES:
        return _block(record, "gate state in the verdict is outside the contract.",
                      f"gate={gate!r}, expected one of {list(KNOWN_GATES)}", file_path)

    # 9-bis. FIX findings THAT LIVE IN TESTS do not block the gate.
    #
    # The premise of rule 9 -- "FIX means a wrong model of the world in the code, so it
    # is too early to write tests" -- holds while findings concern PRODUCTION code. When
    # a FIX finding is about the test file itself (a test asserts a refuted predicate),
    # rule 9 forbids exactly the edit it demands: it can only be fixed in a test file,
    # and test files are forbidden until `pass`, which will not come while the finding
    # is alive. The cycle closes and cannot be broken from inside without bypassing the hook.
    #
    # The rule is narrow in STATE and wide in TARGET, both on purpose:
    #   - only `fix_required`; `blocked` (pipeline degenerated) never unblocks -- there
    #     the verdict cannot be trusted at all, a different axis;
    #   - writing ANY test is allowed, not only the listed files: the invariant the gate
    #     protects is "there are no FIX findings in production code". If it holds, the
    #     model of the world in the code has passed review and writing tests under it is safe.
    #
    # A missing `fix_paths` key (old-schema artifact) => block: "unknown" must behave
    # like "there are blockers", otherwise the gate is lifted by silence, not by a fact.
    if gate == FIX_REQUIRED_GATE:
        blockers = verdict.get("fix_paths")
        # The pass is SILENT -- like every other 0 in this table: a pass with stderr
        # text is noise that people start to ignore. Why it is allowed is written in the
        # artifact itself (`fix_paths`) and in the review report.
        if isinstance(blockers, list) and blockers and all(
            isinstance(p, str) and is_test_path(p) for p in blockers
        ):
            return 0, ""

    # 9. Known non-pass. The diagnostics carry `reason`/`detail` from the gate -- it
    # already says why the review is closed, and restating it in other words does harm.
    if gate != PASS_GATE:
        reason = verdict.get("reason") or "?"
        detail = verdict.get("detail") or ""
        return _block(record, f"review verdict = {gate} -- writing tests is premature.",
                      f"gate={gate} (reason={reason}) {detail}".strip(), file_path)

    # 10. The only substantive pass.
    return 0, ""


def staged_mode() -> int:
    """`--staged` mode: the same contract, but the carrier is git, not the edit tool.

    WHY. The PreToolUse matcher catches `Edit|Write`; an edit through `sed`/heredoc/
    `python3 -c` does not run the hook at all. The contract "no tests before
    `gate: pass`" is by nature about what lands IN THE BRANCH, not what lies on disk,
    so its exact carrier is `pre-commit`; intercepting the tool was an approximation.

    THE DECISION IS THE SAME. Only the input adapter differs: a list of paths instead of
    one `tool_input.file_path`, then the same `decide()`. There is no second
    implementation of the contract, or the carriers would drift apart.

    SUBPROCESS IS ACCEPTABLE HERE, unlike the stdin path. A PreToolUse hook has a time
    budget and exceeding it silently ALLOWS the action -- hence the main path avoids git.
    `pre-commit` is not killed by a timeout: it either finishes or fails the commit.

    Codes: 0 -- clean; 1 -- violation; 3 -- verdict not issued.
    One, not two: `decide()` returns 2 (the Claude hook denial code) while the
    `pre-commit` contract requires 1. Without the translation a `case` in the hook
    would file the violation under "could not check" and send the author to fix the wrong thing.
    """
    import subprocess

    def git(*args):
        try:
            res = subprocess.run(["git", *args], capture_output=True, text=True)
        except OSError as exc:
            sys.stderr.write(f"VERDICT NOT ISSUED: git failed to start: {exc}\n")
            return None
        if res.returncode != 0:
            sys.stderr.write(f"VERDICT NOT ISSUED: git {' '.join(args)} -> "
                             f"{res.returncode}: {res.stderr.strip()}\n")
            return None
        return res.stdout

    top = git("rev-parse", "--show-toplevel")
    if top is None:
        return 3
    repo_root = top.strip()

    # STAGED != AUTHORED. During a merge the index carries SOMEONE ELSE'S work: a
    # `git merge main` brings a foreign test file into the staged set, and the gate
    # would blame the author for a file they did not write -- while the task has no
    # verdict yet for a perfectly legitimate reason (before `/deep-review` there should
    # not be one). The guarded predicate is about authorship, and `git diff --cached`
    # measures the content of a transaction; they coincide only on an ordinary commit.
    # The pass is silent.
    for ref in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD"):
        try:
            probe = subprocess.run(["git", "rev-parse", "-q", "--verify", ref],
                                   capture_output=True, text=True)
        except OSError:
            break
        if probe.returncode == 0:
            return 0

    # `-z`: without it git quotes paths with spaces and non-ASCII (`core.quotePath`,
    # on by default and configurable locally), `fnmatchcase` over TEST_PATTERNS would
    # not match the quoted string and the file would pass silently. `--diff-filter=ACMR`
    # excludes deletions: removing a test does not violate "review before tests".
    # `--name-status` serves rule 4-bis: the status distinguishes creation (`A`/`C`) from an edit.
    out = git("-C", repo_root, "diff", "--cached", "--name-status", "-z",
              "--diff-filter=ACMR")
    if out is None:
        return 3

    try:
        has_head = subprocess.run(["git", "-C", repo_root, "rev-parse", "-q", "--verify", "HEAD"],
                                  capture_output=True).returncode == 0
    except OSError:
        has_head = False

    def blob(spec):
        """Blob text; None -- refusal (=> `change=None`, old behaviour). No diagnostics:
        this is not "verdict not issued", merely an unknown nature of the write."""
        try:
            res = subprocess.run(["git", "-C", repo_root, "cat-file", "blob", spec],
                                 capture_output=True)
        except OSError:
            return None
        return res.stdout.decode("utf-8", "replace") if res.returncode == 0 else None

    def staged_change(status, old, rel):
        """`(before, after)` for `decide()`. `R` from a NON-test (`git mv helper.go
        helper_test.go`) is the creation of a test, not the rename of an existing one."""
        after = blob(f":{rel}")
        if after is None:
            return None
        if not has_head or status in ("A", "C") or (status == "R" and not is_test_path(old)):
            return None, after
        before = blob(f"HEAD:{old}")
        return None if before is None else (before, after)

    # `-z --name-status` records: `status\0path`, for `R*`/`C*` -- `status\0old\0new`.
    # Losing the second path would shift the whole tail of the parse.
    entries = []
    tokens = out.split("\0")
    i = 0
    while i < len(tokens) and tokens[i]:
        status = tokens[i][0]
        if status in ("R", "C"):
            old, rel = tokens[i + 1], tokens[i + 2]
            i += 3
        else:
            old = rel = tokens[i + 1]
            i += 2
        entries.append((status, old, rel))

    # Exempt worktrees read the list from the INTEGRATION BRANCH in git, not from the main
    # tree's disk: an uncommitted config.json (written through Bash, where the Edit hook does
    # not fire) must not disarm the commit check. Missing there => no exemption.
    sk = _sk_config()
    staged_pcs: dict = {}

    def committed_pc(main_root):
        if main_root not in staged_pcs:
            pc = sk.load_project_config_from_git(main_root, sk.integration_branch())
            # Once per main tree: a rejected config re-arms exempt trees, and the commit
            # output must say so instead of showing only "artifact missing".
            if pc.error is not None:
                sys.stderr.write(f"exempt_worktree: config rejected: {pc.path}: {pc.error} "
                                 "(no exemption applied)\n")
            for w in pc.warnings:
                sys.stderr.write(f"exempt_worktree: {pc.path}: {w}\n")
            staged_pcs[main_root] = pc
        return staged_pcs[main_root]

    # An exemption must leave a trace here: otherwise how often the gate is disarmed is not
    # measurable. Only in `--staged`: the PreToolUse path stays silent (it would print on
    # every test write).
    exempted = []

    def loader(root):
        record = load_verdict(root, committed_pc)
        if record.get("detail") == "exempt_worktree" and root not in exempted:
            exempted.append(root)
            sys.stderr.write(f"exempt_worktree: {root} ({record.get('exempt_dir')})\n")
        return record

    # The residual bypass of rule 4-bis must stay measurable, or the decision to keep
    # or revert 4-bis would be made blind. Only files that would be denied without
    # `change` are counted -- i.e. those passed by 4-bis specifically, not by an
    # unarmed task or by `pass`.
    synced = []

    violations = 0
    for status, old, rel in entries:
        target = os.path.join(repo_root, rel)
        change = staged_change(status, old, rel) if is_test_path(rel) else None
        code, message = decide(target, repo_root, loader, change)
        if code != 0:
            violations += 1
            if message:
                sys.stderr.write(message)
        elif change is not None and change[0] is not None \
                and decide(target, repo_root, loader)[0] != 0:
            synced.append(f"{rel} ({count_test_decls(rel, change[0])}->"
                          f"{count_test_decls(rel, change[1])})")
    if synced:
        sys.stderr.write(
            f"guard-review-verdict: {len(synced)} test files passed without a review verdict "
            f"by rule 4-bis (no declarations added): {', '.join(synced)}\n"
        )
    return 1 if violations else 0


def main() -> int:
    # The mode is parsed BEFORE reading stdin and by hand, without argparse. Two
    # reasons: (1) in `--staged` stdin is empty, and reading it before parsing would
    # hang pre-commit; (2) argparse exits with code 2 on an unknown flag, and 2 for a
    # Claude hook means DENY the edit -- a typo in a flag would start blocking work.
    args = sys.argv[1:]
    if args:
        if args == ["--staged"]:
            return staged_mode()
        sys.stderr.write(
            "VERDICT NOT ISSUED: unknown arguments "
            f"{args!r}; only --staged is supported\n"
        )
        return 3

    try:
        payload = json.load(sys.stdin)
    except Exception:
        payload = {}
    tool_input = payload.get("tool_input")
    file_path = tool_input.get("file_path", "") if isinstance(tool_input, dict) else ""

    # A relative path resolves against the cwd the harness sends; os.getcwd() is the
    # fallback if the field is absent.
    base = payload.get("cwd") or os.getcwd()

    # An empty path is passed to decide() EMPTY. Joining it with the base
    # (`os.path.join(base, "")` -> a directory) would make rows 1-2 of the table
    # unreachable: decide would get a non-empty path that fails TEST_PATTERNS and answer
    # 0 -- fail-open exactly where fail-loud is declared.
    if file_path:
        target = file_path if os.path.isabs(file_path) else os.path.join(base, file_path)
        probe = os.path.realpath(target)
    else:
        target = ""
        # With no subject, the tree is determined by the session cwd -- the only known landmark.
        probe = os.path.join(os.path.realpath(base), "_")

    repo_root = find_repo_root(probe)
    if repo_root is None:
        # A file outside git => outside the task pipeline: nobody to demand a verdict from.
        return 0

    change = None
    if target and is_test_path(target):
        change = edit_change(payload.get("tool_name"), tool_input, target)
    code, message = decide(target, repo_root, load_verdict, change)
    if message:
        sys.stderr.write(message)
    return code


def edit_change(tool_name, tool_input: dict, target: str) -> tuple[str | None, str] | None:
    """`(before, after)` FULL file texts for rule 4-bis; None -- the nature of the write is unknown.

    Counting is over the full text, not over `old_string`/`new_string` fragments: a
    fragment is blind to context -- `helperB`->`TestB` or removing `// ` before
    `func TestX(` would give 0->0 and pass as a sync. No subprocess.
    """
    if tool_name == "Edit":
        old, new = tool_input.get("old_string"), tool_input.get("new_string")
        if not isinstance(old, str) or not isinstance(new, str):
            return None
        try:
            before = read_bounded_text(target)
        except FileNotFoundError:
            return None  # an Edit of a nonexistent file will not happen -- nothing to judge
        if before is None:
            return None
        replace_all = tool_input.get("replace_all") is True
        # The reconstruction is correct only if the tool matches exactly what
        # `str.replace` does. Not found literally or ambiguous => nature unknown: the
        # tool may match more loosely (quote normalisation, CRLF) and write a
        # `new_string` the count did not see.
        hits = before.count(old) if old else 0
        if hits == 0 or (hits > 1 and not replace_all):
            return None
        after = before.replace(old, new) if replace_all else before.replace(old, new, 1)
        return before, after
    if tool_name == "Write":
        content = tool_input.get("content")
        if not isinstance(content, str):
            return None
        try:
            before = read_bounded_text(target)
        except FileNotFoundError:
            return None, content  # creation
        if before is None:
            return None
        return before, content
    return None


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 -- the subject of handling is exactly "any failure"
        # A crash of the hook must not read as permission: an unverifiable PASS is
        # exactly the outcome being cured here. The traceback is not swallowed (there
        # would be nothing to fix), but the return code is a denial.
        sys.stderr.write(
            "BLOCKED: guard-review-verdict.py crashed -- denied by default.\n"
            f"Error: {type(exc).__name__}: {exc}\n"
            + RULE_REF
        )
        sys.exit(2)
