#!/usr/bin/env python3
"""Regression for closure_decl.py - the "is this slug closed" rule and the two `closes:` declaration gates.

The oracle of the rule is the shared corpus `tests/testdata/closure_decl/` (the golden was
derived by hand from the spec): a divergence of any runtime implementing the rule turns its
test red. The gates (`check --staged`, `check --range`) run on throwaway git repositories:
they judge the index and the revision tree, the working directory is not their input.

The oracle compares the violation CODE (`decl-missing`, `decl-slug-still-open` ...), not only
the exit code - otherwise any refusal with the same code would pass for the intended scenario.

Run:
    python3 tests/test_closure_decl.py [-v]
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "bin" / "lib"
SCRIPT = LIB / "closure_decl.py"
CORPUS = HERE / "testdata" / "closure_decl" / "corpus.md"
GOLDEN = HERE / "testdata" / "closure_decl" / "corpus.golden.json"

sys.path.insert(0, str(LIB))
import closure_decl as cd  # noqa: E402

CUT = "2026-10-02"
_DROP_PREFIX = ("GIT_", "SOLO_KANBAN_", "CLAUDE_PLUGIN_OPTION_", "CLAUDE_PROJECT_DIR")


def env(extra=None):
    e = {k: v for k, v in os.environ.items() if not k.startswith(_DROP_PREFIX)}
    e.update({"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
              "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
              "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
              "SOLO_KANBAN_PLANNING_DIR": "docs/planning"})
    e.update(extra or {})
    return e


def cli(*args, cwd=None, extra_env=None):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                          cwd=cwd, env=env(extra_env))


class ClosedInLineTest(unittest.TestCase):
    """The one-line rule, by the spec invariants. Each case is named after the class of false
    closure / non-closure that it catches."""

    def test_declared_closes_exactly_declared(self):
        # I-1: the bold subject on a line with a declaration is not closed - the declaration is authoritative.
        ln = "- 2026-10-03 — closes: `A-ONE`, `b-two` — (X) **OTHER-SUBJECT** — t"
        self.assertEqual(cd.closed_in_line(ln), {"A-ONE", "B-TWO"})

    def test_dash_closes_nothing(self):
        # I-2: `closes: —` does not close even the bold header of the line.
        self.assertEqual(cd.closed_in_line("- 2026-10-03 — closes: — — (X) **A-ONE** slice"), set())

    def test_legacy_first_bold_only(self):
        # I-3: legacy - only the first slug-bold; the second bold (a cross-ref) is not closed.
        ln = "- 2026-05-25 — (X) **A-ONE** — the paired **B-TWO** is deferred"
        self.assertEqual(cd.closed_in_line(ln), {"A-ONE"})

    def test_legacy_skips_non_slug_bold(self):
        # Class (3) of cleanup step 1: `**S2**`/`**maintenance**` before the slug is not a slug.
        ln = "- 2026-10-01 — (X / **maintenance** — BUGS **S2** `A-ONE`) **A-ONE** — t"
        self.assertEqual(cd.closed_in_line(ln), {"A-ONE"})

    def test_legacy_backticks_not_read(self):
        # Legacy does not guess the subject from backticks (about 14% false positives).
        self.assertEqual(cd.closed_in_line("- 2026-09-01 — (X — `A-ONE`) Header — t"), set())

    def test_withdrawn_closes_nothing_both_forms(self):
        # I-4: withdrawn/reopened/PHANTOM-CLOSURE - both legacy and with a declaration.
        for ln in ("- 2026-05-18 — (X) **A-ONE** ❌ _withdrawn 2026-05-18_",
                   "- 2026-05-30 — (X) **A-ONE** ❌ PHANTOM-CLOSURE — reopened 2026-05-30",
                   "- 2026-10-03 — closes: `A-ONE` — (X) ❌ _withdrawn 2026-10-04_"):
            self.assertEqual(cd.closed_in_line(ln), set(), ln)

    def test_malformed_declaration_closes_nothing(self):
        # I-8: a declaration in position but not in the form closes nothing, the bold is not read
        # (a fallback to legacy would turn a typo into the closure of the bold subject).
        for ln in ("- 2026-10-03 — closes: `A-ONE`, — — (X) **A-ONE** t",   # dash-mixed
                   "- 2026-10-03 — closes: A-ONE — (X) **A-ONE** t",          # no backticks
                   "- 2026-10-03 — closes: `NOHYPHEN` — (X) **A-ONE** t",     # not a slug
                   "- 2026-10-03 — closes: `A-ONE`,`B-TWO` — (X) t"):         # no space
            self.assertEqual(cd.closed_in_line(ln), set(), ln)

    def test_closes_in_prose_is_not_declaration(self):
        # Edge 3: `closes:` not in position - a quotation of the format, the line is legacy.
        ln = "- 2026-10-03 — (X) **A-ONE** — the template is now `closes: `B-TWO`` in the line"
        self.assertEqual(cd.closed_in_line(ln), {"A-ONE"})

    def test_non_canonical_is_none(self):
        self.assertIsNone(cd.closed_in_line("- **A-ONE** completed"))
        self.assertIsNone(cd.closed_in_line("## 2026-10"))

    def test_unicode_digits_not_a_date(self):
        # I-6: `\\d` in `re` matches Unicode digits, RE2 does not; the rule must hold [0-9].
        self.assertIsNone(cd.closed_in_line("- ２０２６-10-03 — closes: `A-ONE` — t"))


class FormViolationTest(unittest.TestCase):
    def test_codes(self):
        cases = {
            "- 2026-10-03 — (X) **A-ONE** — t": "decl-missing",
            "- 2026-10-03 — closes: A-ONE — (X) t": "decl-malformed",
            "- 2026-10-03 — closes: `A-ONE`, — — (X) t": "decl-dash-mixed",
            "- 2026-10-03 — closes: —, `A-ONE` — (X) t": "decl-dash-mixed",
            "- 2026-10-03 — closes: `A-ONE`, `B-TWO` — (X) t": None,
            "- 2026-10-03 — closes: — — (X) t": None,
            "- 2026-10-02 — (X) t": "decl-missing",  # the boundary is inclusive: date == CUTOVER is judged
            # An ASCII hyphen after the date used to be "not canonical" => None => the commit
            # passed while the merge refused. Hyphen and en dash are a form violation, not "nothing to judge".
            "- 2026-10-08 - closes: `A-ONE` - (X) t": "decl-sep-not-em-dash",
            "- 2026-10-08 – closes: `A-ONE` – (X) t": "decl-sep-not-em-dash",
            "- 2026-10-08 closes: `A-ONE` — (X) t": "decl-sep-not-em-dash",
        }
        for ln, want in cases.items():
            self.assertEqual(cd.form_violation(ln, CUT), want, ln)

    def test_history_before_cutover_silent(self):
        # I-7: history without a declaration is legal, including a withdrawn annotation of an old line.
        self.assertIsNone(cd.form_violation("- 2026-10-01 — (X) **A-ONE** — t", CUT))
        self.assertIsNone(cd.form_violation("- 2026-05-18 — (X) **A-ONE** ❌ _withdrawn_", CUT))
        self.assertIsNone(cd.form_violation("- 2026-05-18 - (X) **A-ONE** — t", CUT))

    def test_non_canonical_silent(self):
        self.assertIsNone(cd.form_violation("## 2026-10", CUT))
        self.assertIsNone(cd.form_violation("a note closes: something", CUT))


class CorpusTest(unittest.TestCase):
    def test_closed_on_corpus_matches_golden(self):
        # I-6 / M1-M5: the CLI on the shared corpus = golden.
        res = cli("closed", "--corpus", str(CORPUS))
        self.assertEqual(res.returncode, 0, res.stderr)
        golden = set(json.loads(GOLDEN.read_text(encoding="utf-8"))["closed"])
        self.assertTrue(golden, "golden is empty - the comparison is vacuous")
        self.assertEqual(set(res.stdout.split()), golden)

    def test_missing_corpus_is_code_3(self):
        res = cli("closed", "--corpus", "/nonexistent/corpus.md")
        self.assertEqual(res.returncode, 3)


class ClosedWindowCodesTest(unittest.TestCase):
    """I-5: a window failure != "not closed". Code 1 (trusted zero) and 3 (untrusted) must be
    told apart - an orphan gate reads 1 as "nothing closed"."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="cdwin."))
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def run_window(self):
        return cli("closed", extra_env={"SOLO_KANBAN_PLANNING_DIR": str(self.dir)})

    def test_empty_window_is_3(self):
        self.assertEqual(self.run_window().returncode, 3)

    def test_window_without_canonical_lines_is_3(self):
        (self.dir / "DONE.md").write_text("# DONE\n", encoding="utf-8")
        self.assertEqual(self.run_window().returncode, 3)

    def test_healthy_window_without_closures_is_1(self):
        (self.dir / "DONE.md").write_text("# DONE\n- 2026-10-03 — closes: — — (X) t\n", encoding="utf-8")
        res = self.run_window()
        self.assertEqual(res.returncode, 1, res.stderr)
        self.assertEqual(res.stdout, "")

    def test_window_reads_archive(self):
        (self.dir / "archive").mkdir()
        (self.dir / "DONE.md").write_text("# DONE\n- 2026-10-03 — closes: — — (X) t\n", encoding="utf-8")
        (self.dir / "archive" / "DONE-2026-08.md").write_text(
            "- 2026-08-20 — (X) **A-ONE** — t\n", encoding="utf-8")
        res = self.run_window()
        self.assertEqual((res.returncode, res.stdout.split()), (0, ["A-ONE"]))

    def test_crash_is_3_not_1(self):
        # An uncaught Python exception exits with code 1 = "0 closures": an orphan gate would
        # read a crash as a trusted zero. Broken UTF-8 is a ValueError, not an OSError.
        (self.dir / "DONE.md").write_bytes("- 2026-10-03 — (X) **A-ONE** t\n".encode() + b"\xff\xfe\n")
        self.assertEqual(self.run_window().returncode, 3)


