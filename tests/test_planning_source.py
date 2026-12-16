#!/usr/bin/env python3
"""Regression for bin/lib/planning-source.sh - the planning source resolver.

WHY. Oracles used to address a FILE, while a source is a SET of files with a changing layout
(a split of the inventory into tier files went unnoticed by a check for 71 days). The resolver
is the only legitimate access to a corpus; the tests hold three properties:

  (1) the layout is declared in ONE place and exposed (`layout`) - otherwise a coverage gate
      would grow a second copy of the rule, and they would diverge;
  (2) the window has an error state: `1` (trusted zero) != `3` (journal not read);
  (3) an unknown `kind` -> `2`, NOT an empty list with `0` - otherwise the resolver itself becomes
      a source of the silent zero it exists against.

Run: python3 tests/test_planning_source.py (exit 0 = all passed).
"""
import os
import pathlib
import subprocess
import sys
import tempfile

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "bin" / "lib" / "planning-source.sh"
KINDS = ["closures", "tech-debt", "bugs", "backlog", "epics", "decisions"]
PASSED = 0
FAILED = 0


def run(*args, planning_dir=None, env_var="SOLO_KANBAN_PLANNING_DIR", extra_env=None, cwd=None):
    env = dict(os.environ)
    for k in ("SOLO_KANBAN_PLANNING_DIR", "CLAUDE_PLUGIN_OPTION_PLANNING_DIR", "CLAUDE_PROJECT_DIR"):
        env.pop(k, None)
    if planning_dir is not None:
        env[env_var] = str(planning_dir)
    env.update(extra_env or {})
    p = subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True, env=env, cwd=cwd)
    return p.returncode, p.stdout, p.stderr


def check(name, cond, detail=""):
    global PASSED, FAILED
    if cond:
        PASSED += 1
        print(f"  ok   {name}")
    else:
        FAILED += 1
        print(f"  FAIL {name}" + (f"\n     {detail}" if detail else ""))


def make_tree(tmp, files):
    """files: {'DONE.md': [lines], 'archive/DONE-2026-08.md': [...], ...}"""
    d = pathlib.Path(tmp) / "planning"
    for rel, lines in files.items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("\n".join(lines) + "\n")
    d.mkdir(parents=True, exist_ok=True)
    return d


CLOSURE = "- {d} — (Area / **maintenance**) **{s}** — done."
ENTRY = "- [P3][Area][main][~1h] {s}"
DECISION = "## 2026-09-01 — a decision"


def full_tree(tmp):
    """A healthy tree with every kind: the replacement for the developer's real planning dir."""
    return make_tree(tmp, {
        "DONE.md": ["# DONE", CLOSURE.format(d="2026-09-02", s="A-CLOSURE")],
        "archive/DONE-2026-08.md": [CLOSURE.format(d="2026-08-20", s="B-CLOSURE")],
        "DECISIONS.md": ["# DECISIONS", DECISION],
        "entries/tech-debt/TD-ONE.md": [ENTRY.format(s="TD-ONE")],
        "entries/bugs/BUG-ONE.md": [ENTRY.format(s="BUG-ONE")],
        "entries/backlog/BL-ONE.md": [ENTRY.format(s="BL-ONE")],
        "entries/epics/EP-ONE.md": ["- [Epic][Platform] EP-ONE", "  Title: goal"],
    })


def test_layout_is_the_single_carrier():
    print("\n[1] layout: the layout is exposed - the single carrier")
    rc, out, _ = run("--layout")
    check("exit 0", rc == 0, f"rc={rc}")
    kinds_seen = {l.split("\t")[0] for l in out.strip().split("\n") if "\t" in l}
    check(f"all {len(KINDS)} kinds are declared", set(KINDS) == kinds_seen, f"got={sorted(kinds_seen)}")
    check("tech-debt is a catalog", "tech-debt\tentries/tech-debt/*.md" in out, out[:300])
    check("no tier layout remains", "tech-debt/P*.md" not in out, out[:300])
    check("closures carry archives", "archive/DONE-*.md" in out, out[:300])
    # A glob added by a journal rotation. Without it a second consumer of the corpus would
    # count one live file as the corpus and, after a rotation, declare references to everything
    # that moved into the archive dangling.
    check("decisions carry archives", "archive/DECISIONS-*.md" in out, out[:300])
    check("no extra kind is declared", "audit" not in out, out[:300])


def test_every_kind_resolves_on_full_tree():
    print("\n[2] every kind gives a non-empty sources on a healthy tree")
    with tempfile.TemporaryDirectory() as tmp:
        d = full_tree(tmp)
        for k in KINDS:
            rc, out, err = run(k, "sources", planning_dir=d)
            check(f"{k}: exit 0, non-empty", rc == 0 and out.strip(), f"rc={rc} err={err[:120]}")


