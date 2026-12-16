#!/usr/bin/env python3
"""Regression for check-record-action.py - the gate "a measurement record carries a fork ⟹".

Run:
    python3 tests/test_check_record_action.py

Each case answers "which edit of the script would turn me red".

`staged_untouched_old_record_green` pins the "judge what was touched" boundary: an old record
without a fork does not block a commit that did not change it. Judging the whole file would
punish a neighbour for someone else's record, and a noisy gate gets bypassed (`--no-verify`).
`staged_touched_old_record_red` is the reverse: editing an old record without completing its
fork is blocked - the "complete it when you touch it" policy.
`staged_reads_index_not_disk` - the oracle must match the trigger: an uncommitted edit on
disk does not affect the verdict about the index.
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "bin" / "lib" / "check-record-action.py"
NEXT = "docs/planning/NEXT.md"
PP = "docs/planning/PENDING.md"

GOOD_NEXT = "# NEXT\n\n- ⏰ **10-12 - measurement** X: 0 ⟹ remove; >0 ⟹ file a bug.\n"
BAD_NEXT = "# NEXT\n\n- ⏰ **10-12 - keep an eye on traffic**\n"

ENV = {**{k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "SOLO_KANBAN_", "CLAUDE_PLUGIN_OPTION_"))},
       "SOLO_KANBAN_PLANNING_DIR": "docs/planning",
       "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}


def run(repo, *args):
    res = subprocess.run([sys.executable, str(SCRIPT), "--repo", str(repo), *args],
                         capture_output=True, text=True, env=ENV)
    return res.returncode, res.stdout + res.stderr


def git(repo, *args):
    res = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=ENV)
    if res.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} -> {res.returncode}\n{res.stderr}")
    return res.stdout


def write(repo, rel, text):
    p = Path(repo) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def make_repo(tmp, files):
    git(tmp, "init", "-q")
    git(tmp, "config", "user.email", "t@t")
    git(tmp, "config", "user.name", "t")
    git(tmp, "config", "core.hooksPath", "/dev/null")
    for rel, text in files.items():
        write(tmp, rel, text)
    git(tmp, "add", "-A")
    git(tmp, "commit", "-q", "-m", "init")


CASES = []


def case(fn):
    CASES.append(fn)
    return fn


@case
def disk_next_bad_red():
    with tempfile.TemporaryDirectory() as t:
        write(t, NEXT, BAD_NEXT)
        rc, out = run(t)
        assert rc == 1 and f"{NEXT}:3" in out, (rc, out)


@case
def disk_next_good_green():
    with tempfile.TemporaryDirectory() as t:
        write(t, NEXT, GOOD_NEXT)
        rc, out = run(t)
        assert rc == 0, (rc, out)


@case
def ascii_arrow_accepted():
    with tempfile.TemporaryDirectory() as t:
        write(t, NEXT, "- ⏰ **10-12 - measurement** 0 => remove\n")
        assert run(t)[0] == 0


@case
def next_continuation_line_carries_arrow():
    # A fork on an indented continuation line is part of the record.
    with tempfile.TemporaryDirectory() as t:
        write(t, NEXT, "- ⏰ **10-12 - measurement**\n  0 ⟹ remove\n")
        assert run(t)[0] == 0


@case
def next_arrow_after_blank_line_is_not_part():
    # A blank line closes the record: an arrow in the next paragraph does not count.
    with tempfile.TemporaryDirectory() as t:
        write(t, NEXT, "- ⏰ **10-12 - measurement**\n\ntext 0 ⟹ remove\n")
        assert run(t)[0] == 1


@case
def next_non_alarm_bullet_ignored():
    with tempfile.TemporaryDirectory() as t:
        write(t, NEXT, "- ➖ closure without an arrow\n- **a plain item**\n")
        assert run(t)[0] == 0


@case
def pending_file_is_optional():
    # No pending file at all: nothing to judge, not an error.
    with tempfile.TemporaryDirectory() as t:
        write(t, NEXT, GOOD_NEXT)
        assert run(t)[0] == 0


@case
def pp_registry_a_block_multiline():
    # A `> 📌` block continues with `>` lines; an arrow in the second quote paragraph counts.
    with tempfile.TemporaryDirectory() as t:
        write(t, PP, "> 📌 **X - rolled out**\n>\n> 0 ⟹ remove\n\n> 📌 **Y - no fork**\n")
        rc, out = run(t)
        assert rc == 1 and f"{PP}:5" in out and f"{PP}:1 " not in out, (rc, out)


@case
def pp_quote_paragraph_after_blank_continues_record():
    # A tail `> **What to do:**` after a blank line is part of the `📌` record, the arrow in it counts.
    with tempfile.TemporaryDirectory() as t:
        write(t, PP, "> 📌 **X - rolled out**\n\n> **What to do:** 0 ⟹ remove\n\n## Registry B\n")
        rc, out = run(t)
        assert rc == 0, (rc, out)


@case
def pp_blank_then_non_quote_closes_record():
    with tempfile.TemporaryDirectory() as t:
        write(t, PP, "> 📌 **X - no fork**\n\ntext 0 ⟹ remove\n")
        assert run(t)[0] == 1


@case
def pp_next_pin_closes_previous():
    # A second `> 📌` in the same quote is a new record; the first one's arrow does not reach it.
    with tempfile.TemporaryDirectory() as t:
        write(t, PP, "> 📌 **X** 0 ⟹ remove\n>\n> 📌 **Y** no fork\n")
        rc, out = run(t)
        assert rc == 1 and f"{PP}:3" in out, (rc, out)


@case
def pp_header_quote_without_pin_ignored():
    with tempfile.TemporaryDirectory() as t:
        write(t, PP, "> How to use: check after the rollout.\n")
        assert run(t)[0] == 0


@case
def pp_registry_b_nested_items():
    with tempfile.TemporaryDirectory() as t:
        write(t, PP, "- **Group:**\n  - `A` measurement\n    - Rollback: >0 ⟹ undo\n  - `B` measurement\n")
        rc, out = run(t)
        assert rc == 1 and f"{PP}:4" in out and f"{PP}:2 " not in out, (rc, out)


@case
def staged_new_bad_record_red():
    with tempfile.TemporaryDirectory() as t:
        make_repo(t, {NEXT: GOOD_NEXT})
        write(t, NEXT, GOOD_NEXT + "- ⏰ **10-20 - take a look**\n")
        git(t, "add", NEXT)
        rc, out = run(t, "--staged")
        assert rc == 1 and "take a look" in out, (rc, out)


@case
def staged_untouched_old_record_green():
    with tempfile.TemporaryDirectory() as t:
        make_repo(t, {NEXT: BAD_NEXT})
        write(t, NEXT, BAD_NEXT + "- ⏰ **10-20 - measurement** 0 ⟹ remove\n")
        git(t, "add", NEXT)
        rc, out = run(t, "--staged")
        assert rc == 0, (rc, out)


@case
def staged_touched_old_record_red():
    with tempfile.TemporaryDirectory() as t:
        make_repo(t, {NEXT: BAD_NEXT})
        write(t, NEXT, BAD_NEXT.replace("traffic", "traffic on /pricing"))
        git(t, "add", NEXT)
        assert run(t, "--staged")[0] == 1


@case
def staged_reads_index_not_disk():
    with tempfile.TemporaryDirectory() as t:
        make_repo(t, {NEXT: GOOD_NEXT})
        write(t, NEXT, GOOD_NEXT + "- ⏰ **10-20 - measurement** 0 ⟹ remove\n")
        git(t, "add", NEXT)
        write(t, NEXT, GOOD_NEXT + "- ⏰ **10-20 - no fork**\n")  # not staged
        rc, out = run(t, "--staged")
        assert rc == 0, (rc, out)


@case
def staged_other_files_ignored():
    with tempfile.TemporaryDirectory() as t:
        make_repo(t, {NEXT: BAD_NEXT, "x.md": "a"})
        write(t, "x.md", "b")
        git(t, "add", "x.md")
        assert run(t, "--staged")[0] == 0


@case
def staged_new_file_judged_whole():
    with tempfile.TemporaryDirectory() as t:
        make_repo(t, {"x.md": "a"})
        write(t, PP, "> 📌 **X - no fork**\n")
        git(t, "add", PP)
        assert run(t, "--staged")[0] == 1


@case
def staged_merge_skipped():
    with tempfile.TemporaryDirectory() as t:
        make_repo(t, {NEXT: GOOD_NEXT})
        write(t, NEXT, BAD_NEXT)
        git(t, "add", NEXT)
        gd = git(t, "rev-parse", "--absolute-git-dir").strip()
        head = git(t, "rev-parse", "HEAD").strip()
        Path(gd, "MERGE_HEAD").write_text(head + "\n")
        assert run(t, "--staged")[0] == 0


@case
def not_a_repo_exit3():
    with tempfile.TemporaryDirectory() as t:
        rc, out = run(t, "--staged")
        assert rc == 3, (rc, out)


def test_all():
    """pytest entry: every case is its own assertion block."""
    for fn in CASES:
        fn()


def main():
    failed = 0
    for fn in CASES:
        try:
            fn()
            print(f"  ok   {fn.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"  FAIL {fn.__name__}: {e}")
    print(f"{len(CASES) - failed}/{len(CASES)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
