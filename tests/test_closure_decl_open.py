#!/usr/bin/env python3
"""Regression for the rule "inventory line -> open slug" (`entry_slug`) and the `open` subcommand.

The rule is the only carrier for the `decl-slug-still-open` gate and the cleanup/strategy
steps. Each case is named after the failure class of the former 4-bracket copies that it
catches. The header canon belongs to the live resolver (`planning-source.sh --canon`): the
test judges the rule against the same form as production.

Run:
    python3 tests/test_closure_decl_open.py [-v]
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "bin" / "lib"
SCRIPT = LIB / "closure_decl.py"

sys.path.insert(0, str(LIB))
sys.path.insert(0, str(HERE))
import closure_decl as cd  # noqa: E402
from test_closure_decl import RepoFixture, cli  # noqa: E402


class EntrySlugTest(unittest.TestCase):
    def test_slug_not_truncated_at_lowercase(self):
        # A 4-bracket copy with `[A-Z0-9_-]+` read `ARCH-STAB-002`: closing the parent deleted someone else's debt.
        ln = "- [P3][Architecture][main][~?] ARCH-STAB-002a-CARRYOUTS"
        self.assertEqual(cd.entry_slug(ln, "tech-debt"), ("ARCH-STAB-002A-CARRYOUTS", "bullet"))

    def test_any_bracket_count(self):
        # Three brackets are the common backlog shape, five are rare; a 4-bracket copy did not see them.
        for ln in ("- [Medium][Quality][main] A-THREE",
                   "- [Medium][ML][main][ops][+ owner calibration] A-FIVE"):
            with self.subTest(ln=ln):
                self.assertEqual(cd.entry_slug(ln, "backlog")[1], "bullet")

    def test_section_header(self):
        self.assertEqual(cd.entry_slug("### LOW-BATCH", "tech-debt"), ("LOW-BATCH", "section"))

    def test_checklist_item_is_not_entry(self):
        # `- [ ] LOW-BATCH-L1 — …` is a body item of an entry, not a header: the canon does not accept it.
        self.assertIsNone(cd.entry_slug("- [ ] LOW-BATCH-L1 — hash computed twice", "tech-debt"))

    def test_unknown_kind_is_source_error(self):
        with self.assertRaises(cd.SourceError):
            cd.entry_slug("- [S3][X][main] A-B", "epics")


class InventoryOpenTest(RepoFixture):
    def setUp(self):
        # The layout comes from the resolver, which reads SOLO_KANBAN_PLANNING_DIR. The resolver
        # cache is cleared on entry and exit - otherwise the layout of a neighbouring case would
        # survive the substitution.
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"SOLO_KANBAN_PLANNING_DIR": str(self.repo / "docs/planning")})
        patcher.start()
        self.addCleanup(patcher.stop)
        cd._RESOLVED.clear()
        self.addCleanup(cd._RESOLVED.clear)

    def test_two_headers_of_one_entry_keep_both_forms(self):
        # One entry file may hold `### SLUG` and a bullet of the same entry; a slug-only key lost
        # one form, and a cleanup step removed the header and abandoned the body.
        self.write("docs/planning/entries/tech-debt/TWO-HEADS.md",
                   "### TWO-HEADS\n\n- [P4][Backend][main][~3h] TWO-HEADS\n  Status: open\n")
        inv = cd.inventory_open(self.repo, None)
        self.assertIn(("TWO-HEADS", "section"), inv)
        self.assertIn(("TWO-HEADS", "bullet"), inv)

    def test_working_tree_vs_revision(self):
        # rev=None is the disk (cleanup edits and checks it), rev is the revision tree (the merge gate).
        self.write("docs/planning/entries/bugs/FRESH-ONE.md", "- [S2][X][main] FRESH-ONE\n")
        self.assertIn(("FRESH-ONE", "bullet"), cd.inventory_open(self.repo, None))
        self.assertNotIn(("FRESH-ONE", "bullet"), cd.inventory_open(self.repo, "HEAD"))
        self.assertIn(("KEEP-OPEN", "bullet"), cd.inventory_open(self.repo, "HEAD"))

    def test_no_headers_is_empty_not_error(self):
        self.write("docs/planning/entries/bugs/KEEP-OPEN.md", "just text\n")
        self.assertEqual(cd.inventory_open(self.repo, None, ("bugs",)), {})

    def test_no_inventory_files_is_source_error(self):
        # No files - the source is unhealthy (code 3), not "0 open".
        shutil.rmtree(self.repo / "docs/planning/entries")
        with self.assertRaises(cd.SourceError):
            cd.inventory_open(self.repo, None, ("bugs",))


class OpenCliTest(RepoFixture):
    def test_tree_prints_tsv(self):
        res = cli("open", "--kind", "bugs", cwd=self.repo)
        self.assertEqual(res.returncode, 0, res.stderr)
        slug, form, path = res.stdout.split("\n")[0].split("\t")
        self.assertEqual(slug, slug.upper())
        self.assertIn(form, ("bullet", "section"))
        self.assertTrue(path.startswith("docs/planning/entries/bugs/"))

    def test_unknown_kind_is_2(self):
        self.assertEqual(cli("open", "--kind", "nope", cwd=self.repo).returncode, 2)


class ClosedMatchTest(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp(prefix="cdmatch."))
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        self.corpus = d / "DONE.md"
        self.corpus.write_text(
            "- 2026-10-05 — closes: `AUTO-ONE` — (X) AUTO-ONE _(closed by automation)_\n"
            "- 2026-10-05 — closes: `HAND-ONE` — (X) manual closure\n"
            "- 2026-05-29 — (X) **AUTO-GONE** _(closed by automation)_ ❌ PHANTOM-CLOSURE — reopened\n",
            encoding="utf-8")

    def test_filters_lines_and_keeps_closure_rule(self):
        # The automation-closed set: only automation lines, the declaration is authoritative,
        # reopened closes nothing (a plain bold grep would take AUTO-GONE).
        res = cli("closed", "--corpus", str(self.corpus), "--match", "closed by automation")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.split(), ["AUTO-ONE"])

    def test_posix_class_is_usage_error(self):
        # Python `re` silently never matches `[[:space:]]` => "0 closed" with code 1 = a false trusted zero.
        res = cli("closed", "--corpus", str(self.corpus), "--match", "closed[[:space:]]by")
        self.assertEqual(res.returncode, 2, res.stderr)


if __name__ == "__main__":
    unittest.main()