def test_unknown_kind_is_usage_error():
    print("\n[3] unknown kind -> 2, NOT an empty list with 0")
    for args in (("nonexistent-kind", "sources"), ("", "sources"), ("audit-log", "sources")):
        rc, out, _ = run(*args)
        check(f"{args[0]!r} -> exit 2", rc == 2, f"rc={rc}")
        check(f"{args[0]!r} prints nothing to stdout", not out.strip(), out[:120])


def test_error_state_distinguishes_zero():
    print("\n[4] trusted zero (1) != channel failure (3)")
    with tempfile.TemporaryDirectory() as tmp:
        d = make_tree(tmp, {"entries/bugs/REAL-ENTRY.md": [ENTRY.format(s="REAL-ENTRY")]})
        rc, _, err = run("bugs", "grep", "NEVER-EXISTED-QQQ", planning_dir=d)
        check("grep without matches -> 1", rc == 1, f"rc={rc}")
        check("stderr calls the zero trusted", "TRUSTED" in err, err[:160])
    with tempfile.TemporaryDirectory() as tmp:
        d = make_tree(tmp, {"entries/bugs/EMPTY.md": ["_Empty._"]})
        rc, _, err = run("bugs", "grep", "ANYTHING", planning_dir=d)
        check("a corpus without entries -> 3", rc == 3, f"rc={rc}")
        check("stderr: the zero is UNTRUSTED", "UNTRUSTED" in err, err[:160])
    with tempfile.TemporaryDirectory() as tmp:
        d = pathlib.Path(tmp) / "planning"
        d.mkdir(parents=True)
        rc, _, err = run("closures", "sources", planning_dir=d)
        check("no sources at all -> 3", rc == 3, f"rc={rc}")


def test_rotated_journal_still_resolves():
    print("\n[5] REGRESSION: DONE.md is rotated, the work lives in the archive")
    with tempfile.TemporaryDirectory() as tmp:
        d = make_tree(tmp, {
            "DONE.md": ["# DONE", "## 2026-09", "_Empty - the month has not started._"],
            "archive/DONE-2026-08.md": [CLOSURE.format(d="2026-08-20", s="EMBEDDING-PROXY-MIGRATION")],
        })
        rc, out, _ = run("closures", "grep", "EMBEDDING-PROXY", planning_dir=d)
        check("found in the archive, exit 0", rc == 0 and "DONE-2026-08" in out, f"rc={rc} out={out[:160]}")


def test_rotated_decisions_journal_still_resolves():
    print("\n[5-bis] REGRESSION: DECISIONS.md is rotated, the decision lives in the archive")
    with tempfile.TemporaryDirectory() as tmp:
        d = make_tree(tmp, {
            "DECISIONS.md": ["# DECISIONS", "## 2026-09-01 — a fresh decision", "body"],
            "archive/DECISIONS-2026-08.md": [
                "# DECISIONS — 2026-08 (archived)",
                "## 2026-08-14 — ROTATION-DONOR-CHOICE",
                "decision body",
            ],
        })
        rc, out, _ = run("decisions", "grep", "ROTATION-DONOR-CHOICE", planning_dir=d)
        check("found in the archive, exit 0",
              rc == 0 and "DECISIONS-2026-08" in out, f"rc={rc} out={out[:160]}")
        # A trusted zero must stay trusted: the archive is read, there are no matches.
        rc, _, err = run("decisions", "grep", "NEVER-DECIDED-QQQ", planning_dir=d)
        check("a miss over a rotated corpus -> 1, not 3",
              rc == 1 and "TRUSTED" in err, f"rc={rc} err={err[:160]}")


def test_catalog_inventory_resolves():
    print("\n[6] tech-debt is always a file-per-entry catalog (tier files are not a source)")
    with tempfile.TemporaryDirectory() as tmp:
        d = make_tree(tmp, {
            "TECH-DEBT.md": ["# TECH-DEBT", "an index without entries"],
            "tech-debt/P3.md": [ENTRY.format(s="ENTRY-IN-TIER-FILE")],
            "entries/tech-debt/ENTRY-IN-CATALOG.md": [ENTRY.format(s="ENTRY-IN-CATALOG")],
        })
        rc, out, _ = run("tech-debt", "grep", "ENTRY-IN-CATALOG", planning_dir=d)
        check("found in the catalog, exit 0", rc == 0 and "ENTRY-IN-CATALOG.md" in out, f"rc={rc} out={out[:160]}")
        rc, out, _ = run("tech-debt", "sources", planning_dir=d)
        check("sources: only the catalog file", rc == 0 and [pathlib.Path(x).name for x in out.split()] == ["ENTRY-IN-CATALOG.md"], out)
    with tempfile.TemporaryDirectory() as tmp:
        d = make_tree(tmp, {"tech-debt/P3.md": [ENTRY.format(s="ONLY-TIER")]})
        rc, _, _ = run("tech-debt", "sources", planning_dir=d)
        check("tier files alone are no source -> 3", rc == 3, f"rc={rc}")


