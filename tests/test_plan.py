#!/usr/bin/env python3
"""Mutation checks of the file-per-entry catalog (`plan.py`).

The oracle compares the violation **code and path**, not only the exit code: for many mutations
exit 1 would also come from a neighbouring code, and the test would not go red if the rule
stopped working. So every mutation compares the FULL set of (path, code).

Two modes: on-disk — in-process, root in a temp dir OUTSIDE the repository; `--staged`,
`.gitignore` and exit codes — the CLI in a temporary git repository with copies of the scripts.

Run: python3 tests/test_plan.py   (or pytest)
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import resource
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "bin" / "lib"
sys.path.insert(0, str(LIB))

# Never depend on the developer's environment: planning dir is set explicitly everywhere.
for _k in [k for k in os.environ if k.startswith(("SOLO_KANBAN_", "CLAUDE_PLUGIN_OPTION_"))]:
    del os.environ[_k]
os.environ["SOLO_KANBAN_PLANNING_DIR"] = "docs/planning"
# In-process tests need a stable, empty git repository as REPO_ROOT (planning_entry reads it at
# import time), independent of the cwd the test is started from; fixtures live outside of it.
_HOME_REPO = tempfile.mkdtemp(prefix="sk-test-repo-")
subprocess.run(["git", "init", "-q", _HOME_REPO], check=True, capture_output=True)
os.environ["CLAUDE_PROJECT_DIR"] = _HOME_REPO

import planning_entry as pe  # noqa: E402
import plan  # noqa: E402

GRAPH = HERE / "testdata" / "plan" / "entries"
SCRIPTS = ("plan.py", "plan_epics.py", "planning_entry.py", "planning-source.sh", "sk_config.py")


def entry(slug: str, status: str = "open", **links: str) -> str:
    body = [f"- [P2][scripts][bug][S] {slug}", f"  Title: {slug}", "  Problem: p", "  Impact: i",
            "  Fix: f", "  Refs: r", f"  Status: {status}"]
    return "\n".join(body + [f"  {k}: {v}" for k, v in links.items()]) + "\n"


@contextlib.contextmanager
def cutover(*kinds: str, root: Path | None = None):
    """Cut-over in process: `CATALOG_KINDS` and the resolver glob change TOGETHER — as a real
    cut-over commit must do (otherwise `switch-mismatch`). `root` replaces `--catalog-root`."""
    orig_kinds, orig_res = pe.CATALOG_KINDS, pe._resolver

    def resolver(*args: str) -> str:
        if args == ("--catalog-root",) and root is not None:
            return f"{root}\n"
        out = orig_res(*args)
        if args == ("--layout",):
            # A kind outside `kinds` goes back to the monolith (pre-cut-over layout), a kind from
            # `kinds` is a catalog: without this "before cut-over" could not be modelled.
            rows = []
            for ln in out.splitlines():
                k, _, glob = ln.partition("\t")
                if k in kinds:
                    continue
                rows.append(f"{k}\t{k.upper()}.md" if glob.startswith("entries/") else ln)
            out = "\n".join(rows + [f"{k}\tentries/{k}/*.md" for k in kinds]) + "\n"
        return out

    pe.CATALOG_KINDS, pe._resolver = tuple(kinds), resolver
    try:
        yield
    finally:
        pe.CATALOG_KINDS, pe._resolver = orig_kinds, orig_res


def build(tmp: str, files: dict[str, str | bytes]) -> Path:
    root = Path(tmp) / "entries"
    root.mkdir()
    for rel, body in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(body if isinstance(body, bytes) else body.encode("utf-8"))
    return root


def found(root: Path, staged: bool = False) -> set[tuple[str, str]]:
    """Violations as {(path relative to the root, code)}."""
    out = set()
    for v in plan.load(root, staged).violations:
        path, _, rest = v.partition(": ")
        out.add((path.removeprefix(f"{root}/"), rest.split(" ", 1)[0]))
    return out


def run_main(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = plan.main(argv)
    return rc, out.getvalue(), err.getvalue()


BASE = {"bugs/A.md": entry("A"), "bugs/B.md": entry("B", Parent="A")}


# ── V-1…V-9: one mutation per rule ──────────────────────────────────────────


def test_base_catalog_is_clean():
    """Catches: the mutation base is itself dirty — then any mutation would go red for the wrong reason."""
    with tempfile.TemporaryDirectory() as tmp, cutover("bugs"):
        assert found(build(tmp, BASE)) == set()


def test_fresh_catalog_with_keep_files_is_clean():
    """Catches: a fresh project (only `<kind>/.gitkeep` and the root README) fails validate."""
    with tempfile.TemporaryDirectory() as tmp, cutover("bugs"):
        assert found(build(tmp, {"bugs/.gitkeep": "", "README.md": "# catalog\n"})) == set()


def test_deleted_kind_is_still_caught():
    """Catches: the keep-file carve-out hides a kind removed with `git rm -r`."""
    with tempfile.TemporaryDirectory() as tmp, cutover("bugs"):
        assert found(build(tmp, {"README.md": "# catalog\n"})) == {("bugs", "kind-missing")}


MUTATIONS: dict[str, tuple[dict[str, str | bytes], set[tuple[str, str]]]] = {
    # name: (addition/replacement to BASE, expected FULL set of violations)
    "V1 kind outside CATALOG_KINDS": ({"tech/X.md": entry("X")}, {("tech", "stray-dir")}),
    "V2 file in the root": ({"X.md": entry("X")}, {("X.md", "stray-file")}),
    "V2 extension .MD": ({"bugs/C.MD": entry("C")}, {("bugs/C.MD", "stray-file")}),
    "V2 subdirectory in a kind": ({"bugs/sub/C.md": entry("C")}, {("bugs/sub", "stray-file")}),
    "V3 empty file": ({"bugs/C.md": ""}, {("bugs/C.md", "entry-count")}),
    "V3 two entries": ({"bugs/C.md": entry("C") + entry("D")}, {("bugs/C.md", "entry-count")}),
    "V4 parse code as is": ({"bugs/C.md": entry("C").replace("  Fix: f\n", "")}, {("bugs/C.md", "field-missing")}),
    "V5 SLUG != file name": ({"bugs/C.md": entry("D")}, {("bugs/C.md", "slug-filename")}),
    "V6 duplicate SLUG": ({"bugs/C.md": entry("A")}, {("bugs/C.md", "slug-filename"), ("bugs/C.md", "slug-duplicate")}),
    "V7 separator without a space": ({"bugs/B.md": entry("B", Parent="A,A")}, {("bugs/B.md", "link-malformed")}),
    "V7 SLUG in backticks": ({"bugs/B.md": entry("B", Parent="`A`")}, {("bugs/B.md", "link-malformed")}),
    "V8 dangling link": ({"bugs/B.md": entry("B", BlockedBy="Z")}, {("bugs/B.md", "link-dangling")}),
    "V9 self link": ({"bugs/B.md": entry("B", DuplicateOf="B")}, {("bugs/B.md", "link-self")}),
}


def test_each_mutation_gives_its_own_code_and_path():
    """I-1. Catches: a rule stopped firing or the wrong one fired — the FULL set of (path, code)
    is compared, so a neighbouring violation with the same exit does not save the mutant."""
    bad = []
    for name, (patch, want) in MUTATIONS.items():
        with tempfile.TemporaryDirectory() as tmp, cutover("bugs"):
            got = found(build(tmp, {**BASE, **patch}))
        if got != want:
            bad.append(f"{name}: {got} != {want}")
    assert not bad, "\n".join(bad)


def test_symlink_is_violation_not_followed():
    """V-2. Catches: the walk followed a symlink — a twin entry would pass as a real one. A link to
    a directory distinguishes "not followed" (`L` is a file in the root) from "followed" (`L` is a kind directory)."""
    with tempfile.TemporaryDirectory() as tmp, cutover("bugs"):
        root = build(tmp, BASE)
        (root / "bugs" / "L.md").symlink_to(root / "bugs" / "A.md")
        (root / "L").symlink_to(root / "bugs", target_is_directory=True)
        assert found(root) == {("bugs/L.md", "stray-file"), ("L", "stray-file")}


def test_catalog_filled_before_cutover_is_stray():
    """Edge 2. Catches: with an empty CATALOG_KINDS the catalog could be filled before cut-over — a
    second source of truth for the registry."""
    with tempfile.TemporaryDirectory() as tmp, cutover():
        assert found(build(tmp, BASE)) == {("bugs", "stray-dir")}


def test_unreadable_file_is_verdict_not_given():
    """V-10. Catches: an unreadable file became a violation (1) or a skip (0) instead of
    "no verdict" (3)."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build(tmp, {**BASE, "bugs/C.md": b"\xff\xfe not utf-8"})
        with cutover("bugs", root=root):
            rc, _, err = run_main(["validate"])
        assert rc == 3 and "C.md" in err, (rc, err)


