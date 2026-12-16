#!/usr/bin/env python3
"""Mutation check of the canonical entry form of the planning registries (`planning_entry.py`).

The point is not "the module parses the corpus" (that holds for a linter of both forms too),
but DISCRIMINATING power: every mutant of the shared corpus must yield ITS OWN violation code
on ITS OWN line. Checking only exit 1 is not enough: M1 has two violations, and if the module
started to accept a second label form, `field-missing` would vanish while the exit stays 1 -
a neighbouring code would give the same verdict and the test would not go red. The oracle
checks the cause.

Cases: I-1 (one form), I-2 (3 != 0), I-3 (Status tail), edge cases 4/5/7/8/9, M3/M4.

Run: python3 tests/test_planning_entry.py   (or pytest)
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "bin" / "lib"
sys.path.insert(0, str(LIB))

# The resolver must never see the developer's real planning dir.
os.environ["SOLO_KANBAN_PLANNING_DIR"] = tempfile.mkdtemp(prefix="sk-planning-")

import planning_entry as pe  # noqa: E402

SCRIPT = LIB / "planning_entry.py"
CORPUS = HERE / "testdata" / "planning_entry"
CANON = (CORPUS / "bugs_canonical.md").read_text(encoding="utf-8")


def codes(text: str) -> list[tuple[int, str, str]]:
    _, violations = pe.parse(text, "bugs")
    return sorted((v.line, v.code, v.key) for v in violations)


def fixture(name: str) -> str:
    return (CORPUS / f"{name}.md").read_text(encoding="utf-8")


def cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)


def run_main(argv: list[str]) -> tuple[int, str, str]:
    """main() in-process - to patch MIGRATED_KINDS / the resolver without editing the module."""
    out, err = io.StringIO(), io.StringIO()
    old = sys.argv
    sys.argv = ["planning_entry.py", *argv]
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = pe.main()
            except SystemExit as exc:
                rc = int(exc.code or 0)
    finally:
        sys.argv = old
    return rc, out.getvalue(), err.getvalue()


# -- Corpus and golden ----------------------------------------------------------------


def test_canonical_corpus_is_clean_and_matches_golden():
    """Catches: golden diverged from the module. A contract test of another reader checks
    against the golden, not against the module - a stale golden would turn I-4 into
    agreement with a falsehood."""
    entries, violations = pe.parse(CANON, "bugs")
    assert violations == [], f"the canonical corpus must be clean: {violations}"
    golden = json.loads((CORPUS / "bugs_canonical.golden.json").read_text(encoding="utf-8"))
    got = {e.slug: {"token": e.status_token, "pullable": e.pullable, "closed": e.closed} for e in entries}
    assert got == golden, f"golden is stale: {got} != {golden}"


def test_header_inside_html_comment_is_not_an_entry():
    """Edge 8. Catches: comment stripping is broken - a `- [` from a note would become an
    entry (and a form violation: it has no fields)."""
    entries, _ = pe.parse(CANON, "bugs")
    assert "COMMENTED-OUT-ENTRY" not in {e.slug for e in entries}
    assert "COMMENTED-OUT-ENTRY" in CANON, "the fixture lost the commented-out header - the case is empty"


def test_prose_bold_label_that_is_not_a_known_key_is_allowed():
    """Catches: the key-variant detector became greedy and cuts prose labels
    (`  - **NB ...**:` in FIXTURE-BLOCKED-ON-CEO) - the corpus would go red for no reason."""
    assert "**NB (a prose label" in CANON
    assert codes(CANON) == []


# -- Mutants: code and line, not only exit --------------------------------------------


def test_m1_bold_status_label_is_noncanonical_and_status_missing():
    """I-1 / M1 / M3. Catches: the module accepted a second label form. Then `field-missing`
    disappears (Status "found"), and the entry gets a status from a non-canon form - exactly
    the divergence the module was created against."""
    assert codes(fixture("m1_bold_label")) == [
        (21, "field-missing", "Status"),
        (28, "field-noncanonical", "Status"),
    ]
    entries, _ = pe.parse(fixture("m1_bold_label"), "bugs")
    rec = next(e for e in entries if e.slug == "FIXTURE-OPEN-TRIGGER-READY")
    assert rec.status_token == "" and not rec.pullable, "status read from a bold label - the second form was accepted"


def test_m2_missing_status_is_a_violation_not_open():
    """M2. Catches: a missing Status is treated as open (an executor's `statusIsOpen("")` rule).
    In canon it is a form violation - otherwise an entry without status would silently become pullable."""
    assert codes(fixture("m2_missing_status")) == [(12, "field-missing", "Status")]
    entries, _ = pe.parse(fixture("m2_missing_status"), "bugs")
    rec = next(e for e in entries if e.slug == "FIXTURE-OPEN-PLAIN")
    assert not rec.pullable


def test_duplicate_field_reported_at_second_occurrence():
    """Catches: a second `Refs` silently overwrites the first or passes. The line is that of the
    second occurrence: the author must see which of the two to remove."""
    assert codes(fixture("dup_field")) == [(19, "field-duplicate", "Refs")]


def test_nested_verify_is_noncanonical():
    """Catches: a nested `    Verify:` (the pre-migration form) is accepted again as a
    continuation of prose - the gate would let the old form through."""
    assert codes(fixture("nested_verify")) == [(16, "field-noncanonical", "Verify")]


def test_status_token_outside_enum():
    """Edge 5. Catches: an unknown token (`in-progress`) is accepted - readers would treat it
    differently (not open => not taken; not done => alive)."""
    assert codes(fixture("bad_token")) == [(39, "status-token-invalid", "Status")]


def test_noncanonical_header_is_reported_and_not_an_entry():
    """Catches: a header outside the resolver canon (`[Urgent]` in bugs) is swallowed as an
    entry or silently skipped together with its fields."""
    entries, _ = pe.parse(fixture("header_noncanonical"), "bugs")
    assert codes(fixture("header_noncanonical")) == [(41, "header-noncanonical", "")]
    assert "FIXTURE-DONE-BY-EXECUTOR" not in {e.slug for e in entries}


def test_status_on_indent_four_inside_prose_is_noncanonical():
    """Edge 7. Catches: `    Status:` inside the prose of another field is accepted as a
    continuation. A reader would find it first and take it for the entry status."""
    text = CANON.replace(
        "    Continuation of the field prose with indent 4.",
        "    Continuation of the field prose with indent 4.\n    Status: done",
    )
    assert codes(text) == [(16, "field-noncanonical", "Status")]


def test_status_token_first_word_rule():
    """Edge 4/5: the first alphabetic token, case-insensitive; an empty value and a bold
    wrapper are violations. Catches: a `== "open"` comparison against the whole string (then
    `open.` is not open) or acceptance of `**open**` as open."""
    def token(value: str) -> tuple[str, list[str]]:
        text = CANON.replace("  Status: open.\n", f"  Status: {value}\n".replace(":  \n", ":\n"), 1)
        entries, violations = pe.parse(text, "bugs")
        rec = next(e for e in entries if e.slug == "FIXTURE-OPEN-PLAIN")
        return rec.status_token, [v.code for v in violations]

    for value in ("open", "open.", "open,", "open (created 2026-09-21)", "Open. Pick up next"):
        assert token(value) == ("open", []), value
    for value in ("wip", "in-progress", "", "**open**", "opened"):
        tok, found = token(value)
        assert found == ["status-token-invalid"], f"{value!r}: {tok!r} {found}"


def test_status_tail_survives_in_entry_text():
    """I-3. Catches: the `Status` tail (the `Trigger:` marker and `Created`) is cut during
    parsing - a consumer takes the marker position from `entry.text` and would lose the
    gated entries."""
    entries, _ = pe.parse(CANON, "bugs")
    rec = next(e for e in entries if e.slug == "FIXTURE-OPEN-TRIGGER-READY")
    assert "Trigger:** ready" in rec.text and "Created 2026-09-21" in rec.text


def test_unknown_kind_is_value_error():
    """Catches: a kind without `KIND_FIELDS` is parsed "somehow" and gives a clean verdict.
    The sample is a deliberately non-existent kind."""
    try:
        pe.parse(CANON, "no-such-kind")
    except ValueError:
        return
    raise AssertionError("a kind without KIND_FIELDS was accepted")


# -- HTML comment stripping -----------------------------------------------------------


def test_strip_html_comments_keeps_line_numbers():
    """Catches: stripping collapses lines - `file:line` numbers in the gate output would lie."""
    text = "a\n<!-- x\ny\nz -->\nb\n"
    out = pe.strip_html_comments(text)
    assert out.split("\n")[4] == "b" and out.count("\n") == text.count("\n")


def test_backtick_quoted_comment_opener_is_not_a_comment():
    """Catches: a `<!--` in inline code opened a comment and cut the quotation
    `` `<!--`/`-->` `` out of the entry text. A real comment is still stripped."""
    text = "  Problem: grep sees `- [`, but not `<!--`/`-->`. Any line\n<!-- real\n-->\n"
    out = pe.strip_html_comments(text)
    assert "not `<!--`/`-->`. Any line" in out, out
    assert "real" not in out and out.count("\n") == text.count("\n")


# -- normalize ------------------------------------------------------------------------


OLD_FORM = """\
# BUGS

<!-- an example in a comment stays as is:
  - **Status**: open -->

## S2 - High

- [S2][Platform][main][~1h] OLD-FORM-ENTRY
  - **Title**: old form
  - **Problem**: prose.
    Verify: nested, there is no Verify field.
  - **Impact**: S2.
  - **Fix**: (1) x.
  - **Refs**: -
  - **Status**: open **Trigger:** ready.
"""


def test_normalize_produces_canon_and_is_idempotent():
    """Catches: the normalizer left the old form (the gate would go red right after a
    migration), touched comment text, or is not idempotent."""
    once = pe.normalize(OLD_FORM, "bugs", "t.md")
    assert codes(once) == [], codes(once)
    assert "  - **Status**: open -->" in once, "a line inside an HTML comment was changed"
    assert "  Verify: nested, there is no Verify field." in once
    assert "  Status: open **Trigger:** ready." in once
    assert pe.normalize(once, "bugs", "t.md") == once
    assert once.count("\n") == OLD_FORM.count("\n"), "the normalizer shifted lines"


def test_normalize_refuses_to_lift_verify_when_field_exists():
    """Catches: lifting a nested Verify when the field already exists - a duplicate `Verify`,
    i.e. the migration itself creates a violation the gate then rejects."""
    text = OLD_FORM.replace("  - **Refs**: -\n", "  - **Refs**: -\n  - **Verify**: already there.\n")
    try:
        pe.normalize(text, "bugs", "t.md")
    except pe.SourceError as exc:
        assert "t.md:11" in str(exc), exc
        return
    raise AssertionError("the normalizer lifted Verify over an existing field")


def test_normalize_writes_nothing_when_any_file_fails():
    """Catches: a normalizer stop on the second file leaves the first one rewritten - a
    half-migration that neither `check` nor a re-run undoes."""
    bad = OLD_FORM.replace("  - **Refs**: -\n", "  - **Refs**: -\n  - **Verify**: already there.\n")
    with tempfile.TemporaryDirectory() as tmp:
        first, second = Path(tmp, "a.md"), Path(tmp, "b.md")
        first.write_text(OLD_FORM, encoding="utf-8")
        second.write_text(bad, encoding="utf-8")
        orig = pe.sources
        pe.sources = lambda kind: [first, second]  # type: ignore[assignment]
        try:
            rc, _, err = run_main(["normalize", "bugs"])
        finally:
            pe.sources = orig
        assert rc == 3, err
        assert first.read_text(encoding="utf-8") == OLD_FORM, "the first file was rewritten before the stop"


# -- CLI: exit codes ------------------------------------------------------------------


def test_cli_help_works():
    """The CLI answers --help without arguments and without touching any planning dir."""
    res = cli("--help")
    assert res.returncode == 0 and "check" in res.stdout and "normalize" in res.stdout


def test_cli_exit_codes_distinguish_clean_violation_and_unread():
    """I-2 / M4. Catches: "0 entries in a non-empty file" gives 0 or 1. A channel failure must
    differ from both "clean" and "violations": pre-commit and post-merge decide by the code."""
    base = ["check", "--kind", "bugs", "--path"]
    assert cli(*base, str(CORPUS / "bugs_canonical.md")).returncode == 0
    res = cli(*base, str(CORPUS / "m1_bold_label.md"))
    assert res.returncode == 1 and "field-noncanonical Status" in res.stdout
    res = cli(*base, str(CORPUS / "empty_entries.md"))
    assert res.returncode == 3 and "source not read" in res.stderr


def test_cli_missing_file_is_unread_not_clean():
    """Catches: a non-existent path gives a traceback (exit 1 = "violations") or 0."""
    res = cli("check", "--kind", "bugs", "--path", "/nonexistent/BUGS.md")
    assert res.returncode == 3, res.stderr


def test_cli_usage_errors_are_two():
    """Catches: a usage error (no --kind with --path, unknown kind) passes itself off as a
    verdict on data - 0 or 1."""
    assert cli("check", "--path", str(CORPUS / "bugs_canonical.md")).returncode == 2
    assert cli("check", "no-such-kind").returncode == 2
    assert cli("list").returncode == 2


def test_list_json_reports_predicates():
    """Catches: `list --json` diverges from `parse` - the two predicates must reach the
    output, not only the token."""
    res = cli("list", "--kind", "bugs", "--path", str(CORPUS / "bugs_canonical.md"), "--json")
    assert res.returncode == 0, res.stderr
    rows = {r["slug"]: r for r in json.loads(res.stdout)}
    assert rows["FIXTURE-DONE-BY-EXECUTOR"]["closed"] is True
    assert rows["FIXTURE-DONE-BY-EXECUTOR"]["live"] is False, "live did not reach the output"
    assert rows["FIXTURE-BLOCKED-ON-CEO"]["live"] is True
    assert rows["FIXTURE-BLOCKED-ON-CEO"]["pullable"] is False
    assert rows["FIXTURE-OPEN-PLAIN"]["line"] == 12


def test_check_without_kinds_is_inert_when_nothing_migrated():
    """Catches: a gate without arguments judges corpora that are not migrated yet (I-8) - then
    hooks merged before a migration would block any planning commit."""
    orig_kinds, orig_sources = pe.MIGRATED_KINDS, pe.sources

    def boom(kind: str) -> list[Path]:
        raise AssertionError(f"source {kind} was read with MIGRATED_KINDS=()")

    pe.MIGRATED_KINDS, pe.sources = (), boom  # type: ignore[assignment]
    try:
        rc, _, _ = run_main(["check"])
    finally:
        pe.MIGRATED_KINDS, pe.sources = orig_kinds, orig_sources
    assert rc == 0


def test_resolver_failure_is_three():
    """Edge 9. Catches: a `planning-source.sh` failure is swallowed as "nothing to check" (0)."""
    orig = pe.RESOLVER
    pe.RESOLVER = Path("/nonexistent/planning-source.sh")
    pe.header_re.cache_clear()
    try:
        rc, _, err = run_main(["check", "--kind", "bugs", "--path", str(CORPUS / "bugs_canonical.md")])
    finally:
        pe.RESOLVER = orig
        pe.header_re.cache_clear()
    assert rc == 3 and "planning-source.sh" in err, (rc, err)


def test_staged_reads_index_blob_not_disk():
    """Catches: `--staged` judges the working tree. The pre-commit trigger is the staged set:
    an edit fixed on disk but not added to the index would otherwise pass into the commit."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        target = root / "BUGS.md"
        target.write_text(fixture("m1_bold_label"), encoding="utf-8")
        subprocess.run(["git", "-C", str(root), "add", "BUGS.md"], check=True)
        target.write_text(CANON, encoding="utf-8")  # the disk is clean, the index is not
        orig = pe.REPO_ROOT
        pe.REPO_ROOT = root.resolve()
        try:
            rc, out, _ = run_main(["check", "--staged", "--kind", "bugs", "--path", str(target)])
        finally:
            pe.REPO_ROOT = orig
        assert rc == 1 and "field-noncanonical Status" in out, (rc, out)


class StagedCatalog:
    """A temp repository with a catalog in the index; `sources` is replaced by its files (like the
    resolver glob). The `cat_file` counter is the number of `git cat-file` launches: a witness of
    the batch, not only of the output."""

    def __init__(self, tmp: str, files: dict[str, str]):
        self.root = Path(tmp).resolve()
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        self.paths = []
        for name, text in files.items():
            path = self.root / "entries" / "bugs" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            self.paths.append(path)
        subprocess.run(["git", "-C", str(self.root), "add", "-A"], check=True)
        self.cat_file = 0

    def __enter__(self) -> "StagedCatalog":
        self.saved = pe.REPO_ROOT, pe.sources, pe.subprocess.run
        real_run = pe.subprocess.run

        def counting_run(cmd, *a, **kw):  # type: ignore[no-untyped-def]
            if "cat-file" in cmd:
                self.cat_file += 1
            return real_run(cmd, *a, **kw)

        pe.REPO_ROOT, pe.sources = self.root, (lambda kind: list(self.paths))  # type: ignore[assignment]
        pe.subprocess.run = counting_run  # type: ignore[assignment]
        return self

    def __exit__(self, *exc: object) -> None:
        pe.REPO_ROOT, pe.sources, pe.subprocess.run = self.saved  # type: ignore[assignment]


def bug_entry(slug: str, status: str = "Status: open") -> str:
    return (f"- [S2][Platform][main][~1h] {slug}\n  Title: t\n  Problem: p\n  Impact: i\n"
            f"  Fix: f\n  Refs: -\n  {status}\n")


def test_staged_batch_judges_index_in_one_call():
    """Catches: (1) the batch reads the disk, not the index - an edit fixed only on disk would
    pass into a commit; (2) the batch diverged from per-file reading - the gate would judge
    differently; (3) a regression to `git show` per file - ~17 ms x 690 on every planning commit."""
    files = {"A.md": bug_entry("A"), "B.md": bug_entry("B", "- **Status**: open"), "C.md": bug_entry("C")}
    with tempfile.TemporaryDirectory() as tmp, StagedCatalog(tmp, files) as cat:
        (cat.root / "entries" / "bugs" / "B.md").write_text(bug_entry("B"), encoding="utf-8")  # the disk is clean
        rc, out, err = run_main(["check", "--staged", "bugs"])
        assert rc == 1 and "entries/bugs/B.md" in out and "field-noncanonical Status" in out, (rc, out, err)
        assert cat.cat_file == 1, f"git cat-file was launched {cat.cat_file} times for 3 files - the batch does not work"
        objs = [f":{pe.display(path)}" for path in cat.paths]
        per_file = {o: pe.read_blobs([o])[o] for o in objs}
        assert pe.read_blobs(objs) == per_file, "the batch and per-file reading returned different blobs"
        rc, out, err = run_main(["check", "bugs"])  # the disk: B is fixed - a control that the subject is distinguishable
        assert (rc, out) == (0, ""), (rc, out)


def test_staged_batch_missing_path_is_unread():
    """Edge 13. Catches: a path from the set that is not in the index (`git rm --cached`, the
    file stays on disk) is skipped by the batch - the gate would judge a subset and go green; or
    the refusal text differs from per-file reading (`<path>: not in the index`)."""
    with tempfile.TemporaryDirectory() as tmp, StagedCatalog(tmp, {"A.md": bug_entry("A"), "B.md": bug_entry("B")}) as cat:
        subprocess.run(["git", "-C", str(cat.root), "rm", "-q", "--cached", "entries/bugs/B.md"], check=True)
        rc, out, err = run_main(["check", "--staged", "bugs"])
        assert rc == 3 and "planning_entry: entries/bugs/B.md: not in the index" in err, (rc, out, err)


def test_read_blobs_truncated_answer_is_refused():
    """Edge 14. Catches: a truncated `cat-file` answer (git died midway) becomes a partial
    dictionary - the gate would judge a subset of the corpus and silently go green. The refusal
    must name the first unread object."""
    orig = pe.subprocess.run

    def fake(stdout: bytes):  # type: ignore[no-untyped-def]
        return lambda *a, **kw: subprocess.CompletedProcess(a[0], 128, stdout, b"fatal: boom")

    cases = {
        "no second header": (b"1111 blob 2\nab\n", ":x/A.md", ":x/B.md", "x/B.md: git cat-file answer truncated"),
        "body shorter than size": (b"1111 blob 9\nab", ":x/A.md", None, "x/A.md: git cat-file answer truncated at the blob body"),
    }
    try:
        for label, (stdout, first, second, want) in cases.items():
            pe.subprocess.run = fake(stdout)  # type: ignore[assignment]
            objs = [first] + ([second] if second else [])
            try:
                got = pe.read_blobs(objs)
            except pe.SourceError as exc:
                assert want in str(exc), (label, str(exc))
            else:
                raise AssertionError(f"{label}: a partial answer was accepted: {got}")
    finally:
        pe.subprocess.run = orig  # type: ignore[assignment]


def test_migrated_kinds_are_described():
    """Catches: a kind is in `MIGRATED_KINDS` without `KIND_FIELDS` - a consumer would get a
    ValueError and exit 1, indistinguishable from "threshold exceeded"; and without `KIND_SHAPE`
    `header_shape`/`Entry.live` would fail with KeyError already at parsing."""
    assert set(pe.MIGRATED_KINDS) <= set(pe.KIND_FIELDS)
    assert set(pe.KIND_FIELDS) <= set(pe.KIND_SHAPE), "a kind is described by fields but has no entry shape"


def test_tech_debt_is_always_a_catalog_kind():
    """Catches: tech-debt falls out of the migrated/catalog sets - the gate without arguments
    would stop judging the tech-debt catalog, and the switch invariant (catalog kinds are a
    subset of migrated kinds) would break."""
    assert "tech-debt" in pe.migrated_kinds() and "tech-debt" in pe.catalog_kinds()
    assert set(pe.catalog_kinds()) <= set(pe.migrated_kinds())


# -- kind `backlog` -------------------------------------------------------------------


BACKLOG_ENTRY = """\
- [P3][Platform][main] THREE-TAG-ENTRY
  Title: a request with three tags - backlog has a lane tag but no estimate
  Status: open
"""


def backlog_status(value: str | None, kind: str = "backlog") -> tuple[pe.Entry, list[str]]:
    """An entry with the given `Status` (None - without the field); a 4-tag header suits both kinds."""
    text = "- [P3][Platform][main][~1h] STATUS-PROBE\n  Title: token probe\n"
    if value is not None:
        text += f"  Status: {value}\n"
    entries, violations = pe.parse(text, kind)
    return entries[0], [v.code for v in violations if v.code != "field-missing"]


def test_kind_canon_three_tags_backlog_yes_bugs_no():
    """Catches: `min_tags` is common to all kinds again - either backlog headers with three
    tags would become `header-noncanonical`, or bugs would accept a header without an estimate."""
    entries, violations = pe.parse(BACKLOG_ENTRY, "backlog")
    assert violations == [] and [e.slug for e in entries] == ["THREE-TAG-ENTRY"], violations
    entries, violations = pe.parse(BACKLOG_ENTRY, "bugs")
    assert entries == [] and (1, "header-noncanonical") in [(v.line, v.code) for v in violations]


def test_kind_canon_backlog_token_vocabulary():
    """Catches: the backlog `Status` vocabulary is cut to the bugs enum (`tombstone`/`registry`
    requests would be violations) or widened to bugs - `tombstone` in bugs would pass the gate and
    a reader could not tell it from open. The vocabulary is the spec, not `KIND_SHAPE` itself:
    enumerating from the module constant would be a tautology."""
    for tok in ("open", "blocked", "deferred", "done", "tombstone", "withdrawn",
                "moved", "rejected", "closed", "registry"):
        assert backlog_status(f"{tok} 2026-10-02.")[1] == [], tok
    assert backlog_status("in-progress")[1] == ["status-token-invalid"], "the backlog vocabulary is open"
    assert backlog_status("tombstone", kind="bugs")[1] == ["status-token-invalid"]
    assert backlog_status("registry", kind="bugs")[1] == ["status-token-invalid"]


def test_kind_canon_live_predicate():
    """Catches: `live` computed as `not closed` (then `tombstone`/`moved` would surface in the
    owner inbox as alive) or as "has Status and it is open" (then `registry`, `blocked` and
    requests without Status would drop out of the inbox)."""
    for tok in ("done", "tombstone", "withdrawn", "moved", "rejected", "closed"):
        assert backlog_status(tok)[0].live is False, tok
    for tok in ("open", "blocked", "deferred", "registry"):
        assert backlog_status(tok)[0].live is True, tok
    rec, found = backlog_status(None)
    assert rec.live is True and found == [], "backlog without Status: alive and not a violation"
    # `closed` is a request to remove for a cleanup step, not "dead": a tombstone must not be removed.
    assert backlog_status("tombstone")[0].closed is False


def test_bugs_live_is_exactly_not_closed():
    """Catches: switching an inbox from `closed` to `live` shifted the liveness of bugs. The
    inbox used to judge bugs by `not closed`; on every entry of the canonical corpus it must be the same."""
    entries, _ = pe.parse(CANON, "bugs")
    assert entries and all(e.live == (not e.closed) for e in entries), \
        [(e.slug, e.live, e.closed) for e in entries]


HEADED = """\
- [P3][Platform][main] BEFORE-HEADING
  Title: an entry before a section
  Fix: the last field of the entry.
{hashes} Epic: Someone else's epic
Epic preamble - not a continuation of Fix.
  - **Status**: a preamble line in the old form

- [P3][Platform][main] AFTER-HEADING
  Title: an entry after a section
"""


def test_markdown_heading_closes_entry():
    """Catches: an entry closes only on `## ` - then `### Epic:` and the preamble stick to the
    last field of the previous entry. The mutation "only `## `" turns `###`/`####` red."""
    for hashes in ("##", "###", "####", "######"):
        entries, violations = pe.parse(HEADED.format(hashes=hashes), "backlog")
        rec = {e.slug: e for e in entries}
        before = rec["BEFORE-HEADING"]
        assert "Epic" not in before.text and "preamble" not in before.text, (hashes, before.text)
        assert before.fields["Fix"] == "the last field of the entry.", (hashes, before.fields)
        assert "AFTER-HEADING" in rec, hashes
        assert violations == [], (hashes, violations)


def test_normalize_does_not_touch_text_after_heading():
    """The same boundary for `normalize` as for `parse`. Catches: the normalizer treats the
    preamble lines after `### ` as fields of the previous entry and rewrites them, i.e. changes
    text outside entries."""
    text = HEADED.format(hashes="###").replace(
        "  Fix: the last field of the entry.\n", "  Fix: the last field of the entry.\n  - **Refs**: -\n")
    out = pe.normalize(text, "backlog", "t.md")
    assert "  Refs: -\n" in out, "a field inside the entry was not normalized"
    assert "  - **Status**: a preamble line in the old form" in out, "a line outside the entry was rewritten"


def test_bugs_parse_unchanged_by_heading_boundary():
    """Catches: a parser edit shifted the parse of a bugs catalog. A comparison with a frozen
    snapshot drifts with the corpus, so the oracle is the same module with the heading boundary
    rolled back to `## ` and the old header form, run over the fixture corpus."""
    files = [CORPUS / name for name in ("bugs_canonical.md", "m1_bold_label.md", "m2_missing_status.md",
                                        "dup_field.md", "nested_verify.md", "bad_token.md",
                                        "header_noncanonical.md")]
    old_shape = rf"^- (?:\[[^\]]+\]){{4,}} ({pe.SLUG_PATTERN})$"
    assert pe.header_shape("bugs").pattern == old_shape, "the bugs header shape was shifted"
    assert pe.KIND_SHAPE["bugs"].status_enum == {"open", "blocked", "deferred", "done"}

    def snap() -> list[object]:
        out: list[object] = []
        for f in files:
            entries, violations = pe.parse(f.read_text(encoding="utf-8"), "bugs")
            out.append([(e.slug, e.fields, e.status_token, e.text) for e in entries])
            out.append(violations)
        return out

    now = snap()
    orig = pe.HEADING
    pe.HEADING = re.compile(r"^## ")
    try:
        before = snap()
    finally:
        pe.HEADING = orig
    assert now == before, "the bugs parse depends on the new heading boundary"


def test_tech_debt_catalog_canon_rejects_foreign_header_and_status():
    """Catches: the tech-debt file is judged by the general tier canon - a header with the tag
    `[S2]` and `Status: fixed` (a token outside the vocabulary) would pass. The oracle is the
    violation CODE on the line."""
    foreign = "- [S2][A][main][~1h] X\n  Title: t\n"
    fixed = "- [P3][A][main][~1h] X\n  Title: t\n  Status: fixed (2026-10-01).\n"
    _, v1 = pe.parse(foreign, "tech-debt")
    assert (1, "header-noncanonical") in [(v.line, v.code) for v in v1], v1
    _, v2 = pe.parse(fixed, "tech-debt")
    assert [v.code for v in v2] == ["status-token-invalid"], v2
    good, v3 = pe.parse("- [P3][A][main][~1h] X\n  Title: t\n  Status: open\n", "tech-debt")
    assert v3 == [] and [e.slug for e in good] == ["X"], (good, v3)


# -- kind `epics` ---------------------------------------------------------------------


EPIC_ENTRY = """\
- [Epic][Platform] EP-PROBE
  Title: the epic goal
  Status: open
  Refs: `docs/planning/EP-PROBE.md`
  Review: the review question
"""


def test_epics_kind_required_fields_and_status_vocabulary():
    """Catches: an epic entry without `Review`/`Refs` passes the gate - an epic audit would lose
    the review question and a registry check the charter path; the epic `Status` vocabulary is
    widened to bugs (`done` would pass, and a root guard would not recognize a closure it judges by `closed`)."""
    entries, violations = pe.parse(EPIC_ENTRY, "epics")
    assert violations == [] and [e.slug for e in entries] == ["EP-PROBE"], violations
    for key in ("Title", "Status", "Refs", "Review"):
        text = "".join(ln for ln in EPIC_ENTRY.splitlines(keepends=True) if not ln.startswith(f"  {key}:"))
        assert ("field-missing", key) in [(v.code, v.key) for v in pe.parse(text, "epics")[1]], key
    _, done = pe.parse(EPIC_ENTRY.replace("Status: open", "Status: done"), "epics")
    assert [v.code for v in done] == ["status-token-invalid"], done
    closed, _ = pe.parse(EPIC_ENTRY.replace("Status: open", "Status: closed"), "epics")
    # Terminality is `live`, not `Entry.closed` (that one is a `done` request for a cleanup step).
    assert not closed[0].live, "closed must be terminal for an epic"
    assert entries[0].live
    # Cadence and links are optional but registered: otherwise `Next review` would stick to
    # `Review` as a continuation, and a cadence check would undercount the epic.
    extra = {"Last reviewed": "2026-10-21", "Next review": "2026-11-21", "Context": "c", "Note": "n", "Parent": "X"}
    rich, v = pe.parse(EPIC_ENTRY + "".join(f"  {k}: {val}\n" for k, val in extra.items()), "epics")
    got = {k: rich[0].fields.get(k, "").strip() for k in ("Review", *extra)}
    assert v == [] and got == {"Review": "the review question", **extra}, (v, rich[0].fields)


def test_epics_header_requires_epic_tag_and_stream():
    """Catches: an epic header without a stream tag (`[Epic] X`) or with a priority tag instead
    of `[Epic]` - a bugs entry put into `entries/epics/` would pass for an epic."""
    for header in ("- [Epic] EP-PROBE", "- [P2][Platform] EP-PROBE"):
        entries, violations = pe.parse(EPIC_ENTRY.replace("- [Epic][Platform] EP-PROBE", header), "epics")
        assert entries == [] and (1, "header-noncanonical") in [(v.line, v.code) for v in violations], header


# -- Header tags and fields in `list --json` ------------------------------------------


def test_entry_tags_are_header_brackets_in_order():
    """Catches: tags are collected over the whole entry text - `[brackets]` in Title would become
    a tag; an estimate tag with a comma is split in two; the tag order is lost - a positional
    reader would read the wrong column."""
    text = EPIC_ENTRY.replace("- [Epic][Platform] EP-PROBE", "- [Epic][Drawing/Art][~1-2d, judgment] EP-PROBE") \
                     .replace("Title: the epic goal", "Title: the goal [not a tag] of the epic")
    entries, violations = pe.parse(text, "epics")
    assert violations == [] and len(entries) == 1, violations
    assert entries[0].tags == ["Epic", "Drawing/Art", "~1-2d, judgment"], entries[0].tags


def test_list_json_fields_carry_whole_values():
    """Catches: `fields` is missing from the JSON row or a value is cut to its first line - a
    registry check would lose the charter path from a `Refs` continuation line; the TSV form of
    `list` does not change (it is read line by line)."""
    text = EPIC_ENTRY.replace("  Refs: `docs/planning/EP-PROBE.md`\n",
                              "  Refs: intro\n    `docs/planning/EP-PROBE.md` - charter\n")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "EP-PROBE.md"
        path.write_text(text, encoding="utf-8")
        res = cli("list", "--kind", "epics", "--path", str(path), "--json")
        tsv = cli("list", "--kind", "epics", "--path", str(path))
    assert res.returncode == 0, res.stderr
    fields = json.loads(res.stdout)[0].get("fields")
    assert fields == {"Title": "the epic goal", "Status": "open", "Review": "the review question",
                      "Refs": "intro\n    `docs/planning/EP-PROBE.md` - charter"}, fields
    assert tsv.returncode == 0 and tsv.stdout.rstrip("\n").split("\t")[1:] == ["open", "EP-PROBE"], tsv.stdout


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
