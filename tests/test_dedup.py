#!/usr/bin/env python3
"""Mutation checks of `sk-dedup` - duplicate candidates among new catalog entries (`dedup.py`).

Cases are tied to the test plan T1-T8 and the invariants I1/I2/I3/I7, edge cases 1/3/4/5/7.

Rig: a temporary git repository (main -> branch `feature`) with copies of the scripts - the
repo root of `dedup.py` becomes this repository; a fake `http.server` in a thread answers with
the SHAPE of the memory endpoint (`results.results[].path/score`, a repo-relative path) and
counts requests. The semantic axis is enabled by the env SOLO_KANBAN_MEMORY_URL.

The oracle compares output lines and the request counter, not only the exit code: `dedup`
returns 1 for any axis, and an "exit 1" test would not turn red if the finding came from the
wrong axis or the wrong candidate.

I3 is held by TWO cases, one per half of the filter of a neighbour's own entries: path not in
base (`stale_version`) and blob not in base (`renamed_copy`). Each half alone lets through the
class that the other catches - removing either turns its own case red.

Run: python3 tests/test_dedup.py   (or pytest)
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "bin" / "lib"
SCRIPTS = ("sk_config.py", "planning_entry.py", "planning-source.sh", "dedup.py", "find-near-duplicates.py")
BUGS = "docs/planning/entries/bugs"


def words(prefix: str, n: int = 40) -> str:
    """Prose of `n` distinct words: different prefixes share no shingle, equal ones share all."""
    return " ".join(f"{prefix}{i}" for i in range(n))


def entry(slug: str, problem: str) -> str:
    return (f"- [P2][scripts][bug][S] {slug}\n  Title: {slug}\n  Problem: {problem}\n  Impact: i\n"
            f"  Fix: f\n  Refs: r\n  Status: open\n")


def hits(*pairs: tuple[str, float]) -> dict:
    return {"results": {"results": [{"path": p, "score": s, "id": f"{p}-{i}"} for i, (p, s) in enumerate(pairs)]}}


# -- Fake memory server -------------------------------------------------------------


class Fake:
    """`/health` -> 200; `/console/api/query` -> the next reply from `replies` (the last one repeats).
    A reply is a dict (JSON 200) or an int (an HTTP error code). `calls` - all requests (method, path, body)."""

    def __init__(self, *replies: dict | int, health: int = 200):
        self.replies, self.health, self.calls = list(replies) or [hits()], health, []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def _send(self, code: int, obj: object) -> None:
                data = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):  # noqa: N802
                fake.calls.append(("GET", self.path, None))
                self._send(fake.health, {"status": "ok"})

            def do_POST(self):  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                fake.calls.append(("POST", self.path, body))
                reply = fake.replies.pop(0) if len(fake.replies) > 1 else fake.replies[0]
                if isinstance(reply, int):
                    self._send(reply, {"error": "boom"})
                else:
                    self._send(200, reply)

            def log_message(self, *args):  # keep the test output quiet
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def queries(self) -> list[dict]:
        return [b for m, p, b in self.calls if m == "POST" and p == "/console/api/query"]

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def dead_url() -> str:
    """A port that nobody listens on: take it and release it."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{s.getsockname()[1]}"


# -- Rig: a temporary repository ----------------------------------------------------