# ── A1 / A3: cut-over switches and a vanished registry ────────────────────────────


def test_kind_missing_when_catalog_kind_has_no_files():
    """A3. Catches: after cut-over, deleting the whole catalog passed as "no catalog — nothing to
    check", exit 0."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "entries"
        with cutover("bugs", root=root):
            rc, out, _ = run_main(["validate"])
            assert rc == 1 and "bugs: kind-missing" in out, (rc, out)
            root.mkdir()
            assert found(root) == {("bugs", "kind-missing")}


def test_absent_catalog_before_cutover_is_clean():
    """Edge 1. Catches: the A3 fix hit the pre-cut-over state — an absent catalog before cut-over became a violation."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "entries"
        with cutover(root=root):
            rc, out, err = run_main(["validate"])
            assert rc == 0 and out == "" and "nothing to check" in err, (rc, out, err)
            rc, _, err = run_main(["show", "A"])
            assert rc == 2 and "no entry A" in err, (rc, err)


def test_switches_flipped_one_at_a_time_are_mismatch():
    """A1. Catches: cut-over flipped one switch of two — either the registry is read from the
    monolith while the catalog is filled, or the whole catalog is stray."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build(tmp, BASE)
        with cutover():  # the resolver reads the monolith (pre-cut-over)
            pe.CATALOG_KINDS = ("bugs",)  # only the Python switch is flipped
            assert ("planning_entry.CATALOG_KINDS", "switch-mismatch") in found(root)
        with cutover("bugs"):
            pe.CATALOG_KINDS = ()  # only the resolver glob
            assert ("planning_entry.CATALOG_KINDS", "switch-mismatch") in found(root)
        # The scenario "catalog kind outside the canon" is modelled by substitution, not by relying
        # on the live MIGRATED_KINDS — otherwise the test goes red on every migration slice.
        orig_migrated, pe.MIGRATED_KINDS = pe.MIGRATED_KINDS, ("bugs",)
        try:
            with cutover("bugs", "backlog"):  # backlog ∉ MIGRATED_KINDS
                vs = plan.load(root, False).violations
        finally:
            pe.MIGRATED_KINDS = orig_migrated
        assert any("backlog is outside MIGRATED_KINDS" in v for v in vs), vs


def test_kind_sets_are_nested():
    """I-4. Catches: a kind included in the catalog without a field canon — parse would raise
    ValueError on every file, and the gate would give 3 instead of a verdict."""
    assert set(pe.CATALOG_KINDS) <= set(pe.MIGRATED_KINDS) <= set(pe.KIND_FIELDS)
    for k in pe.MIGRATED_KINDS:
        assert set(pe.LINK_KEYS) <= set(pe.KIND_FIELDS[k][1]), f"{k}: link fields are not registered"


def test_slug_rule_has_one_carrier():
    """F2. Catches: a second copy of the SLUG rule in plan.py — widening the header alphabet would
    give a false link-malformed on a link to a new entry."""
    # The header shape is per kind (`header_shape`); the slug rule must be in each.
    assert all(pe.SLUG_PATTERN in pe.header_shape(k).pattern for k in pe.KIND_SHAPE)
    assert pe.SLUG_PATTERN in plan.LINK_VALUE.pattern
    assert plan.LINK_VALUE.pattern.count("[A-Z0-9]") == 2 * pe.SLUG_PATTERN.count("[A-Z0-9]")


# ── Graph and query (testdata/plan fixture) ─────────────────────────────────────────


def query(*argv: str) -> tuple[int, object]:
    rc, out, _ = run_main([*argv, "--json"])
    return rc, (json.loads(out)["result"] if rc == 0 else out)


def test_graph_queries():
    """Catches: children/blockers/show do not answer from the links; blockers does not filter done;
    DuplicateOf on a closed entry became a violation (Edge 5); the JSON contract is broken."""
    with cutover("bugs", root=GRAPH):
        assert run_main(["validate"])[0] == 0
        rc, kids = query("children", "EPIC-1")
        assert rc == 0 and [r["slug"] for r in kids] == ["CHILD-A", "CHILD-B", "CHILD-C"], kids
        rc, blockers = query("blockers", "EPIC-1")
        assert rc == 0 and [r["slug"] for r in blockers] == ["DEP-OPEN"], blockers
        rc, out, _ = run_main(["show", "CHILD-A", "--json"])
        doc = json.loads(out)
        assert rc == 0 and doc["schemaVersion"] == 1 and doc["command"] == "show", doc
        assert doc["result"]["links"] == {"Parent": ["EPIC-1"], "BlockedBy": [], "DuplicateOf": []}, doc
        assert run_main(["show", "NOPE"])[0] == 2


def test_query_on_broken_catalog_refuses_whole():
    """I-3. Catches: a partial answer over a broken catalog — indistinguishable from a full one."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "entries"
        shutil.copytree(GRAPH, root)
        (root / "bugs" / "CHILD-C.md").write_text(entry("CHILD-C", Parent="GHOST"), encoding="utf-8")
        with cutover("bugs", root=root):
            rc, out, err = run_main(["children", "EPIC-1"])
        assert rc == 1 and out == "" and "catalog is not intact" in err, (rc, out, err)