def test_planning_dir_resolution():
    print("\n[7] planning dir: SOLO_KANBAN_PLANNING_DIR > CLAUDE_PLUGIN_OPTION_PLANNING_DIR > docs/planning")
    with tempfile.TemporaryDirectory() as tmp:
        d = make_tree(tmp, {"DONE.md": ["# DONE", CLOSURE.format(d="2026-08-01", s="ENV-VAR")]})
        rc, out, _ = run("closures", "sources", planning_dir=d)
        check("SOLO_KANBAN_PLANNING_DIR works", rc == 0 and str(d) in out, f"rc={rc} out={out[:160]}")
        rc, out, _ = run("closures", "sources", planning_dir=d, env_var="CLAUDE_PLUGIN_OPTION_PLANNING_DIR")
        check("CLAUDE_PLUGIN_OPTION_PLANNING_DIR works", rc == 0 and str(d) in out, f"rc={rc} out={out[:160]}")
        other = pathlib.Path(tmp) / "other"
        other.mkdir()
        rc, out, _ = run("closures", "sources", planning_dir=d,
                         extra_env={"CLAUDE_PLUGIN_OPTION_PLANNING_DIR": str(other)})
        check("SOLO_KANBAN_ wins over the plugin option", rc == 0 and str(d) in out, f"rc={rc} out={out[:160]}")
    with tempfile.TemporaryDirectory() as tmp:
        repo = pathlib.Path(tmp).resolve() / "repo"
        (repo / "docs" / "planning").mkdir(parents=True)
        (repo / "docs" / "planning" / "DONE.md").write_text("# DONE\n" + CLOSURE.format(d="2026-08-01", s="DEFAULT") + "\n")
        (repo / "custom").mkdir()
        (repo / "custom" / "DONE.md").write_text("# DONE\n" + CLOSURE.format(d="2026-08-02", s="CUSTOM") + "\n")
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        sub = repo / "sub"
        sub.mkdir()
        rc, out, err = run("closures", "grep", "DEFAULT", cwd=str(sub))
        check("default docs/planning under the git top level", rc == 0 and "DEFAULT" in out, f"rc={rc} err={err[:160]}")
        rc, out, err = run("closures", "grep", "CUSTOM", cwd=str(sub), planning_dir="custom")
        check("a relative value resolves against the repo root", rc == 0 and "CUSTOM" in out, f"rc={rc} err={err[:160]}")
        rc, out, _ = run("--catalog-root", cwd=str(sub))
        check("--catalog-root = <planning>/entries", out.strip() == str(repo / "docs/planning/entries"), out)


def test_broken_pattern_is_not_a_trustworthy_zero():
    print("\n[9] a broken ERE is an error (2), NOT a trusted zero (1)")
    with tempfile.TemporaryDirectory() as tmp:
        d = full_tree(tmp)
        rc, _, err = run("bugs", "grep", "[", planning_dir=d)
        check("a broken pattern -> exit 2", rc == 2, f"rc={rc}")
        check("stderr does not call it a zero", "TRUSTED" not in err, err[:160])
        # control: an honest miss still gives 1
        rc, _, _ = run("bugs", "grep", "NEVER-EXISTED-QQQ-ZZZ", planning_dir=d)
        check("an honest miss -> exit 1", rc == 1, f"rc={rc}")


def test_entries_only_for_dated_kinds():
    print("\n[8] entries - only for kinds with dated entries")
    with tempfile.TemporaryDirectory() as tmp:
        d = full_tree(tmp)
        rc, out, _ = run("closures", "entries", "--limit", "3", planning_dir=d)
        check("closures entries -> 0", rc == 0 and out.strip().startswith("- 2026-09-02"), f"rc={rc} out={out[:120]}")
        rc, _, err = run("bugs", "entries", planning_dir=d)
        check("bugs entries -> 2 (not dated)", rc == 2, f"rc={rc} err={err[:120]}")


