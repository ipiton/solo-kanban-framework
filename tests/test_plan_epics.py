#!/usr/bin/env python3
"""Checks of `plan.py close` / `plan.py stats` (`plan_epics.py`): the epic of a closed entry in the journal.

Main invariant — the `epic:` segment does not change the closure contract: `closure_decl.closed_in_line`
must read a line with the segment exactly as without it (otherwise gates and the journal would
diverge). Second — the writer (`epic_segment`) and the reader (`EPIC_SEG_RE`) agree: the line
printed by `close` is parsed by `stats` into the same epics.

Run: python3 tests/test_plan_epics.py   (or pytest)
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "bin" / "lib"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(LIB))

from test_plan import Repo, build, cutover, entry, epic  # noqa: E402  (must come first: sets the environment)
import closure_decl  # noqa: E402
import plan  # noqa: E402
import plan_epics as pex  # noqa: E402


GRAPH = {
    "epics/E.md": epic("E"),
    "epics/F.md": epic("F"),
    "backlog/SLICE.md": entry("SLICE", Parent="E"),
    "bugs/GRAND.md": entry("GRAND", Parent="SLICE"),
    "bugs/BOTH.md": entry("BOTH", Parent="E, F"),
    "bugs/C1.md": entry("C1", Parent="C2"),
    "bugs/C2.md": entry("C2", Parent="C1"),
    "bugs/LONE.md": entry("LONE"),
    "bugs/DONE-X.md": entry("DONE-X", status="done", Parent="E"),
}


def test_epics_of_closes_over_parent_chain_to_epic_kind():
    """Catches: a grandchild of an epic (through a slice entry) does not reach the epic; a slice counts as
    an epic itself; a cycle without an epic hangs the walk; a multi-epic entry loses its second epic."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build(tmp, GRAPH)
        with cutover("bugs", "backlog", "epics", root=root):
            cat = plan.load(root, False)
    assert cat.violations == [], cat.violations
    got = {s: pex.epics_of(cat, s) for s in ("SLICE", "GRAND", "BOTH", "C1", "LONE")}
    assert got == {"SLICE": ["E"], "GRAND": ["E"], "BOTH": ["E", "F"], "C1": [], "LONE": []}, got


def test_stats_counts_live_open_per_epic():
    """Catches: a closed (`Status: done`) entry counted as open; an epic counts itself;
    an entry without an epic is lost instead of going to `openNoEpic`."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build(tmp, GRAPH)
        with cutover("bugs", "backlog", "epics", root=root):
            data = pex.stats(plan.load(root, False), [])
    open_by = {e["slug"]: e["open"] for e in data["epics"]}
    # E: SLICE, GRAND, BOTH (DONE-X is not live); F: BOTH; no epic: C1, C2, LONE.
    assert open_by == {"E": 3, "F": 1} and data["openNoEpic"] == 3, (open_by, data["openNoEpic"])


JOURNAL = "\n".join([
    "## 2026-10",
    "- 2026-10-23 — closes: `A-ONE` — epic: `E` — (feature) text",
    "- 2026-10-23 — closes: `B-ONE`, `B-TWO` — epic: `E`, `F` — (bug) text",
    "- 2026-10-24 — closes: `C-ONE` — epic: — — (debt) text",
    "- 2026-10-02 — closes: `D-ONE` — (legacy without a segment) text",
    "- 2026-10-03 — closes: `P-ONE` — prose mentions epic: `E` — not a segment",
    "- 2026-10-25 — closes: `W-ONE` — epic: `E` — withdrawn, not a closure",
    "- 2026-10-25 — closes: — — epic: `E` — entry outside the slug rule",
    "- 2026-09-30 — closes: `S-ONE` — epic: `F` — September",
    "",
])


def test_closures_by_month_reads_epic_segment():
    """Catches: a line without a segment mixed with "no epic"; a multi-slug line giving one closure;
    withdrawn and `closes: —` leaking into statistics (its closures are counted only by `closure_decl`);
    an `epic:` from prose, not right after the declaration, read as a segment."""
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "DONE.md"
        p.write_text(JOURNAL, encoding="utf-8")
        got = pex.closures_by_month([p])
    assert {m: dict(v) for m, v in got.items()} == {
        "2026-10": {"E": 3, "F": 2, pex.NO_EPIC: 1, pex.UNRECORDED: 2},
        "2026-09": {"F": 1},
    }, got


def test_stats_done_pct_from_journal_closures_and_live_open():
    """Catches: the share counted from monthly instead of all closures; an epic without entries giving 0% or
    a division by zero instead of "no data"; "no epic"/"not recorded" attributed to an epic."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build(tmp, {**GRAPH, "epics/G.md": epic("G")})
        p = Path(tmp) / "DONE.md"
        p.write_text(JOURNAL, encoding="utf-8")
        with cutover("bugs", "backlog", "epics", root=root):
            data = pex.stats(plan.load(root, False), [p])
    got = {e["slug"]: (e["closed"], e["open"], e["donePct"]) for e in data["epics"]}
    # E: 3 closed (October) / 3 open; F: 2 (October) + 1 (September) / 1 open; G is empty.
    assert got == {"E": (3, 3, 50), "F": (3, 1, 75), "G": (0, 0, None)}, got