class RepoFixture(unittest.TestCase):
    """A throwaway repository with the docs/planning/ layout and a base commit."""

    def setUp(self):
        self.repo = Path(tempfile.mkdtemp(prefix="cdrepo."))
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)
        self.git("init", "-q", "-b", "main")
        self.write("docs/planning/DONE.md", "# DONE\n\n- 2026-09-01 — (X) **OLD-ONE** — t\n")
        self.write("docs/planning/entries/bugs/KEEP-OPEN.md",
                   "- [S3][Platform][main] KEEP-OPEN - alive\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")

    def git(self, *args):
        res = subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, text=True, env=env())
        if res.returncode != 0:
            raise RuntimeError(f"git {args} → {res.returncode}: {res.stderr}")
        return res.stdout

    def write(self, rel, text):
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def append_done(self, line, rel="docs/planning/DONE.md"):
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    def check(self, *args):
        return cli("check", *args, "--cutover", CUT, "--repo", str(self.repo))


class CheckStagedTest(RepoFixture):
    def test_new_line_without_declaration_blocked(self):
        # The writer forgot `closes:` after the cut-over - the commit stops with a violation code.
        self.append_done("- 2026-10-03 — (X) **NEW-ONE** — t")
        self.git("add", "-A")
        res = self.check("--staged")
        self.assertEqual(res.returncode, 1)
        self.assertIn("decl-missing", res.stdout)

    def test_new_line_with_declaration_passes(self):
        self.append_done("- 2026-10-03 — closes: `NEW-ONE` — (X) **NEW-ONE** — t")
        self.git("add", "-A")
        res = self.check("--staged")
        self.assertEqual((res.returncode, res.stdout), (0, ""))

    def test_ascii_hyphen_separator_blocked(self):
        # An ASCII hyphen instead of ` — `. The refusal must happen here, at the commit, not in
        # the merge pre-flight - otherwise finalize counts the closure as done.
        self.append_done("- 2026-10-08 - closes: `NEW-ONE` - (X) t")
        self.git("add", "-A")
        res = self.check("--staged")
        self.assertEqual(res.returncode, 1)
        self.assertIn("decl-sep-not-em-dash", res.stdout)

    def test_dash_mixed_named(self):
        self.append_done("- 2026-10-03 — closes: `NEW-ONE`, — — (X) t")
        self.git("add", "-A")
        self.assertIn("decl-dash-mixed", self.check("--staged").stdout)

    def test_history_edit_silent(self):
        # I-7: a withdrawn annotation of an old line = an added line dated < CUTOVER.
        done = self.repo / "docs/planning/DONE.md"
        done.write_text(done.read_text(encoding="utf-8").replace(
            "**OLD-ONE** — t", "**OLD-ONE** ❌ _withdrawn 2026-10-03_ — t"), encoding="utf-8")
        self.git("add", "-A")
        self.assertEqual(self.check("--staged").returncode, 0)

    def test_archive_rotation_not_judged(self):
        # A rotation moves lines of parallel branches into archive/ - that is not authorship.
        self.append_done("- 2026-10-03 — (X) **NEW-ONE** — t", rel="docs/planning/archive/DONE-2026-10.md")
        self.git("add", "-A")
        self.assertEqual(self.check("--staged").returncode, 0)

    def test_unstaged_line_not_judged(self):
        # The index is judged: an unstaged line in the working tree does not block the commit.
        self.write("docs/planning/NOTE.md", "x\n")
        self.git("add", "docs/planning/NOTE.md")
        self.append_done("- 2026-10-03 — (X) **NEW-ONE** — t")
        self.assertEqual(self.check("--staged").returncode, 0)

    def test_merge_in_progress_silent(self):
        # Silent during a merge: lines of someone else's branch are not authorship of the commit.
        gd = Path(self.git("rev-parse", "--absolute-git-dir").strip())
        (gd / "MERGE_HEAD").write_text(self.git("rev-parse", "HEAD"), encoding="utf-8")
        self.append_done("- 2026-10-03 — (X) **NEW-ONE** — t")
        self.git("add", "-A")
        self.assertEqual(self.check("--staged").returncode, 0)