class Repo:
    """The root is `<tmp>/repo`, neighbouring worktrees are `<tmp>/<name>` (outside the root, as in life)."""

    def __init__(self, tmp: str):
        self.tmp = Path(tmp)
        self.root = self.tmp / "repo"
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("GIT_", "SOLO_KANBAN_", "CLAUDE_PLUGIN_OPTION_", "CLAUDE_PROJECT_DIR"))}
        self.env.update({"SOLO_KANBAN_PLANNING_DIR": "docs/planning",
                         "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull})
        (self.root / "bin" / "lib").mkdir(parents=True)
        for name in SCRIPTS:
            shutil.copy2(LIB / name, self.root / "bin" / "lib" / name)
        (self.root / BUGS).mkdir(parents=True)
        (self.root / ".gitignore").write_text(".DS_Store\n__pycache__/\n", encoding="utf-8")
        self.git("init", "-q", "-b", "main")
        self.commit("init")

    def git(self, *args: str, cwd: Path | None = None) -> str:
        return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=cwd or self.root,
                              env=self.env, capture_output=True, text=True, check=True).stdout

    def commit(self, msg: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-qm", msg, "--allow-empty")

    def write(self, slug: str, problem: str, root: Path | None = None, name: str | None = None) -> str:
        rel = f"{BUGS}/{name or slug}.md"
        p = (root or self.root) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(entry(slug, problem), encoding="utf-8")
        return rel

    def branch(self) -> None:
        self.git("checkout", "-q", "-b", "feature")

    def worktree(self, name: str, commit: str, *opts: str) -> Path:
        path = self.tmp / name
        self.git("worktree", "add", "-q", *opts, str(path), commit)
        return path

    def dedup(self, url: str | None, *args: str) -> tuple[int, str, list[str], str]:
        """-> (code, status line, candidate lines, stderr). `url=None` leaves the semantic axis disabled."""
        env = {**self.env, **({"SOLO_KANBAN_MEMORY_URL": url} if url else {})}
        res = subprocess.run([sys.executable, "bin/lib/dedup.py", "--base", "main", *args],
                             cwd=self.root, env=env, capture_output=True, text=True)
        lines = res.stdout.splitlines()
        status = next((ln for ln in lines if ln.startswith("dedup: ")), "")
        rows = [ln for ln in lines if ln.startswith(("semantic\t", "lexical\t"))]
        return res.returncode, status, rows, res.stderr


def pairs(rows: list[str]) -> list[tuple[str, str, str]]:
    """Rows without the score: (axis, new entry, candidate). Coverage of entries with different slugs
    is < 100% (the slug is part of the header and `Title`); its exact value is the business of `find-near-duplicates`."""
    return [(a, n, c) for a, _, n, c in (row.split("\t") for row in rows)]


def lab(fn):
    """A temporary directory + rig; removed together with the worktrees."""
    def wrapper():
        with tempfile.TemporaryDirectory() as tmp:
            fn(Repo(tmp))
    wrapper.__name__, wrapper.__doc__ = fn.__name__, fn.__doc__
    return wrapper


# -- T1/T2: the semantic axis and its mutation -----------------------------------------


@lab
def test_t1_semantic_keeps_only_entries_prefix(r: Repo):
    """T1. Catches: the `entries/` prefix filter was removed - a monolith `tech-debt/P3.md` (higher by
    score) would be printed as a candidate; or the path filter is broken and the axis is "no candidates" forever."""
    r.write("X", words("x"))
    r.commit("main: X")
    r.branch()
    new = r.write("NEW", words("n"))
    r.commit("feature: NEW")
    fake = Fake(hits(("docs/planning/tech-debt/P3.md", 0.99), (f"{BUGS}/X.md", 0.9)))
    try:
        rc, status, rows, err = r.dedup(fake.url)
    finally:
        fake.close()
    assert rc == 1, (rc, status, rows, err)
    assert rows == [f"semantic\t0.900\t{new}\tmain:{BUGS}/X.md"], rows
    assert "semantic=ok" in status and "lexical=ok" in status, status
    q = fake.queries()
    assert len(q) == 1 and q[0]["limit"] == 10, q
    # The query is Title + Problem, not the whole body: the Fix/Refs fields are not in it.
    assert q[0]["query"] == f"NEW {words('n')}", q[0]["query"]


@lab
def test_t2_no_new_entries_no_network(r: Repo):
    """T2 / I1 (a T1 mutation: the new entry was deleted). Catches: a branch without new entries still
    goes to the network (a request to the fake) or returns 3 with a dead server - the check would cost every merge."""
    r.write("X", words("x"))
    r.commit("main: X")
    r.branch()
    new = r.write("NEW", words("n"))
    (r.root / new).unlink()
    fake = Fake(hits((f"{BUGS}/X.md", 0.9)))
    try:
        rc, status, rows, _ = r.dedup(fake.url)
    finally:
        fake.close()
    assert (rc, rows) == (0, []), (rc, status, rows)
    assert status.startswith("dedup: new=0 "), status
    assert fake.calls == [], fake.calls
    rc, _, _, _ = r.dedup(dead_url())
    assert rc == 0, "I1: without new entries a dead server must not give 3"


# -- T3/T8/I2: an axis failure != "clean" -------------------------------------------------


@lab
def test_t3_dead_server_is_3_not_0(r: Repo):
    """T3 / I2. Catches: a server failure is swallowed - "did not ask" looks like "no duplicates" (exit 0)."""
    r.write("X", words("x"))
    r.commit("main: X")
    r.branch()
    r.write("NEW", words("n"))
    rc, status, rows, _ = r.dedup(dead_url())
    assert (rc, rows) == (3, []), (rc, status, rows)
    assert "semantic=unavailable(" in status and "lexical=ok" in status, status


@lab
def test_t8_candidate_beats_dead_axis(r: Repo):
    """T8. Catches: the code priority is inverted - a lexical finding with a dead server would give 3,
    and the agent would read "the instrument failed" instead of "here is a candidate"."""
    r.write("X", words("x"))
    r.commit("main: X")
    r.branch()
    new = r.write("NEW", words("x"))
    rc, status, rows, _ = r.dedup(dead_url())
    assert rc == 1, (rc, status, rows)
    assert pairs(rows) == [("lexical", new, f"main:{BUGS}/X.md")], rows
    assert "semantic=unavailable(" in status, status


@lab
def test_i7_partial_semantic_answer_not_printed(r: Repo):
    """I7. Catches: the answer for the first entry is printed and the failure for the second is swallowed -
    a silently incomplete output is indistinguishable from a full one."""
    r.write("X", words("x"))
    r.commit("main: X")
    r.branch()
    r.write("NEW1", words("a"))
    r.write("NEW2", words("b"))
    fake = Fake(hits((f"{BUGS}/X.md", 0.9)), 500)
    try:
        rc, status, rows, _ = r.dedup(fake.url)
    finally:
        fake.close()
    assert (rc, rows) == (3, []), (rc, status, rows)
    assert "semantic=unavailable(HTTP 500)" in status, status


@lab
def test_malformed_response_is_unavailable(r: Repo):
    """Catches: the response shape of the endpoint changed (it is not versioned) - without `results.results`
    the axis would silently give "no candidates" => exit 0 instead of 3."""
    r.branch()
    r.write("NEW", words("n"))
    fake = Fake({"items": [{"path": f"{BUGS}/X.md", "score": 0.9}]})
    try:
        rc, status, _, _ = r.dedup(fake.url)
    finally:
        fake.close()
    assert rc == 3 and "semantic=unavailable(no results in response)" in status, (rc, status)


@lab
def test_health_error_is_unavailable(r: Repo):
    """Catches: `/health` is not 200 (the instance is alive but ill) and is taken for readiness - requests
    would go to a not-ready index."""
    r.branch()
    r.write("NEW", words("n"))
    fake = Fake(health=503)
    try:
        rc, status, _, _ = r.dedup(fake.url)
    finally:
        fake.close()
    assert rc == 3 and "semantic=unavailable(HTTP 503)" in status, (rc, status)
    assert fake.queries() == [], "after an unhealthy /health there must be no requests"


@lab
def test_blind_window_reported_in_status(r: Repo):
    """Catches: a top-10 window without a single `entries/` silently = "clean". The status must say that
    the axis saw nothing for this entry (the cut-off is the window)."""
    r.branch()
    r.write("NEW", words("n"))
    fake = Fake(hits(("docs/planning/tech-debt/P3.md", 0.95)))
    try:
        rc, status, rows, _ = r.dedup(fake.url)
    finally:
        fake.close()
    assert (rc, rows) == (0, []), (rc, status, rows)
    assert "semantic=ok(no entries/ in window 1/1)" in status, status


# -- T4/T6: the source of new entries and the output shape -----------------------------


@lab
def test_t4_untracked_entry_is_found(r: Repo):
    """T4. Catches: new entries are taken only from `git diff` - at the dedup step of finalize the entry is
    still untracked (written earlier, committed later), and the check would always be "nothing to judge"."""
    r.write("X", words("x"))
    r.commit("main: X")
    r.branch()
    new = r.write("NEW", words("x"))  # without git add
    rc, status, rows, _ = r.dedup(dead_url())
    assert rc == 1 and status.startswith("dedup: new=1 "), (rc, status)
    assert pairs(rows) == [("lexical", new, f"main:{BUGS}/X.md")], rows


@lab
def test_t6_chunks_collapsed_and_top_k(r: Repo):
    """T6. Catches: chunks of one file are each printed (5 rows for one candidate) or not the best chunk is
    taken; the top-3 cut is removed - the agent drowns in same-topic neighbours."""
    r.branch()
    new = r.write("NEW", words("n"))
    x, y, z, w = (f"{BUGS}/{s}.md" for s in "XYZW")
    fake = Fake(hits((x, 0.5), (x, 0.7), (x, 0.95), (x, 0.6), (x, 0.8), (y, 0.9), (z, 0.85), (w, 0.4)))
    try:
        rc, _, rows, _ = r.dedup(fake.url)
    finally:
        fake.close()
    assert rc == 1, rc
    assert rows == [f"semantic\t0.950\t{new}\tmain:{x}", f"semantic\t0.900\t{new}\tmain:{y}",
                    f"semantic\t0.850\t{new}\tmain:{z}"], rows


@lab
def test_semantic_same_path_is_candidate(r: Repo):
    """Edge case 3 (semantic). Catches: the "obvious" edit "drop the hit with the path of the new entry" -
    the index is built from main, so a matching path there is someone else's entry with the same slug (add/add)."""
    r.branch()
    new = r.write("NEW", words("n"))
    fake = Fake(hits((new, 0.97)))
    try:
        rc, _, rows, _ = r.dedup(fake.url)
    finally:
        fake.close()
    assert (rc, rows) == (1, [f"semantic\t0.970\t{new}\tmain:{new}"]), (rc, rows)


# -- T5 / I3: the corpus of neighbouring trees -----------------------------------------


@lab
def test_t5_neighbour_own_entry_found_main_copies_not(r: Repo):
    """T5 / I3. Catches: copies of main entries from a neighbouring tree enter the corpus - a candidate
    `<wt>:.../X.md` duplicates `main:.../X.md`, and with many trees the shingle df > MAX_DF blinds the axis
    against main. The neighbour's OWN entry must still be found."""
    r.write("X", words("x"))
    r.commit("main: X")
    wt = r.worktree("wt-a", "main", "-b", "a")
    r.write("W", words("x"), root=wt)  # the neighbour filed its own retelling of X
    r.branch()
    new = r.write("NEW", words("x"))
    rc, status, rows, _ = r.dedup(dead_url())
    cands = sorted(row.split("\t")[3] for row in rows)
    assert rc == 1, (rc, status, rows)
    assert len(cands) == 2 and cands[1] == f"main:{BUGS}/X.md", cands
    assert cands[0].endswith(f"wt-a:{BUGS}/W.md"), cands
    assert all(row.split("\t")[2] == new for row in rows), rows
    assert "worktrees=1" in status, status


@lab
def test_i3_stale_version_of_main_entry_excluded_by_path(r: Repo):
    """I3, the half "path not in base". Catches: a blob-only filter - a tree cut from an old main holds the
    PREVIOUS version of X (the blob is not among the base blobs) and is passed off as the neighbour's "own" entry."""
    r.write("X", words("x"))
    r.commit("main: X v1")
    r.worktree("wt-old", "main", "--detach")
    r.write("X", words("x") + " " + words("tail", 5))
    r.commit("main: X v2")
    r.branch()
    r.write("NEW", words("x"))
    rc, status, rows, _ = r.dedup(dead_url())
    cands = [row.split("\t")[3] for row in rows]
    assert rc == 1 and cands == [f"main:{BUGS}/X.md"], (rc, status, cands)


@lab
def test_i3_renamed_copy_excluded_by_blob(r: Repo):
    """I3, the half "blob not in base". Catches: a path-only filter - a renamed byte-for-byte copy of a main
    entry in a neighbouring tree is passed off as the neighbour's "own" entry."""
    r.write("X", words("x"))
    r.commit("main: X")
    wt = r.worktree("wt-b", "main", "-b", "b")
    shutil.copy2(wt / BUGS / "X.md", wt / BUGS / "Y.md")
    r.branch()
    r.write("NEW", words("x"))
    rc, status, rows, _ = r.dedup(dead_url())
    cands = [row.split("\t")[3] for row in rows]
    assert rc == 1 and cands == [f"main:{BUGS}/X.md"], (rc, status, cands)


@lab
def test_prunable_tree_skipped(r: Repo):
    """Edge case 5. Catches: a removed (`prunable`) tree drops the axis to `unavailable` instead of a skip with a count."""
    r.branch()
    r.commit("feature: base")
    gone = r.worktree("wt-gone", "main", "-b", "g")
    shutil.rmtree(gone)
    r.write("NEW", words("n"))
    rc, status, rows, _ = r.dedup(dead_url())
    assert (rc, rows) == (3, []), (rc, status, rows)
    assert "lexical=ok worktrees=0 (skipped 1)" in status, status


# -- Lexical axis inside the branch and boundaries ---------------------------------------


@lab
def test_two_new_entries_pair_printed_once(r: Repo):
    """Edge case 7. Catches: a pair of two new entries of the branch is not judged (a "corpus only" filter)
    or is printed twice - A<->B and B<->A."""
    r.branch()
    a = r.write("NA", words("p"))
    b = r.write("NB", words("p"))
    rc, _, rows, _ = r.dedup(dead_url())
    assert rc == 1, rc
    assert pairs(rows) == [("lexical", a, f"branch:{b}")], rows


@lab
def test_file_with_two_matching_entries_one_row(r: Repo):
    """Catches: collapsing by the pair of paths (`seen`) was removed - a main file with two `- [` entries, both
    retelling the new one, would give two identical rows `NEW <-> main:X.md`. `find_pairs` judges entries while
    the candidate is printed per file; the pair of indexes is unique there, the pair of paths is not."""
    rel = r.write("X", words("x"))
    with open(r.root / rel, "a", encoding="utf-8") as f:
        f.write(entry("X2", words("x")))
    r.commit("main: X with two entries")
    r.branch()
    new = r.write("NEW", words("x"))
    rc, _, rows, _ = r.dedup(dead_url())
    assert rc == 1 and pairs(rows) == [("lexical", new, f"main:{BUGS}/X.md")], (rc, rows)


@lab
def test_add_add_same_path_is_lexical_candidate(r: Repo):
    """Edge case 3 (lexical). Catches: a pair is dropped by a path match without the axis prefix - main
    filed the same slug after the merge-base, and exactly this pair (a future merge conflict) would vanish."""
    r.branch()
    r.git("checkout", "-q", "main")
    r.write("SAME", words("s"))
    r.commit("main: SAME")
    r.git("checkout", "-q", "feature")
    new = r.write("SAME", words("s"))
    rc, _, rows, _ = r.dedup(dead_url())
    assert rc == 1 and rows == [f"lexical\t100%\t{new}\tmain:{new}"], (rc, rows)


@lab
def test_short_entry_not_judged_lexically(r: Repo):
    """Edge case 1. Catches: an entry shorter than MIN_SHINGLES is judged lexically - on short bodies the
    coverage is noisy (the same field template => 100%), and this is not an axis failure."""
    # The bodies are byte-equal (same slug, different files): were short ones judged, there would be a 100% pair.
    r.write("S", words("x", 3), name="X")
    r.commit("main: X")
    r.branch()
    r.write("S", words("x", 3), name="NEW")
    fake = Fake(hits())
    try:
        rc, status, rows, _ = r.dedup(fake.url)
    finally:
        fake.close()
    assert (rc, rows) == (0, []), (rc, status, rows)
    assert "lexical=ok" in status, status


# -- T7: usage ----------------------------------------------------------------------


@lab
def test_t7_bad_base_is_usage(r: Repo):
    """T7. Catches: an unresolvable `--base` goes to `git()` => SourceError => 3 "the instrument failed"
    instead of 2 "usage", and the network is touched before the arguments are checked."""
    r.branch()
    r.write("NEW", words("n"))
    fake = Fake()
    try:
        res = subprocess.run([sys.executable, "bin/lib/dedup.py", "--base", "no-such-ref"],
                             cwd=r.root, env={**r.env, "SOLO_KANBAN_MEMORY_URL": fake.url}, capture_output=True, text=True)
    finally:
        fake.close()
    assert res.returncode == 2, (res.returncode, res.stdout, res.stderr)
    assert fake.calls == [], fake.calls


@lab
def test_semantic_axis_disabled_without_url(r: Repo):
    """The semantic axis is optional: without SOLO_KANBAN_MEMORY_URL it is `skipped` and is NOT an
    error (exit 0 with no candidates), and the lexical axis still finds a retelling."""
    r.write("X", words("x"))
    r.commit("main: X")
    r.branch()
    r.write("NEW", words("n"))
    rc, status, rows, _ = r.dedup(None)
    assert (rc, rows) == (0, []), (rc, status, rows)
    assert "semantic=skipped" in status and "lexical=ok" in status, status
    new = r.write("NEW2", words("x"))
    rc, status, rows, _ = r.dedup(None)
    assert rc == 1 and pairs(rows)[0][:2] == ("lexical", new), (rc, status, rows)
    assert "semantic=skipped" in status, status


def main() -> int:
    failures = 0
    for name, fn in sorted(globals().items()):
        if not name.startswith("test_") or not callable(fn):
            continue
        try:
            fn()
            print(f"  ok   {name}")
        except AssertionError as exc:
            failures += 1
            print(f"  FAIL {name}: {exc}")
    print(f"\n{'FAIL' if failures else 'PASS'} - {failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