def test_link_field_registration_is_load_bearing():
    """I-5. Catches: registering a field in KIND_FIELDS is "optional" — without it `Parent:` silently
    sticks to the previous field, and children goes empty without a single violation."""
    required, optional = pe.KIND_FIELDS["bugs"]
    pe.KIND_FIELDS["bugs"] = (required, tuple(k for k in optional if k != "Parent"))
    try:
        with cutover("bugs", root=GRAPH):
            rc, kids = query("children", "EPIC-1")
    finally:
        pe.KIND_FIELDS["bugs"] = (required, optional)
    assert rc == 0 and kids == [], "without registering Parent the link must vanish — otherwise the graph test proves nothing"


# ── Epics are catalog entries, the link goes through Parent only ───────────────────────


def epic(slug: str, **links: str) -> str:
    body = [f"- [Epic][Platform] {slug}", "  Title: t", "  Status: open",
            f"  Refs: `docs/planning/{slug}.md`", "  Review: r"]
    return "\n".join(body + [f"  {k}: {v}" for k, v in links.items()]) + "\n"


PROSE = "`EPIC-X.md` · epic [`EPIC-X.md`]"


def test_epic_link_prose_is_flagged_in_catalog_kinds():
    """Catches: an epic link in prose in `Refs` passes the gate again — a second link carrier
    next to `Parent`, and `children` silently undercounts the epic. Reverse side: the regex
    widened to any mention of an epic (false violations on live `Refs` prose)."""
    def refs(text: str, value: str) -> str:
        return text.replace("Refs: r", f"Refs: {value}").replace("Refs: `docs/planning/E.md`", f"Refs: {value}")

    base = {"bugs/A.md": entry("A"), "backlog/L.md": entry("L"), "epics/E.md": epic("E")}
    cases = {
        "bugs": ({"bugs/A.md": refs(entry("A"), PROSE)}, {("bugs/A.md", "epic-link-prose")}),
        "backlog": ({"backlog/L.md": refs(entry("L"), PROSE)}, {("backlog/L.md", "epic-link-prose")}),
        "epics": ({"epics/E.md": refs(epic("E"), PROSE)}, {("epics/E.md", "epic-link-prose")}),
        "Parent instead of prose": ({"bugs/A.md": entry("A", Parent="E")}, set()),
        "mention without a link": ({"bugs/A.md": refs(entry("A"), "see epic EPIC-X")}, set()),
        "link without the word epic": ({"bugs/A.md": refs(entry("A"), "[`EPIC-X.md`]")}, set()),
        "prose in another field": ({"bugs/A.md": entry("A").replace("Fix: f", f"Fix: {PROSE}")}, set()),
    }
    bad = []
    for name, (patch, want) in cases.items():
        with tempfile.TemporaryDirectory() as tmp, cutover("bugs", "backlog", "epics"):
            got = found(build(tmp, {**base, **patch}))
        if got != want:
            bad.append(f"{name}: {got} != {want}")
    assert not bad, "\n".join(bad)


