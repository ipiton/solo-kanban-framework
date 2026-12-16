#!/usr/bin/env python3
"""Regression for done_merge_driver.py: a real `git merge` of two parallel edits of DONE.md.

The oracle is the merge outcome and the file text. Only the class of opposing insertions
must be merged; every neighbouring case that `merge=union` spoils silently must stay a conflict.

Run:
    python3 tests/test_done_merge_driver.py [-v]
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / "bin" / "lib" / "done_merge_driver.py"
ATTRIBUTES = ROOT / "templates" / "git" / "done.gitattributes"
DONE = "docs/planning/DONE.md"
OLD = "- 2026-11-17 — closes: `OLD-ONE` — epic: — — awaiting rollout: svc-api\n"
OLDER = "- 2026-11-16 — closes: `OLD-TWO` — epic: — — t\n"
BASE = f"# DONE\n\n## 2026-11\n\n{OLD}{OLDER}\n## Archive\n"
A = "- 2026-11-18 — closes: `AAA-ONE` — epic: — — a\n"
B = "- 2026-11-18 — closes: `BBB-TWO` — epic: — — b\n"
ENV = {
    **os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
}


def top(*lines, text=BASE):
    return text.replace("## 2026-11\n\n", "## 2026-11\n\n" + "".join(lines), 1)


class DoneMergeDriverTest(unittest.TestCase):
    def setUp(self):
        self.repo = Path(tempfile.mkdtemp(prefix="done-merge."))
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)
        self.git("init", "-q", "-b", "main")
        self.git("config", "merge.conflictStyle", "diff3")
        self.file = self.repo / DONE
        self.file.parent.mkdir(parents=True)

    def git(self, *args, check=True):
        res = subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, text=True, env=ENV)
        if check and res.returncode:
            raise RuntimeError(f"git {args}: {res.stderr}")
        return res

    def commit(self, text):
        self.file.write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-qm", "c")

    def merge(self, ours, theirs, base=BASE):
        self.commit(base)
        self.git("checkout", "-qb", "branch")
        self.commit(theirs)
        self.git("checkout", "-q", "main")
        self.commit(ours)
        return self.git(
            "-c", f"core.attributesFile={ATTRIBUTES}",
            "-c", f'merge.done-closures.driver=python3 "{DRIVER}" %O %A %B',
            "merge", "-q", "--no-edit", "branch", check=False,
        )

    def assert_conflict(self, res):
        self.assertNotEqual(res.returncode, 0, "the conflict must stay")
        self.assertNotIn("Traceback", res.stderr, "a refusal must be a decision, not a crash")
        self.assertIn(DONE, self.git("diff", "--name-only", "--diff-filter=U").stdout)

    def test_parallel_closures_keep_both_lines_branch_on_top(self):
        res = self.merge(top(A), top(B))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.file.read_text(encoding="utf-8"), top(B, A))
        self.assertIn("opposing closure-line insertions merged", res.stderr)

    def test_newer_date_stays_on_top_whatever_side(self):
        newer = A.replace("2026-11-18", "2026-11-19")
        res = self.merge(top(newer), top(B))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.file.read_text(encoding="utf-8"), top(newer, B))

    def test_distant_edits_merge_without_touching_them(self):
        ours = BASE.replace("## Archive\n", "## Archive\n\na link\n")
        res = self.merge(ours, top(B))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.file.read_text(encoding="utf-8"), top(B, text=ours))

    def test_release_stamp_next_to_insertion_stays_conflict(self):
        stamped = BASE.replace("awaiting rollout: svc-api", "rolled out svc-api 1.0")
        self.assert_conflict(self.merge(top(A, text=stamped), top(B)))

    def test_rotation_of_whole_section_stays_conflict(self):
        rotated = BASE.replace(OLD + OLDER, A)
        self.assert_conflict(self.merge(rotated, top(B)))

    def test_same_slug_closed_twice_stays_conflict(self):
        self.assert_conflict(self.merge(top(A), top(A.replace("— a", "— other text"))))

    def test_same_line_edited_by_both_stays_conflict(self):
        self.assert_conflict(self.merge(BASE.replace("svc-api", "svc-ml"), BASE.replace("svc-api", "svc-auth")))

    def test_new_month_heading_stays_conflict(self):
        month = "## 2026-12\n\n- 2026-12-01 — closes: `{}` — epic: — — t\n\n## 2026-11\n\n"
        ours = BASE.replace("## 2026-11\n\n", month.format("AAA-ONE"), 1)
        theirs = BASE.replace("## 2026-11\n\n", month.format("BBB-TWO"), 1)
        self.assert_conflict(self.merge(ours, theirs))

    def test_line_without_closes_declaration_stays_conflict(self):
        self.assert_conflict(self.merge(top("- 2026-11-18 — no declaration\n"), top(B)))

    def test_conflict_marker_text_in_journal_is_not_a_marker(self):
        base = BASE + "||||||| a journal line that looks like a marker\n"
        res = self.merge(top(A, text=base), top(B, text=base), base=base)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.file.read_text(encoding="utf-8"), top(B, A, text=base))


if __name__ == "__main__":
    unittest.main()
