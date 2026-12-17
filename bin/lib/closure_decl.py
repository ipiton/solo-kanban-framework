#!/usr/bin/env python3
"""closure_decl.py - a closure-journal line declares what it closes (`closes:`).

The closure rule is ONE rule for every oracle (the planning-source resolver, the cleanup
step, the orphan checks). Slug S is closed <=> there is a canonical line
`- YYYY-MM-DD — …` without the marker `withdrawn|reopened|PHANTOM-CLOSURE` such that
  (a) it has a declaration `closes: …` right after the date - and S is in its list
      (case-insensitive); or
  (b) it has no declaration (legacy) - and S is the first slug-bold of the line.
A declaration is authoritative: the line's bold is not read when it is present. A
malformed declaration (`closes:` in position but not in the form) closes nothing - when in
doubt, "not closed".

The shared corpus `tests/testdata/closure_decl/` (lines + golden) pins the rule for every
runtime that implements it. The regexes below use only syntax common to Python `re` and
RE2: `[0-9]` instead of `\\d` (in `re` `\\d` matches Unicode digits), no lookaround.

Usage:
  closure_decl.py closed [--corpus FILE] [--match RE]
                                                  - closed slugs of the window (UPPER, sort -u);
                                                    --match: only lines matching Python regex RE
  closure_decl.py open [--kind K]... [--rev R]    - open slugs of the inventory: SLUG\\tform\\tpath
                                                    (working tree without --rev); the rule is entry_slug
  closure_decl.py check --staged [--cutover D]    - form of the DONE.md lines added in the index
  closure_decl.py check --range B...H [--cutover D] [--require-closure]
                                                  - form + consistency with the inventory at H;
                                                    --require-closure: the range must add a line

Exit codes: 0 - result / clean, 1 - 0 closures (window healthy) / violations,
3 - source not read (the resolver's code 3 is passed through), 2 - usage.
Violation codes: decl-sep-not-em-dash, decl-missing, decl-malformed, decl-dash-mixed,
decl-slug-still-open, closure-missing.

The module is the ONLY carrier of the closure-line form: the pre-commit hook (`--staged`) and
the merge pre-flight (`--range --require-closure`) ask it and keep no regex of their own.
The planning dir comes from sk_config (`${user_config.planning_dir}`).
"""
from __future__ import annotations  # `str | None` annotations on Python < 3.10

import argparse
import fnmatch
import os
import re
import subprocess
import sys
import warnings
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import sk_config  # noqa: E402

PLANNING_SOURCE = SCRIPT_DIR / "planning-source.sh"

# Cut-over date: the form gates judge only lines dated >= CUTOVER; history without a
# declaration stays legal. The default judges every dated line; a project that adopts the
# format on an existing journal sets the adoption date (env SOLO_KANBAN_CLOSURE_CUTOVER or --cutover).
CUTOVER = os.environ.get("SOLO_KANBAN_CLOSURE_CUTOVER") or "0001-01-01"

SLUG = r"[A-Za-z][A-Za-z0-9_]*(?:-[A-Za-z0-9_]+)+"
CANON_RE = re.compile(r"^- ([0-9]{4}-[0-9]{2}-[0-9]{2}) — ")
# A journal line with a date and ANY separator - what the form gate must judge rather than
# skip as "not canonical".
DATED_RE = re.compile(r"^- ([0-9]{4}-[0-9]{2}-[0-9]{2})(?:[^0-9]|$)")
DECL_PREFIX_RE = re.compile(r"^- [0-9]{4}-[0-9]{2}-[0-9]{2} — closes:")
DECL_RE = re.compile(
    r"^- ([0-9]{4}-[0-9]{2}-[0-9]{2}) — closes: (—|`" + SLUG + r"`(?:, `" + SLUG + r"`)*) — "
)
# Gate diagnostics, not a reading rule: `—` mixed with slugs.
MIXED_RE = re.compile(r"^- [0-9]{4}-[0-9]{2}-[0-9]{2} — closes: (?:(?:`" + SLUG + r"`|—), )+(?:`" + SLUG + r"`|—) — ")
SLUGREF_RE = re.compile(r"`(" + SLUG + r")`")
LEGACY_BOLD_RE = re.compile(r"\*\*([A-Z][A-Z0-9_]*(?:-[A-Z0-9_]+)+)\*\*")
EXCLUDE_RE = re.compile(r"withdrawn|reopened|PHANTOM-CLOSURE")