def test_children_transitive_closes_over_parent_chain():
    """Catches: (a) `--transitive` does not go deeper than direct children — children of a slice
    entry drop out of the epic (the reachability rule does not write them a second `Parent`);
    (b) without the flag the answer became transitive — the old `children` contract is broken; (c) a
    cycle over `Parent` hangs the walk or returns the epic itself; (d) a diamond gives a duplicate."""
    files = {
        "epics/E.md": epic("E"),
        "backlog/SLICE.md": entry("SLICE", Parent="E"),
        "bugs/GRAND.md": entry("GRAND", Parent="SLICE"),
        "bugs/DIAMOND.md": entry("DIAMOND", Parent="E, SLICE"),
        "bugs/C1.md": entry("C1", Parent="C2"),
        "bugs/C2.md": entry("C2", Parent="C1, GRAND"),
        "bugs/OTHER.md": entry("OTHER"),
        "bugs/BACK.md": entry("BACK", Parent="GRAND"),
    }
    with tempfile.TemporaryDirectory() as tmp:
        root = build(tmp, files)
        with cutover("bugs", "backlog", "epics", root=root):
            assert run_main(["validate"])[0] == 0
            rc, direct = query("children", "E")
            rc_t, deep = query("children", "E", "--transitive")
            rc_c, cyc = query("children", "C1", "--transitive")
    assert rc == 0 and [r["slug"] for r in direct] == ["DIAMOND", "SLICE"], direct
    assert rc_t == 0 and [r["slug"] for r in deep] == ["BACK", "C1", "C2", "DIAMOND", "GRAND", "SLICE"], deep
    # Cycle C1 <-> C2: the walk is finite, the root itself is not in the answer.
    assert rc_c == 0 and [r["slug"] for r in cyc] == ["C2"], cyc