def test_decisions_canon_accepts_numbered_date_form():
    print("\n[10] the decisions canon knows the form `date (N) -` (several decisions a day)")
    # The corpus ENTIRELY in the qualifier form: if the canon does not know it, the source is
    # declared unhealthy (3) - and it is undercounted by a coverage gate the same way.
    with tempfile.TemporaryDirectory() as tmp:
        d = make_tree(tmp, {"DECISIONS.md": [
            f"## 2026-08-1{i} ({i}) — decision number {i}" for i in range(1, 6)
        ]})
        rc, out, err = run("decisions", "grep", "decision number", planning_dir=d)
        check("the (N) form is a canonical entry, not a source failure",
              rc == 0, f"rc={rc} err={err[:200]}")
        check("all 5 found", len(out.strip().split("\n")) == 5 if out.strip() else False, out[:200])
    # Control: the form without a qualifier is still canonical - the extension did not narrow the canon.
    with tempfile.TemporaryDirectory() as tmp:
        d = make_tree(tmp, {"DECISIONS.md": [
            f"## 2026-08-1{i} — decision number {i}" for i in range(1, 6)
        ]})
        rc, _, _ = run("decisions", "grep", "decision number", planning_dir=d)
        check("the bare form is not broken", rc == 0, f"rc={rc}")
    # The qualifier does not make the canon omnivorous: a header without a date is not an entry.
    with tempfile.TemporaryDirectory() as tmp:
        d = make_tree(tmp, {"DECISIONS.md": ["## (3) — not an entry"] * 5})
        rc, _, err = run("decisions", "grep", "not an entry", planning_dir=d)
        check("a header without a date -> source unhealthy (3)", rc == 3, f"rc={rc}")


def test_tech_debt_canon_is_catalog_form():
    print("\n[11] tech-debt canon: priority tags P1-P5 only (catalog form), no tier vocabulary")
    rc, canon, _ = run("--canon")
    rows = [ln.partition("\t")[2] for ln in canon.splitlines() if ln.startswith("tech-debt\t")]
    check("--canon tech-debt == ^- \\[P[1-5]\\]", rows == [r"^- \[P[1-5]\]"], rows)
    with tempfile.TemporaryDirectory() as tmp:
        d = make_tree(tmp, {"entries/tech-debt/X.md": ["- [S2][A][main][~1h] X"]})
        rc, _, _ = run("tech-debt", "sources", planning_dir=d)
        check("an `[S2]` header is not a tech-debt entry -> 3", rc == 3, f"rc={rc}")


def test_epics_canon_is_epic_tag():
    print("\n[12] epics canon: header `- [Epic]`, layout - a catalog")
    with tempfile.TemporaryDirectory() as tmp:
        d = make_tree(tmp, {"entries/epics/EP.md": ["- [Epic][Platform] EP", "  Title: goal"]})
        rc, out, err = run("epics", "grep", "goal", planning_dir=d)
        check("an `[Epic]` entry is canon, grep -> 0", rc == 0 and "goal" in out, f"rc={rc} err={err[:160]}")
        _, lay, _ = run("--layout", planning_dir=d)
        check("--layout epics == entries/epics/*.md",
              [ln.partition("\t")[2] for ln in lay.splitlines() if ln.startswith("epics\t")] == ["entries/epics/*.md"],
              lay[:300])
    # Catches: the epics canon widened to the general entry contract - a bugs entry put into the
    # epic catalog would pass for an epic, and the zero over it would be "trusted".
    with tempfile.TemporaryDirectory() as tmp:
        d = make_tree(tmp, {"entries/epics/EP.md": [ENTRY.format(s="EP"), "  Title: goal"]})
        rc, _, err = run("epics", "grep", "goal", planning_dir=d)
        check("a `[P3]` header in the epic catalog -> source unhealthy (3)", rc == 3, f"rc={rc} err={err[:160]}")


def main():
    if not SCRIPT.exists():
        print(f"FAIL script not found: {SCRIPT}")
        return 1
    print("=== test_planning_source.py ===")
    for t in (test_layout_is_the_single_carrier, test_every_kind_resolves_on_full_tree,
              test_unknown_kind_is_usage_error, test_error_state_distinguishes_zero,
              test_rotated_journal_still_resolves, test_rotated_decisions_journal_still_resolves,
              test_catalog_inventory_resolves,
              test_planning_dir_resolution, test_entries_only_for_dated_kinds,
              test_broken_pattern_is_not_a_trustworthy_zero,
              test_decisions_canon_accepts_numbered_date_form,
              test_tech_debt_canon_is_catalog_form, test_epics_canon_is_epic_tag):
        t()
    print(f"\n=== PASSED: {PASSED}, FAILED: {FAILED} ===")
    return 0 if FAILED == 0 else 1


# pytest entry point: the script-style checks above run as one test.
def test_planning_source_suite():
    global PASSED, FAILED
    PASSED = FAILED = 0
    assert main() == 0


if __name__ == "__main__":
    sys.exit(main())