# Openness of a slug in the inventory: an entry per the resolver's canon
# (`planning-source.sh --canon`) - the slug is the first token after the series `[..]`;
# plus the legacy `### SLUG`.
# `entry_slug` below is the ONLY carrier of the rule "inventory line -> slug"; the gate
# `decl-slug-still-open` and the cleanup/strategy steps call it. Do not copy the regex.
OPEN_SLUG_RE = re.compile(r"^- (?:\[[^]]*\])+ ([A-Za-z][A-Za-z0-9_-]+)")
OPEN_SECTION_RE = re.compile(r"^### ([A-Z][A-Z0-9_-]+)$")
INVENTORY_KINDS = ("tech-debt", "bugs", "backlog")


class SourceError(Exception):
    pass


def planning_prefix(repo: Path | None = None) -> str:
    """Planning dir relative to the repo root, with a trailing slash."""
    return sk_config.planning_rel(repo) + "/"


def done_path(repo: Path | None = None) -> str:
    # Only DONE.md, not archive/DONE-*.md: a rotation commit moves finished lines to the
    # archive, and their "addition" there is not authorship.
    return planning_prefix(repo) + "DONE.md"


def closed_in_line(line: str) -> set[str] | None:
    """Slugs (UPPER) closed by the line; None - the line is not canonical."""
    if not CANON_RE.match(line):
        return None
    if EXCLUDE_RE.search(line):
        return set()
    if DECL_PREFIX_RE.match(line):
        m = DECL_RE.match(line)
        if not m or m.group(2) == "—":
            return set()
        return {s.upper() for s in SLUGREF_RE.findall(m.group(2))}
    m = LEGACY_BOLD_RE.search(line)
    return {m.group(1)} if m else set()


def form_violation(line: str, cutover: str) -> str | None:
    """Form violation code for an added line; None - nothing to judge or clean."""
    m = DATED_RE.match(line)
    if not m or m.group(1) < cutover:
        return None
    if not CANON_RE.match(line):
        return "decl-sep-not-em-dash"
    if DECL_RE.match(line):
        return None
    if not DECL_PREFIX_RE.match(line):
        return "decl-missing"
    return "decl-dash-mixed" if MIXED_RE.match(line) else "decl-malformed"


def run(cmd: list[str], cwd: Path | None = None, env: dict | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, cwd=cwd, env=env)
    except OSError as e:
        raise SourceError(f"{cmd[0]} failed to start: {e}") from e


def git(repo: Path, *args: str) -> str:
    res = run(["git", "-C", str(repo), "-c", "core.quotepath=false", *args])
    if res.returncode != 0:
        raise SourceError(f"git {' '.join(args[:2])}: {res.stderr.strip()}")
    return res.stdout


def collect_closed(paths: list[Path], match: re.Pattern[str] | None = None) -> tuple[set[str], int, int]:
    closed: set[str] = set()
    decl = legacy = 0
    for p in paths:
        try:
            text = p.read_text(encoding="utf-8")
        except OSError as e:
            raise SourceError(f"{p}: {e}") from e
        for ln in text.split("\n"):
            if match and not match.search(ln):
                continue
            got = closed_in_line(ln)
            if not got:  # not canonical or withdrawn/reopened - not counted
                continue
            if DECL_PREFIX_RE.match(ln):
                decl += 1
            else:
                legacy += 1
            closed |= got
    return closed, decl, legacy


def cmd_closed(corpus: str | None, match: str | None = None) -> int:
    # The syntax is Python `re`, not POSIX ERE: `[[:space:]]` is valid for `re` and silently
    # matches nothing (only a FutureWarning) => "0 closed", code 1 - an untrustworthy zero
    # posing as a trustworthy one. Compilation warnings are raised to a usage error.
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            match_re = re.compile(match) if match else None
    except (re.error, FutureWarning) as e:
        print(f"usage: --match {match!r}: {e}", file=sys.stderr)
        return 2
    if corpus:
        paths = [Path(corpus)]
        if not paths[0].is_file():
            print(f"WARNING: corpus not read: {corpus}", file=sys.stderr)
            return 3
    else:
        res = run([str(PLANNING_SOURCE), "closures", "sources"])
        if res.returncode != 0:
            sys.stderr.write(res.stderr)
            print("WARNING: closure window is unhealthy - the closed set is untrustworthy", file=sys.stderr)
            return 3 if res.returncode in (1, 3) else res.returncode
        paths = [Path(p) for p in res.stdout.split("\n") if p]
    try:
        closed, decl, legacy = collect_closed(paths, match_re)
    except SourceError as e:
        print(f"WARNING: verdict not reached: {e}", file=sys.stderr)
        return 3
    print(f"closure lines: with declaration {decl}, legacy {legacy}; closed slugs {len(closed)}",
          file=sys.stderr)
    for s in sorted(closed):
        print(s)
    return 0 if closed else 1