# ── Temporary git repository: --staged, .gitignore, exit codes ──────────────────


class Repo:
    """Copies of the scripts in a fresh repository: the plan.py REPO_ROOT is this repository."""

    def __init__(self, tmp: str):
        self.root = Path(tmp)
        # The stand writes bytecode in any environment: with an inherited PYTHONDONTWRITEBYTECODE
        # (Claude Code) a regression on `__pycache__/` in its `.gitignore` would sleep.
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("GIT_", "SOLO_KANBAN_", "CLAUDE_PLUGIN_OPTION_", "CLAUDE_PROJECT_DIR"))
                    and k not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX")}
        self.env["SOLO_KANBAN_PLANNING_DIR"] = "docs/planning"
        (self.root / "bin" / "lib").mkdir(parents=True)
        for name in SCRIPTS:
            shutil.copy2(LIB / name, self.root / "bin" / "lib" / name)
        (self.root / "docs" / "planning").mkdir(parents=True)
        (self.root / ".gitignore").write_text(".DS_Store\n__pycache__/\n", encoding="utf-8")
        # `backlog in CATALOG_KINDS` — without an entry the catalog gives `kind-missing`, and every
        # test would go red (or green) for the wrong reason. One entry — the post-cut-over tree.
        self.write("backlog/BL-SEED.md", entry("BL-SEED"))
        # `epics in CATALOG_KINDS` — same reason, an epic entry per the kind contract.
        self.write("epics/EP-SEED.md", "- [Epic][Platform] EP-SEED\n  Title: t\n  Status: open\n"
                   "  Refs: `docs/planning/EP-SEED.md`\n  Review: r\n")
        # `tech-debt in CATALOG_KINDS` — same reason.
        self.write("tech-debt/TD-SEED.md", entry("TD-SEED"))
        self.git("init", "-q")
        self.commit("init")

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=self.root,
                              env=self.env, capture_output=True, text=True, check=True).stdout

    def commit(self, msg: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-qm", msg, "--allow-empty")

    def write(self, rel: str, body: str) -> None:
        p = self.root / "docs" / "planning" / "entries" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")

    def plan(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "bin/lib/plan.py", *args], cwd=self.root,
                              env=self.env, capture_output=True, text=True)


def test_staged_judges_index_not_disk():
    """T-STAGED / I-2. Catches: `--staged` reads the disk — a commit of a broken index would pass
    with an intact working tree, and vice versa."""
    with tempfile.TemporaryDirectory() as tmp:
        r = Repo(tmp)
        r.write("bugs/A.md", entry("A"))
        r.write("bugs/B.md", entry("B", Parent="A"))
        r.commit("c1")
        r.git("rm", "-q", "--cached", "docs/planning/entries/bugs/A.md")  # disk intact, index broken
        res = r.plan("validate", "--staged")
        assert res.returncode == 1 and "bugs/B.md: link-dangling Parent: A" in res.stdout, res
        assert r.plan("validate").returncode == 0
        r.git("reset", "-q")
        r.write("bugs/A.md", "garbage\n")  # index intact, disk broken
        assert r.plan("validate", "--staged").returncode == 0
        assert r.plan("validate").returncode == 1