class CheckRangeTest(RepoFixture):
    def setUp(self):
        super().setUp()
        self.git("checkout", "-q", "-b", "feature/x")

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "c")

    def test_declared_slug_still_open_blocks(self):
        # Edge 8: declared closed, but the inventory entry was not deleted.
        self.append_done("- 2026-10-03 — closes: `keep-open` — (X) t")
        self.commit()
        res = self.check("--range", "main...HEAD")
        self.assertEqual(res.returncode, 1)
        self.assertIn("decl-slug-still-open KEEP-OPEN docs/planning/entries/bugs/KEEP-OPEN.md", res.stdout)

    def test_declared_slug_removed_passes(self):
        self.append_done("- 2026-10-03 — closes: `KEEP-OPEN` — (X) t")
        (self.repo / "docs/planning/entries/bugs/KEEP-OPEN.md").unlink()
        self.write("docs/planning/entries/bugs/OTHER-BUG.md", "- [S3][P][main] OTHER-BUG — t\n")
        self.commit()
        res = self.check("--range", "main...HEAD")
        self.assertEqual((res.returncode, res.stdout), (0, ""), res.stderr)

    def test_backlog_three_brackets_seen_as_open(self):
        # BACKLOG entries with THREE brackets: a 4-bracket rule is blind to them and the gate
        # would let the closure of a live entry through. An entry lives as a catalog file; this
        # catches an inventory that still looks for it in a monolith and silently loses all
        # open BACKLOG entries (`decl-slug-still-open` goes quiet).
        self.write("docs/planning/entries/backlog/BL-ENTRY.md",
                   "- [High][Platform/Storage][main] BL-ENTRY — t\n  Status: open\n")
        self.append_done("- 2026-10-03 — closes: `BL-ENTRY` — (X) t")
        self.commit()
        res = self.check("--range", "main...HEAD")
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("decl-slug-still-open BL-ENTRY docs/planning/entries/backlog/BL-ENTRY.md", res.stdout)

    def test_tech_debt_and_section_entries_seen_as_open(self):
        # tech-debt is a file-per-entry catalog: a bullet header and a legacy `### SLUG` section
        # header are both seen as open.
        self.write("docs/planning/entries/tech-debt/TD-ENTRY.md",
                   "- [P3][Backend][main][~1h] TD-ENTRY\n  Title: t\n  Status: open\n")
        self.write("docs/planning/entries/tech-debt/SEC-ENTRY.md", "### SEC-ENTRY\n\nbody\n")
        self.append_done("- 2026-10-03 — closes: `TD-ENTRY`, `SEC-ENTRY` — (X) t")
        self.commit()
        out = self.check("--range", "main...HEAD").stdout
        self.assertIn("decl-slug-still-open SEC-ENTRY", out)
        self.assertIn("decl-slug-still-open TD-ENTRY", out)

    def test_inventory_read_at_head_not_worktree(self):
        # What goes into the merge is judged: deleting the entry in the working tree without a commit does not help.
        self.append_done("- 2026-10-03 — closes: `KEEP-OPEN` — (X) t")
        self.commit()
        (self.repo / "docs/planning/entries/bugs/KEEP-OPEN.md").unlink()
        self.assertEqual(self.check("--range", "main...HEAD").returncode, 1)

    def test_dash_declaration_skips_inventory(self):
        # A partial closure (`closes: —`) legally leaves the inventory entry.
        self.append_done("- 2026-10-03 — closes: — — (X) **KEEP-OPEN** slice S1")
        self.commit()
        self.assertEqual(self.check("--range", "main...HEAD").returncode, 0)

    def test_form_also_judged(self):
        self.append_done("- 2026-10-03 — (X) **NEW-ONE** — t")
        self.commit()
        res = self.check("--range", "main...HEAD")
        self.assertEqual(res.returncode, 1)
        self.assertIn("decl-missing", res.stdout)

    def test_require_closure_without_done_diff(self):
        # Witness of the merge pre-flight: a branch without a closure line.
        self.write("x.txt", "x\n")
        self.commit()
        res = self.check("--range", "main...HEAD", "--require-closure")
        self.assertEqual(res.returncode, 1)
        self.assertIn("closure-missing", res.stdout)

    def test_require_closure_hyphen_line_names_both(self):
        # A line with a hyphen does not count as a record, and the refusal names the reason - not
        # only "no record" as a plain grep would.
        self.append_done("- 2026-10-08 - closes: — - (X) t")
        self.commit()
        out = self.check("--range", "main...HEAD", "--require-closure").stdout
        self.assertIn("closure-missing", out)
        self.assertIn("decl-sep-not-em-dash", out)

    def test_require_closure_canonical_passes(self):
        self.append_done("- 2026-10-08 — closes: — — (X) t")
        self.commit()
        res = self.check("--range", "main...HEAD", "--require-closure")
        self.assertEqual((res.returncode, res.stdout), (0, ""), res.stderr)

    def test_require_closure_with_staged_is_usage(self):
        self.assertEqual(self.check("--staged", "--require-closure").returncode, 2)

    def test_pre_cutover_declaration_not_checked_against_inventory(self):
        # I-7 for consistency: a line before the cut-over is not judged at all.
        self.append_done("- 2026-10-01 — closes: `KEEP-OPEN` — (X) t")
        self.commit()
        self.assertEqual(self.check("--range", "main...HEAD").returncode, 0)

    def test_no_done_diff_is_0(self):
        self.write("docs/planning/NOTE.md", "x\n")
        self.commit()
        self.assertEqual(self.check("--range", "main...HEAD").returncode, 0)

    def test_no_inventory_at_head_is_3(self):
        # No inventory file at all - a judgement is impossible, which is not "the slug is not open".
        (self.repo / "docs/planning/entries/bugs/KEEP-OPEN.md").unlink()
        self.append_done("- 2026-10-03 — closes: `KEEP-OPEN` — (X) t")
        self.commit()
        self.assertEqual(self.check("--range", "main...HEAD").returncode, 3)

    def test_bad_range_is_2(self):
        self.assertEqual(self.check("--range", "main..HEAD").returncode, 2)

    def test_unknown_revision_is_3(self):
        self.assertEqual(self.check("--range", "nope...HEAD").returncode, 3)


class UsageTest(unittest.TestCase):
    def test_bad_cutover_is_2(self):
        self.assertEqual(cli("check", "--staged", "--cutover", "10/02/2026").returncode, 2)

    def test_check_requires_mode(self):
        self.assertEqual(cli("check").returncode, 2)

    def test_executable_bit(self):
        # A pre-commit hook is armed by `-x`: a 0644 file means the gate silently sleeps.
        self.assertTrue(os.access(SCRIPT, os.X_OK), f"{SCRIPT} is not executable")


if __name__ == "__main__":
    unittest.main()
