#!/usr/bin/env python3
"""dedup.py - duplicate candidates among the `entries/` catalog records added by a branch.

Called as `sk-dedup [--base <ref>]` from the finalize step - a WARNING, not a gate: a
similarity score does not separate a duplicate from a neighbour on the same topic. The agent
decides after reading both entries.

Two axes for every new entry:
  * semantic - OPTIONAL. Enabled only when the env SOLO_KANBAN_MEMORY_URL points at a
    memory/search HTTP server exposing `GET /health` and `POST /console/api/query`
    (`{"query", "limit", "mode": "documents"}` -> `results.results[].path/score`, paths
    relative to the repository root, the index being the integration branch). The top-10
    window of the whole corpus is intersected with `entries/`, collapsed by path, top-3;
    there is no score threshold - the cut-off is the window. The endpoint is not a versioned
    API: this script alone holds the response shape (if it changes the axis goes to
    `unavailable`, not to a silent "clean"). Without the env var the axis prints
    `semantic=skipped` and is not an error.
  * lexical - the `find-near-duplicates.py` method against the blobs of `--base` and the
    neighbouring worktrees' OWN entries. Copies of base entries in neighbouring trees are NOT
    part of the corpus: many copies would lift the df of every shingle above `MAX_DF` and the
    axis would silently go blind against the base. The guarantee holds for entries that ARE in
    `--base`: an entry deleted from the base is recognised neither by path nor by blob in a
    tree cut from an old base and enters the corpus as the neighbour's "own". Accepted: such
    copies are judged only against closed entries, and only their own df can go blind.

Exit codes: 0 - no new entries, or every enabled axis answered and there are no candidates -
1 - there is a candidate - 3 - no candidates, but an axis did not answer. 3 != 0: "did not
ask" is not "clean". Usage errors (`--base` unresolved, no merge-base) exit 2.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import importlib.util
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import planning_entry as pe  # noqa: E402
import sk_config  # noqa: E402

_spec = importlib.util.spec_from_file_location("fnd", HERE / "find-near-duplicates.py")
fnd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fnd)

# How many hits of the whole corpus we ask the server for; the intersection with `entries/`
# happens inside the window. The ceiling is the server's: a typical search engine clamps the
# limit (default 10) and silently returns no more.
TOP_WINDOW = 10
TOP_K = 3  # how many candidate files to print per new entry
QUERY_CHARS = 500
LEX_THRESHOLD = 0.25
HEALTH_TIMEOUT, FIRST_QUERY_TIMEOUT, QUERY_TIMEOUT = 2, 30, 10  # a cold index can take ~13 s
REMINDER = "candidate, not a verdict: read both entries and decide - extend the existing one or file a neighbour"


def entries_prefix() -> str:
    return sk_config.planning_rel(pe.REPO_ROOT) + "/entries/"


def memory_url() -> str:
    return os.environ.get("SOLO_KANBAN_MEMORY_URL", "").strip().rstrip("/")


def git(*args: str, stdin: bytes | None = None) -> bytes:
    res = subprocess.run(["git", "-C", str(pe.REPO_ROOT), *args], input=stdin, capture_output=True)
    if res.returncode != 0:
        raise pe.SourceError(f"git {args[0]} -> exit {res.returncode}: {res.stderr.decode(errors='replace').strip()}")
    return res.stdout


def new_entries(mb: str) -> list[str]:
    """`*.md` under `entries/` added by the branch, including untracked ones: the finalize
    step writes the file and commits later, so at the dedup step the entry is usually still
    outside the index."""
    prefix = entries_prefix()
    added = git("diff", "--diff-filter=A", "--name-only", "-z", mb, "--", prefix)
    others = git("ls-files", "--others", "--exclude-standard", "-z", "--", prefix)
    paths = {p for p in (added + others).decode("utf-8", "surrogateescape").split("\0") if p.endswith(".md")}
    return sorted(paths)


def read_blobs(shas: list[str]) -> dict[str, bytes]:
    """Blobs in one `git cat-file --batch`: `<sha> blob <size>\\n<bytes>\\n` per request."""
    if not shas:
        return {}
    out = git("cat-file", "--batch", stdin="".join(s + "\n" for s in shas).encode())
    blobs: dict[str, bytes] = {}
    pos = 0
    for sha in shas:
        nl = out.index(b"\n", pos)
        header = out[pos:nl].decode(errors="replace").split(" ")
        if len(header) != 3 or header[1] != "blob":
            raise pe.SourceError(f"blob {sha} not read: {' '.join(header)}")
        size = int(header[2])
        blobs[sha] = out[nl + 1:nl + 1 + size]
        pos = nl + 1 + size + 1
    return blobs


def blob_sha(data: bytes) -> str:
    # = `git hash-object` without filters (assumes no clean/smudge filters or autocrlf).
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def neighbour_trees() -> tuple[list[Path], int]:
    """Neighbouring worktrees: without the main one (its role is played by `--base`), our own
    and bare ones. `prunable` trees and trees without the entries dir are skipped with a count."""
    prefix = entries_prefix()
    own = os.path.realpath(git("rev-parse", "--show-toplevel").decode().strip())
    blocks = git("worktree", "list", "--porcelain").decode("utf-8", "surrogateescape").split("\n\n")
    trees: list[Path] = []
    skipped = 0
    for block in blocks[1:]:
        lines = block.splitlines()
        if not lines or not lines[0].startswith("worktree "):
            continue
        path = lines[0][len("worktree "):]
        if "bare" in lines or os.path.realpath(path) == own:
            continue
        if any(ln.startswith("prunable") for ln in lines) or not (Path(path) / prefix).is_dir():
            skipped += 1
            continue
        trees.append(Path(path))
    return trees, skipped


def lexical_corpus(base: str) -> tuple[list, int, int]:
    """The `base` catalog from blobs + the neighbours' own entries: the path is not in the
    `base` tree (cuts off stale versions of base entries in trees cut from an old base) AND
    the blob is not among the `base` blobs (cuts off renamed copies). A neighbour's edit of an
    existing entry is not judged - it is not "new"."""
    prefix = entries_prefix()
    corpus: list = []
    main_paths: set[str] = set()
    main_blobs: set[str] = set()
    rows = []
    for rec in git("ls-tree", "-r", "-z", base, "--", prefix).split(b"\0"):
        meta, _, path = rec.decode("utf-8", "surrogateescape").partition("\t")
        if meta.split(" ")[1:2] == ["blob"] and path.endswith(".md"):
            rows.append((meta.split(" ")[2], path))
    blobs = read_blobs([sha for sha, _ in rows])
    for sha, path in rows:
        main_paths.add(path)
        main_blobs.add(sha)
        corpus += fnd.parse_text(blobs[sha].decode("utf-8", "replace"), f"main:{path}", fnd.SHINGLE_SIZE)

    trees, skipped = neighbour_trees()
    ok = 0
    for tree in trees:
        try:
            own: list = []
            for file in sorted((tree / prefix).rglob("*.md")):
                rel = file.relative_to(tree).as_posix()
                if rel in main_paths:
                    continue
                data = file.read_bytes()
                if blob_sha(data) not in main_blobs:
                    own += fnd.parse_text(data.decode("utf-8", "replace"), f"{tree}:{rel}", fnd.SHINGLE_SIZE)
        except OSError:
            skipped += 1  # neighbours are outside the branch's responsibility: skip with a count
            continue
        corpus += own
        ok += 1
    return corpus, ok, skipped


def lexical_axis(new: dict[str, str], corpus: list) -> list[tuple[str, str, str, str]]:
    mine = [e for path, text in new.items() for e in fnd.parse_text(text, f"branch:{path}", fnd.SHINGLE_SIZE)]
    judged = [e for e in mine + corpus if len(e.shingles) >= fnd.MIN_SHINGLES]  # short ones are not judged
    fresh = {i for i, e in enumerate(judged) if e.path.startswith("branch:")}
    found, _ = fnd.find_pairs(judged, LEX_THRESHOLD, fnd.MAX_DF)
    rows, seen = [], set()
    for best, _, _, _, a, b in found:
        if a not in fresh and b not in fresh:
            continue
        left, right = (judged[a], judged[b]) if a in fresh else (judged[b], judged[a])
        key = frozenset((left.path, right.path)) if right.path.startswith("branch:") else (left.path, right.path)
        if left.path == right.path or key in seen:
            continue
        seen.add(key)
        rows.append(("lexical", f"{best:.0%}", left.path[len("branch:"):], right.path))
    return rows


def query_text(path: str, text: str) -> str:
    """Title + Problem; without them (the canon is broken - `sk-plan validate` judges that) - the start of the body."""
    kind = path[len(entries_prefix()):].split("/")[0]
    try:
        entries, _ = pe.parse(text, kind)
    except (pe.SourceError, KeyError):
        entries = []
    fields = entries[0].fields if entries else {}
    query = " ".join(fields.get(k, "").strip() for k in ("Title", "Problem")).strip()
    return (query or text)[:QUERY_CHARS]


def _reason(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTP {exc.code}"
    if isinstance(exc, TimeoutError) or "timed out" in str(exc):
        return "timeout"
    detail = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    return " ".join(f"{type(exc).__name__}: {detail}".split())[:80]


def semantic_axis(new: dict[str, str]) -> tuple[list[tuple[str, str, str, str]], str]:
    """All or nothing: a partial answer is indistinguishable from a full one, so any failure fails the whole axis.

    Disabled (status `skipped`, not an error) unless SOLO_KANBAN_MEMORY_URL is set."""
    url = memory_url()
    if not url:
        return [], "skipped"
    prefix = entries_prefix()
    rows = []
    try:
        with urllib.request.urlopen(f"{url}/health", timeout=HEALTH_TIMEOUT) as resp:
            resp.read()
        timeout = FIRST_QUERY_TIMEOUT
        blind = 0  # requests whose window holds no `entries/`: "0 candidates" there != "clean"
        for path, text in new.items():
            payload = json.dumps({"query": query_text(path, text), "limit": TOP_WINDOW, "mode": "documents"}).encode()
            req = urllib.request.Request(f"{url}/console/api/query", data=payload,
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = json.load(resp)
            timeout = QUERY_TIMEOUT
            hits = body.get("results", {}).get("results") if isinstance(body, dict) else None
            if not isinstance(hits, list):
                return [], "unavailable(no results in response)"
            best: dict[str, float] = {}
            for hit in hits:
                hp, score = str(hit.get("path") or ""), float(hit.get("score") or 0)
                # The same path is not dropped: the index is the integration branch, the
                # branch's file is not in it, so a matching path is a base entry with the
                # same slug (add/add).
                if hp.startswith(prefix) and score > best.get(hp, -1.0):
                    best[hp] = score
            blind += not best
            for hp, score in sorted(best.items(), key=lambda kv: -kv[1])[:TOP_K]:
                rows.append(("semantic", f"{score:.3f}", path, f"main:{hp}"))
    except (OSError, ValueError, AttributeError, http.client.HTTPException) as exc:
        return [], f"unavailable({_reason(exc)})"
    return rows, f"ok(no entries/ in window {blind}/{len(new)})" if blind else "ok"


def run(mb: str, base: str) -> int:
    paths = new_entries(mb)
    if not paths:
        print("dedup: new=0 semantic=skipped lexical=ok worktrees=0")  # the network is not touched
        return 0
    new = {}
    for path in paths:
        try:
            new[path] = (pe.REPO_ROOT / path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise pe.SourceError(f"{path}: {exc}") from exc

    sem_rows, sem = semantic_axis(new)
    try:
        corpus, trees_ok, skipped = lexical_corpus(base)
        lex_rows, lex = lexical_axis(new, corpus), "ok"
    except (pe.SourceError, OSError, ValueError) as exc:
        lex_rows, lex, trees_ok, skipped = [], f"unavailable({' '.join(str(exc).split())[:80]})", 0, 0

    print(f"dedup: new={len(paths)} semantic={sem} lexical={lex} worktrees={trees_ok}"
          + (f" (skipped {skipped})" if skipped else ""))
    rows = sem_rows + lex_rows
    for row in rows:
        print("\t".join(row))
    if rows:
        print(REMINDER)
        return 1
    return 3 if "unavailable" in sem + lex else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base", default=sk_config.integration_branch(),
                    help="ref to compare against (default: the integration branch)")
    args = ap.parse_args(argv)
    # Not through `git()`: its failure is a SourceError => 3, while an unresolvable `--base` is usage => 2.
    for cmd in (["rev-parse", "--verify", "--quiet", f"{args.base}^{{commit}}"], ["merge-base", "HEAD", args.base]):
        res = subprocess.run(["git", "-C", str(pe.REPO_ROOT), *cmd], capture_output=True, text=True)
        if res.returncode != 0:
            print(f"usage: dedup: git {' '.join(cmd)} -> exit {res.returncode} {res.stderr.strip()}", file=sys.stderr)
            return 2
    try:
        return run(res.stdout.strip(), args.base)
    except pe.SourceError as exc:
        print(f"WARNING: verdict not reached: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