def test_staged_deleting_link_target_and_whole_kind():
    """Edge 3 + A3. Catches: deleting a link target in the same commit goes unseen; `git rm` of the
    whole registry passes green as "no catalog"."""
    with tempfile.TemporaryDirectory() as tmp:
        r = Repo(tmp)
        r.write("bugs/A.md", entry("A"))
        r.write("bugs/B.md", entry("B", Parent="A"))
        r.commit("c1")
        r.git("rm", "-q", "docs/planning/entries/bugs/A.md")
        res = r.plan("validate", "--staged")
        assert res.returncode == 1 and "B.md: link-dangling" in res.stdout, res
        r.git("rm", "-q", "docs/planning/entries/bugs/B.md")
        res = r.plan("validate", "--staged")
        assert res.returncode == 1 and "entries/bugs: kind-missing" in res.stdout, res
        # The same for the second catalog — `git rm` of the whole BACKLOG does not pass as "no catalog".
        r.git("rm", "-q", "docs/planning/entries/backlog/BL-SEED.md")
        res = r.plan("validate", "--staged")
        assert "entries/backlog: kind-missing" in res.stdout, res


def test_staged_conflict_stage_is_verdict_not_given():
    """Catches: a conflict stage in the index is judged as an ordinary path — a verdict on one of the sides."""
    with tempfile.TemporaryDirectory() as tmp:
        r = Repo(tmp)
        r.write("bugs/A.md", entry("A"))
        r.commit("c1")
        sha = r.git("rev-parse", ":docs/planning/entries/bugs/A.md").strip()
        subprocess.run(["git", "update-index", "--index-info"], cwd=r.root, env=r.env, check=True,
                       input=f"100644 {sha} 2\tdocs/planning/entries/bugs/C.md\n", text=True)
        res = r.plan("validate", "--staged")
        assert res.returncode == 3 and "conflict stage" in res.stderr, res


def test_disk_mode_skips_git_ignored_but_not_untracked():
    """A2. Catches: `.DS_Store` breaks post-merge and queries with a clean `git status`; and the
    reverse — the filter swallowed a non-ignored file that `git add -A` will commit."""
    with tempfile.TemporaryDirectory() as tmp:
        r = Repo(tmp)
        r.write("bugs/A.md", entry("A"))  # an empty catalog is kind-missing; one entry is needed
        r.write(".DS_Store", "")
        res = r.plan("validate")
        assert res.returncode == 0, res
        r.write("stray.md", "x\n")
        res = r.plan("validate")
        assert res.returncode == 1 and "entries/stray.md: stray-file" in res.stdout, res


def test_import_failure_is_exit_3():
    """F4. Catches: an import failure of planning_entry gives the interpreter's code 1 — a hook would print
    "integrity violated" instead of "no verdict"."""
    with tempfile.TemporaryDirectory() as tmp:
        r = Repo(tmp)
        with open(r.root / "bin" / "lib" / "planning_entry.py", "a", encoding="utf-8") as f:
            f.write("\ndef (\n")
        res = r.plan("validate", "--staged")
        assert res.returncode == 3 and "no verdict" in res.stderr, res


def test_staged_root_outside_repo_is_usage_error():
    """Catches: a root override outside the repository in `--staged` silently gave "nothing to check"."""
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as outside:
        r = Repo(tmp)
        r.env["SOLO_KANBAN_PLANNING_DIR"] = outside
        res = r.plan("validate", "--staged")
        assert res.returncode == 2 and "outside the repository" in res.stderr, res


def children_cpu() -> float:
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime


def test_perf_staged_1700_files():
    """T-PERF. Catches: the pre-commit gate became noticeably slow on a registry-sized catalog
    (threshold 2 s; the actual time is printed).

    Judges the CPU time of plan.py together with its `git` (RUSAGE_CHILDREN includes grandchildren the
    child waited for), not wall-clock: under load wall time varies several-fold on the same code,
    CPU hardly. The degradation the test exists for is work (a `git` process per file, a quadratic
    pass), and it grows CPU; waiting in the scheduler queue does not. What CPU does not see: a
    regression in I/O waits (sleep, network) — validate has no such path."""
    with tempfile.TemporaryDirectory() as tmp:
        r = Repo(tmp)
        for i in range(1700):
            r.write(f"bugs/PERF-{i}.md", entry(f"PERF-{i}"))
        r.git("add", "-A")
        c0, t0 = children_cpu(), time.monotonic()
        res = r.plan("validate", "--staged")
        cpu, took = children_cpu() - c0, time.monotonic() - t0
        print(f"     T-PERF: 1700 files, validate --staged CPU {cpu:.2f} s (wall {took:.2f} s)")
        assert res.returncode == 0 and "entries 1703" in res.stderr, res  # + BL-SEED, EP-SEED, TD-SEED
        assert cpu < 2.0, f"CPU {cpu:.2f} s (wall {took:.2f} s)"