def cmd_open(kinds: list[str] | None, rev: str | None) -> int:
    want = tuple(kinds) if kinds else INVENTORY_KINDS
    if unknown := [k for k in want if k not in INVENTORY_KINDS]:
        print(f"usage: --kind outside the inventory {INVENTORY_KINDS}: {unknown}", file=sys.stderr)
        return 2
    try:
        inv = inventory_open(sk_config.repo_root(), rev, want)
    except SourceError as e:
        print(f"WARNING: verdict not reached: {e}", file=sys.stderr)
        return 3
    for s, form in sorted(inv):
        print(f"{s}\t{form}\t{inv[(s, form)]}")
    return 0 if inv else 1


def in_merge(repo: Path) -> bool:
    gd = Path(git(repo, "rev-parse", "--absolute-git-dir").strip())
    return any((gd / h).exists() for h in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD"))


def added_lines(diff: str) -> list[str]:
    return [ln[1:] for ln in diff.split("\n") if ln.startswith("+") and not ln.startswith("+++")]


_RESOLVED: dict[str, list[tuple[str, str]]] = {}
_CANON: dict[str, re.Pattern[str]] = {}


def resolver_rows(flag: str, repo: Path | None = None) -> list[tuple[str, str]]:
    """`planning-source.sh --layout|--canon`, inventory rows; one call per process and flag.

    With `repo` the resolver is pointed at that repository's planning dir."""
    if flag not in _RESOLVED:
        env = None
        if repo is not None:
            env = {**os.environ, "SOLO_KANBAN_PLANNING_DIR": str(sk_config.planning_dir(repo))}
        res = run([str(PLANNING_SOURCE), flag], env=env)
        if res.returncode != 0:
            raise SourceError(f"planning-source.sh {flag}: {res.stderr.strip()}")
        pairs = [ln.partition("\t") for ln in res.stdout.split("\n")]
        _RESOLVED[flag] = [(k, v) for k, _, v in pairs if k in INVENTORY_KINDS and v]
    return _RESOLVED[flag]


def entry_slug(line: str, kind: str) -> tuple[str, str] | None:
    """Slug of the inventory entry of `kind` opened by the line: (UPPER, "bullet"|"section"); None - not a header.

    Bullet - a line per the resolver's canon for `kind`, the slug is the first token after
    the series `[..]` (any number of brackets, whole); section - legacy `### SLUG`.
    """
    if not _CANON:
        _CANON.update((k, re.compile(e)) for k, e in resolver_rows("--canon"))
        if set(_CANON) != set(INVENTORY_KINDS):
            _CANON.clear()
            raise SourceError("the resolver's inventory canon is incomplete")
    canon = _CANON
    if kind not in canon:
        raise SourceError(f"kind {kind!r} is outside the inventory {INVENTORY_KINDS}")
    if canon[kind].match(line) and (m := OPEN_SLUG_RE.match(line)):
        return m.group(1).upper(), "bullet"
    if m := OPEN_SECTION_RE.match(line):
        return m.group(1).upper(), "section"
    return None


def inventory_open(repo: Path, rev: str | None,
                   kinds: tuple[str, ...] = INVENTORY_KINDS) -> dict[tuple[str, str], str]:
    """Open inventory slugs: (UPPER, form) -> path of the first occurrence.

    The key is a pair, not a slug: an index file may hold one entry under TWO headers
    (`### SLUG` and below it `- [P4]… SLUG`); a slug-only key would keep one form and a
    cleanup step would remove the header and abandon the entry body.

    The layout comes from the resolver (`planning-source.sh --layout`). With `rev` the files
    are read from the revision tree (the gate judges what goes into the merge); rev=None is
    the working tree (cleanup edits the files on disk and checks those).
    """
    prefix = planning_prefix(repo)
    globs = [(k, prefix + g) for k, g in resolver_rows("--layout", repo) if k in kinds]
    if not globs:
        raise SourceError("the resolver's inventory layout is incomplete")
    if rev is None:
        files = sorted(p.relative_to(repo).as_posix()
                       for p in (repo / prefix).rglob("*.md") if p.is_file())
    else:
        files = git(repo, "ls-tree", "-r", "--name-only", rev, "--", prefix).split("\n")
    open_slugs: dict[tuple[str, str], str] = {}
    seen = 0
    for f in files:
        own = [k for k, g in globs if f and fnmatch.fnmatchcase(f, g)]
        if not own:
            continue
        seen += 1
        if rev is None:
            try:
                text = (repo / f).read_text(encoding="utf-8")
            except OSError as e:
                raise SourceError(f"{f}: {e}") from e
        else:
            text = git(repo, "show", f"{rev}:{f}")
        for ln in text.split("\n"):
            if got := entry_slug(ln, own[0]):
                open_slugs.setdefault(got, f)
    if not seen:
        raise SourceError(f"no inventory file on {rev or 'the working tree'}")
    return open_slugs


def judge_staged(repo: Path, cutover: str) -> list[str]:
    if in_merge(repo):
        return []
    done = done_path(repo)
    staged = git(repo, "diff", "--cached", "--name-only", "--no-renames", "--diff-filter=AM").split("\n")
    if done not in staged:
        return []
    diff = git(repo, "diff", "--cached", "--no-renames", "-U0", "--", done)
    return [f"{done}: {code}: {ln[:110]}" for ln in added_lines(diff)
            if (code := form_violation(ln, cutover))]


def judge_range(repo: Path, rng: str, cutover: str, require_closure: bool = False) -> list[str]:
    base, sep, head = rng.partition("...")
    if not sep or not base or not head:
        raise ValueError(f"the range must be B...H, got {rng!r}")
    done = done_path(repo)
    diff = git(repo, "diff", "--no-renames", "-U0", rng, "--", done)
    added = [ln for ln in added_lines(diff) if DATED_RE.match(ln)]
    bad = [f"{done}: {code}: {ln[:110]}" for ln in added if (code := form_violation(ln, cutover))]
    if require_closure and not any(CANON_RE.match(ln) for ln in added):
        bad.insert(0, f"{done}: closure-missing: the branch adds no closure record")
    if not added:
        return bad
    declared = set()
    for ln in added:
        m = DECL_RE.match(ln)
        if m and m.group(1) >= cutover and not EXCLUDE_RE.search(ln):
            declared |= closed_in_line(ln) or set()
    if declared:
        where: dict[str, str] = {}
        for (s, _), f in inventory_open(repo, head).items():
            where.setdefault(s, f)
        bad += [f"{done}: decl-slug-still-open {s} {where[s]}" for s in sorted(declared) if s in where]
    return bad


def cmd_check(a: argparse.Namespace) -> int:
    repo = Path(a.repo).resolve() if a.repo else sk_config.repo_root()
    try:
        bad = (judge_staged(repo, a.cutover) if a.staged
               else judge_range(repo, a.range, a.cutover, a.require_closure))
    except ValueError as e:
        print(f"usage: {e}", file=sys.stderr)
        return 2
    except SourceError as e:
        print(f"WARNING: verdict not reached: {e}", file=sys.stderr)
        return 3
    for b in bad:
        print(f"VIOLATION: {b}")
    if any("decl-sep-not-em-dash" in b for b in bad):
        print("   decl-sep-not-em-dash: after the date use an em dash ` — ` (U+2014), not `-` or `–`.")
    if any(c in b for b in bad for c in ("decl-missing", "decl-malformed", "decl-dash-mixed")):
        print("   a closure line must start `- YYYY-MM-DD — closes: `SLUG`[, `SLUG`] — `\n"
              "   (inventory entries closed whole) or `closes: — — ` (slice/axis/partial).")
    if any("decl-slug-still-open" in b for b in bad):
        print("   decl-slug-still-open: delete the inventory entry or declare `closes: —` (finalize step).")
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("closed")
    c.add_argument("--corpus")
    c.add_argument("--match")
    o = sub.add_parser("open")
    o.add_argument("--kind", action="append")
    o.add_argument("--rev")
    k = sub.add_parser("check")
    mode = k.add_mutually_exclusive_group(required=True)
    mode.add_argument("--staged", action="store_true")
    mode.add_argument("--range")
    k.add_argument("--cutover", default=CUTOVER)
    k.add_argument("--require-closure", action="store_true")
    k.add_argument("--repo", default=None,
                   help="repository root (default: the repository of $CLAUDE_PROJECT_DIR or the cwd)")
    a = ap.parse_args()
    if a.cmd == "check" and a.require_closure and a.staged:
        print("usage: --require-closure only with --range", file=sys.stderr)
        return 2
    if a.cmd == "check" and not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", a.cutover):
        print(f"usage: --cutover YYYY-MM-DD, got {a.cutover!r}", file=sys.stderr)
        return 2
    # An uncaught Python exception exits with code 1 - the same code that means "window
    # healthy, 0 closures" for `closed`: an orphan gate would read a crash as a trustworthy
    # zero (fail-open; UnicodeDecodeError is a ValueError, not an OSError). Any crash is code 3.
    try:
        if a.cmd == "closed":
            return cmd_closed(a.corpus, a.match)
        if a.cmd == "open":
            return cmd_open(a.kind, a.rev)
        return cmd_check(a)
    except Exception as e:  # noqa: BLE001 - process boundary, the crash type does not matter
        print(f"WARNING: verdict not reached: {type(e).__name__}: {e}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