def test_done_pct_rounds_and_has_no_value_without_records():
    """Catches: the share truncated (`int`/`//`) instead of rounded; an empty epic dividing by zero or giving 0%."""
    assert [pex.done_pct(1, 2), pex.done_pct(2, 1), pex.done_pct(0, 4), pex.done_pct(0, 0)] == [33, 67, 0, None]


def test_cmd_stats_month_table_order_and_coverage_note():
    """Catches: `--month` does not filter closures; epics not in descending order of monthly closures; the
    "no epic"/"epic not recorded" rows vanished; no note about the start date of recording (0% != "not started")."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build(tmp, {**GRAPH, "epics/G.md": epic("G")})
        p = Path(tmp) / "DONE.md"
        p.write_text(JOURNAL, encoding="utf-8")
        orig, out = pex.journal_paths, io.StringIO()
        pex.journal_paths = lambda: [p]
        try:
            with cutover("bugs", "backlog", "epics", root=root), contextlib.redirect_stdout(out):
                assert pex.cmd_stats(argparse.Namespace(json=False, month="2026-09")) == 0
                data = pex.stats(plan.load(root, False), [p])
        finally:
            pex.journal_paths = orig
    rows = [ln for ln in out.getvalue().splitlines() if ln.startswith("| ") and "---" not in ln][1:]
    # September: F closed 1 — it is first although E has more open; then E (3 open), G.
    assert rows == ["| F | 1 | 1 | 75% |", "| E | 0 | 3 | 50% |", "| G | 0 | 0 | — |",
                    "| no epic | 0 | 3 | — |", "| epic not recorded | 0 | — | — |"], rows
    assert pex.RECORDED_SINCE in out.getvalue() and data["recordedSince"] == pex.RECORDED_SINCE, out.getvalue()


def test_epic_segment_leaves_closure_contract_unchanged():
    """Catches: the `epic:` segment changed the closure oracle's answer — the epic read as a closed slug,
    or the line stopped being a closure / passed the form gate differently."""
    for epics in ([], ["E"], ["E", "F"]):
        with_seg = f"- 2026-10-23 — closes: `A-ONE`, `B-ONE` — {pex.epic_segment(epics)} — text"
        without = "- 2026-10-23 — closes: `A-ONE`, `B-ONE` — text"
        assert closure_decl.closed_in_line(with_seg) == closure_decl.closed_in_line(without) == {"A-ONE", "B-ONE"}
        assert closure_decl.form_violation(with_seg, "2026-10-02") is None, with_seg


def test_close_line_round_trips_through_stats_reader():
    """Catches: the segment writer and reader diverged (e.g. the separator or "—" without an epic) —
    lines printed by `close` silently fall into "epic not recorded"."""
    for epics in ([], ["E"], ["E", "F"]):
        line = f"- 2026-10-23 — closes: `A-ONE` — {pex.epic_segment(epics)} — text"
        m = pex.EPIC_SEG_RE.search(line)
        assert m, line
        assert (pex.EPIC_REF_RE.findall(m.group(1)) or [pex.NO_EPIC]) == (epics or [pex.NO_EPIC]), line


def close_repo(tmp: str) -> Repo:
    r = Repo(tmp)
    r.write("backlog/SLICE.md", entry("SLICE", Parent="EP-SEED"))
    r.write("bugs/KID.md", entry("KID", Parent="SLICE"))
    r.write("bugs/LONE.md", entry("LONE"))
    r.commit("seed")
    return r


def test_close_cli_refuses_epic_unknown_and_mixed_epics():
    """Catches: an epic or an unknown slug being closed instead of code 2; slugs of different epics going out in one
    line (`stats` would attribute a slug without an epic to another epic). The refusal is checked by the reason in
    stderr: code 2 is also given by "catalog is not intact", and a test without a reason check stays green with the check off."""
    with tempfile.TemporaryDirectory() as tmp:
        r = close_repo(tmp)
        for args, why in ((("EP-SEED",), "epic"), (("NOPE-X",), "no entry"),
                          (("KID", "LONE"), "different epics")):
            res = r.plan("close", *args, "--dry-run")
            assert res.returncode == 2 and res.stdout == "" and why in res.stderr, (args, res)
        assert r.git("status", "--porcelain") == "", "a refusal must not touch the tree"


def test_close_cli_removes_file_and_prints_line_with_epic():
    """Catches: `close` not removing the file from the index; printing the direct parent (slice) instead of the epic;
    `--dry-run` deleting anyway; slugs of one epic not collected into one line."""
    with tempfile.TemporaryDirectory() as tmp:
        r = close_repo(tmp)
        dry = r.plan("close", "KID", "--dry-run", "--date", "2026-10-23")
        assert dry.returncode == 0 and (r.root / "docs/planning/entries/bugs/KID.md").exists(), dry
        assert dry.stdout == "- 2026-10-23 — closes: `KID` — epic: `EP-SEED` — \n", dry.stdout

        res = r.plan("close", "KID", "SLICE", "--date", "2026-10-23")
        assert res.returncode == 0, res
        assert res.stdout == "- 2026-10-23 — closes: `KID`, `SLICE` — epic: `EP-SEED` — \n", res.stdout
        staged = r.git("diff", "--cached", "--name-status")
        assert sorted(staged.split("\n")[:2]) == ["D\tdocs/planning/entries/backlog/SLICE.md",
                                                  "D\tdocs/planning/entries/bugs/KID.md"], staged

        lone = r.plan("close", "LONE", "--date", "2026-10-23")
        assert lone.returncode == 0 and lone.stdout == "- 2026-10-23 — closes: `LONE` — epic: — — \n", lone


def test_stats_cli_reads_journal_through_done_window():
    """Catches: `journal_paths` diverged from `planning-source.sh closures sources` (output format, script path) —
    `stats` silently counts an empty journal and every epic has 0 closures; the epic in JSON differs from the line."""
    with tempfile.TemporaryDirectory() as tmp:
        r = close_repo(tmp)
        shutil.copy2(LIB / "closure_decl.py", r.root / "bin" / "lib" / "closure_decl.py")
        (r.root / "docs/planning/DONE.md").write_text(
            "## 2026-10\n- 2026-10-23 — closes: `OLD-ONE`, `OLD-TWO` — epic: `EP-SEED` — text\n", encoding="utf-8")
        res = r.plan("stats", "--json")
        assert res.returncode == 0, res
        data = json.loads(res.stdout)
    ep = {e["slug"]: (e["closed"], e["open"], e["donePct"]) for e in data["epics"]}
    # EP-SEED: 2 closed by a journal line, SLICE and KID are open; LONE, BL-SEED and TD-SEED have no epic.
    assert ep == {"EP-SEED": (2, 2, 50)} and data["openNoEpic"] == 3, (ep, data["openNoEpic"])
    assert data["closures"] == [{"month": "2026-10", "epic": "EP-SEED", "closed": 2}], data["closures"]


def test_close_and_stats_refuse_broken_catalog_before_git_rm():
    """Catches: `close` on a non-intact catalog removing a file (the epic cannot be computed over a broken `Parent`
    graph — the line would go out with a wrong segment); `stats` counting over a broken graph instead of code 2."""
    with tempfile.TemporaryDirectory() as tmp:
        r = close_repo(tmp)
        r.write("bugs/BROKEN.md", entry("BROKEN", Parent="GHOST-X"))
        r.commit("broken")
        for args in (("close", "LONE"), ("stats",)):
            res = r.plan(*args)
            assert res.returncode == 2 and "catalog is not intact" in res.stderr, (args, res)
        assert r.git("status", "--porcelain") == "", "a refusal must not touch the index"


def test_closures_by_month_unreadable_journal_is_source_error():
    """Catches: an unreadable journal file silently skipped — statistics understated without a signal."""
    with tempfile.TemporaryDirectory() as tmp:
        try:
            pex.closures_by_month([Path(tmp) / "absent" / "DONE.md"])
        except pex.pe.SourceError as exc:
            assert "absent" in str(exc), exc
        else:
            raise AssertionError("SourceError expected")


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