# ── `plan.py list` — selection by kind x liveness x tags x text ──────────────


def tagged(slug: str, tags: str, status: str | None = "open", kind: str = "bugs") -> str:
    """An entry with the given header tags: bugs — full canon, backlog — without required fields."""
    if kind == "bugs":
        return entry(slug, status or "open").replace(f"- [P2][scripts][bug][S] {slug}", f"- {tags} {slug}")
    return "\n".join([f"- {tags} {slug}", f"  Title: {slug}"] + ([f"  Status: {status}"] if status else [])) + "\n"


LIST_CATALOG = {
    "bugs/A.md": tagged("A", "[P2][Drawing/Sub][bug][S]").replace("Problem: p", "Problem: ownership leak"),
    "bugs/B.md": tagged("B", "[P2][Drawing][bug][S]", "done"),
    "bugs/C.md": tagged("C", "[P1][Backend/Drawing][bug][S]"),
    "backlog/L.md": tagged("L", "[Medium][ML+Extra][main]", kind="backlog"),
    "backlog/M.md": tagged("M", "[Medium][ML][main]", None, kind="backlog"),  # no Status — live
    "backlog/N.md": tagged("N", "[Low][~1-2d, judgment][ML]", "withdrawn — duplicate", kind="backlog"),
}


def listing(*argv: str, files: dict[str, str | bytes] | None = None) -> tuple[int, str, str]:
    with tempfile.TemporaryDirectory() as tmp:
        root = build(tmp, files if files is not None else LIST_CATALOG)
        with cutover("bugs", "backlog", root=root):
            return run_main(["list", *argv])


def slugs(*argv: str) -> list[str]:
    rc, out, err = listing(*argv)
    assert rc == 0, (argv, rc, err)
    return [ln.split("\t", 1)[0] for ln in out.splitlines()]


def test_list_filters_compose_over_whole_catalog():
    """Catches: `--kind`/`--live`/`--dead` are silently ignored (the command would get the whole
    catalog instead of the queue), an entry without `Status` dropped out of the live ones (Edge 6),
    the row order is not `(kind, slug)` — reviews compare selections between runs line by line."""
    got = {argv: slugs(*argv) for argv in [(), ("--kind", "bugs"), ("--kind", "bugs", "--kind", "backlog"),
                                           ("--live",), ("--dead",), ("--kind", "bugs", "--live")]}
    assert got == {
        (): ["L", "M", "N", "A", "B", "C"],
        ("--kind", "bugs"): ["A", "B", "C"],
        ("--kind", "bugs", "--kind", "backlog"): ["L", "M", "N", "A", "B", "C"],
        ("--live",): ["L", "M", "A", "C"],
        ("--dead",): ["N", "B"],
        ("--kind", "bugs", "--live"): ["A", "C"],
    }, got


def test_list_tag_is_hierarchical_left_to_right():
    """Catches: a tag compared as a substring or a bare prefix — `--tag ML` pulls
    `[ML+Extra]` (the ML stream count is inflated), `--tag Draw` pulls `Drawing`;
    or compared strictly — `Drawing/Sub` drops out of the Drawing stream; `[Backend/Drawing]`
    is not in Drawing (hierarchy is left to right); several `--tag` are AND, not OR."""
    got = {argv: slugs(*argv) for argv in [
        ("--tag", "Drawing"), ("--tag", "Drawing/Sub"), ("--tag", "Draw"), ("--tag", "ML"),
        ("--tag", "ML+Extra"), ("--tag", "Drawing", "--tag", "P2"), ("--tag", "Drawing", "--tag", "P1")]}
    assert got == {
        ("--tag", "Drawing"): ["A", "B"],
        ("--tag", "Drawing/Sub"): ["A"],
        ("--tag", "Draw"): [],
        ("--tag", "ML"): ["M", "N"],
        ("--tag", "ML+Extra"): ["L"],
        ("--tag", "Drawing", "--tag", "P2"): ["A", "B"],
        ("--tag", "Drawing", "--tag", "P1"): [],
    }, got


def test_list_match_searches_whole_entry_text_case_sensitive():
    """Catches: `--match` judges only the header/Title (a selection by a key from `Problem` goes
    empty), case is folded silently (then the caller's `(?i)` is meaningless and parity with
    `rg -l` on three keys breaks)."""
    got = {argv: slugs(*argv) for argv in [("--match", "ownership"), ("--match", "OWNERSHIP"),
                                           ("--match", "(?i)OWNERSHIP"), ("--match", "^- \\[Medium\\]")]}
    assert got == {("--match", "ownership"): ["A"], ("--match", "OWNERSHIP"): [],
                   ("--match", "(?i)OWNERSHIP"): ["A"], ("--match", "^- \\[Medium\\]"): ["L", "M"]}, got


def test_list_tsv_row_keeps_bracket_tags_and_dash_status():
    """Catches: the tag column printed comma-separated — an estimate tag `[~1-2d, judgment]`
    would be cut by `cut -d,`; an empty status printed as an empty column (shifts `cut -f`); Title
    not cut to 90 — the `list` row falls apart in pipelines."""
    long_title = "T" * 120
    files = {**LIST_CATALOG, "bugs/D.md": tagged("D", "[P3][Ops][bug][S]").replace("Title: D", f"Title: {long_title}")}
    rc, out, err = listing(files=files)
    rows = {r.split("\t")[0]: r.split("\t") for r in out.splitlines()}
    assert rc == 0 and all(len(r) == 5 for r in rows.values()), (rc, out, err)
    assert rows["M"] == ["M", "backlog", "-", "[Medium][ML][main]", "M"], rows["M"]
    assert rows["N"][2:4] == ["withdrawn", "[Low][~1-2d, judgment][ML]"], rows["N"]
    assert rows["D"][4] == long_title[:90], len(rows["D"][4])


def test_list_empty_answer_on_whole_catalog_is_trusted_zero():
    """I3. Catches: an empty selection poses as a refusal (3/1) or writes to stderr — `wc -l` could
    not tell "the stream is empty" from "the instrument is broken"."""
    assert listing("--match", "NO-SUCH-TOKEN-XYZ") == (0, "", "")


def test_list_on_broken_catalog_refuses_without_rows():
    """I2, Edge 7. Catches: `list` over a non-intact catalog answers partially — without the
    integrity block factored into `load_whole` the answer is indistinguishable from a full one."""
    rc, out, err = listing(files={**LIST_CATALOG, "bugs/STRAY.txt": "x"})
    assert rc == 1 and out == "" and "catalog is not intact" in err, (rc, out, err)


def test_list_usage_errors_are_exit_2_with_reason():
    """Edge 1–3. Catches: a typo in kind gives an empty answer 0 (a trustworthy zero about a
    nonexistent stream), a broken regex gives a traceback 3, and `--live --dead` silently picks one flag."""
    rc, _, err = listing("--kind", "nonsense")
    assert rc == 2 and "nonsense" in err and "bugs" in err, (rc, err)
    rc, _, err = listing("--match", "(")
    assert rc == 2 and "does not compile" in err, (rc, err)
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            rc = listing("--live", "--dead")[0]
    except SystemExit as exc:
        rc = exc.code
    assert rc == 2, rc


def test_list_json_and_brief_carry_tags():
    """`brief()`. Catches: `list` JSON diverges from the show schema (`schemaVersion`,
    `command`), and `tags` did not reach `brief()` — a `show --json` consumer would see an entry
    without tags although `list` filters by them."""
    rc, out, err = listing("--kind", "bugs", "--live", "--json")
    doc = json.loads(out) if rc == 0 else {}
    assert rc == 0 and doc.get("schemaVersion") == 1 and doc.get("command") == "list", (rc, out, err)
    assert [(r["slug"], r.get("tags")) for r in doc["result"]] == [
        ("A", ["P2", "Drawing/Sub", "bug", "S"]), ("C", ["P1", "Backend/Drawing", "bug", "S"])], doc
    assert doc["result"][0]["path"].endswith("bugs/A.md"), doc["result"][0]
    with tempfile.TemporaryDirectory() as tmp:
        root = build(tmp, LIST_CATALOG)
        with cutover("bugs", "backlog", root=root):
            rc, shown = query("show", "N")
    assert rc == 0 and shown.get("tags") == ["Low", "~1-2d, judgment", "ML"], shown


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
    print(f"\n{'FAIL' if failures else 'PASS'} — {failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
