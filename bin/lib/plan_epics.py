"""plan_epics.py — closing an entry with its epic in the journal, and monthly per-epic statistics.

Before this module, closing was a `git rm` of the entry plus a `closes:` line in the journal: the
`Parent` field left together with the file, and the "closed task -> epic" link survived only in
git history.

The segment `— epic: `EPIC`[, `EPIC`] — ` (or `— epic: — — ` when there is no epic) sits right
after the `closes:` declaration. Closure oracles (`closure_decl.py`) read only the declaration
group, so for them the segment is free text and the closure contract does not change. A line
without the segment means "epic not recorded", not "no epic".

Called from `plan.py close` / `plan.py stats`; the import is lazy (see `cmd_dedup`).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

import planning_entry as pe
import plan

EPIC_KIND = "epics"
NO_EPIC = "—"          # recorded explicitly: the closed entry had no epic
UNRECORDED = "?"       # line without an `epic:` segment (before RECORDED_SINCE or written outside `plan.py close`)
RECORDED_SINCE = "2026-10-22"  # closures carry the segment from this date; earlier ones are "not recorded", not "0 for the epic"
# The segment is read in the tail after the `closes:` declaration; the declaration itself is judged by `closure_decl.DECL_RE`.
EPIC_SEG_RE = re.compile(r"epic: (—|`" + pe.SLUG_PATTERN + r"`(?:, `" + pe.SLUG_PATTERN + r"`)*) — ")
EPIC_REF_RE = re.compile(r"`(" + pe.SLUG_PATTERN + r")`")
PLANNING_SOURCE = Path(__file__).resolve().parent / "planning-source.sh"


def epics_of(cat: plan.Catalog, slug: str) -> list[str]:
    """Epics of an entry — closure over `Parent` up to entries of kind `epics` (an epic slice leads to it too)."""
    found: set[str] = set()
    seen, frontier = {slug}, [slug]
    while frontier:
        rec = cat.records.get(frontier.pop())
        for p in rec.links.get("Parent", []) if rec else []:
            if p in seen:
                continue
            seen.add(p)
            if p in cat.records and cat.records[p].kind == EPIC_KIND:
                found.add(p)
            else:
                frontier.append(p)
    return sorted(found)


def usage(msg: str) -> int:
    # Not `plan.UsageError`: from the `plan.py` CLI the running module is `__main__`, while here the
    # module `plan` is imported, and `main()` would not catch its exception class (3 instead of 2).
    print(f"plan: {msg}", file=sys.stderr)
    return 2


def epic_segment(epics: list[str]) -> str:
    return "epic: " + (", ".join(f"`{e}`" for e in epics) if epics else NO_EPIC)


def cmd_close(args: argparse.Namespace) -> int:
    cat = plan.load(plan.catalog_root(), staged=False)
    if cat.violations:
        return usage(f"catalog is not intact ({len(cat.violations)} violations) — see plan.py validate")
    recs = []
    for slug in args.slugs:
        rec = cat.records.get(slug)
        if rec is None:
            return usage(f"no entry {slug} in the catalog")
        if rec.kind == EPIC_KIND:
            return usage(f"{slug} is an epic: it is closed with `Status: closed` and archived, not here")
        recs.append(rec)
    # One line = one epic: `stats` attributes every slug of a line to each of its epics, so a mixed
    # line (`KID` under EP + `LONE` without an epic) would attribute `LONE` to EP forever.
    by_epics: dict[tuple[str, ...], list[str]] = defaultdict(list)
    for r in recs:
        by_epics[tuple(epics_of(cat, r.slug))].append(r.slug)
    if len(by_epics) > 1:
        groups = "; ".join(f"{', '.join(s)} → {', '.join(k) or NO_EPIC}" for k, s in by_epics.items())
        return usage(f"slugs of different epics must be closed on different lines: {groups}")
    epics = list(next(iter(by_epics)))
    if not args.dry_run:
        # `Record.path` is a display path (relative); git needs an absolute one from the catalog root.
        plan.git("rm", "-q", "--", *[str(cat.root / r.kind / f"{r.slug}.md") for r in recs])
    date = args.date or dt.date.today().isoformat()
    slugs = ", ".join(f"`{r.slug}`" for r in recs)
    print(f"- {date} — closes: {slugs} — {epic_segment(epics)} — ")
    return 0


def journal_paths() -> list[Path]:
    res = subprocess.run(["bash", str(PLANNING_SOURCE), "closures", "sources"], capture_output=True, text=True)
    if res.returncode != 0:
        raise pe.SourceError(f"planning-source.sh closures sources → exit {res.returncode}: {res.stderr.strip()}")
    return [Path(p) for p in res.stdout.splitlines() if p]


def closures_by_month(paths: list[Path]) -> dict[str, dict[str, int]]:
    """{YYYY-MM: {epic | NO_EPIC | UNRECORDED: number of closed slugs}} over the whole journal window."""
    import closure_decl  # the only carrier of the rule "line -> closed slugs"

    out: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for p in paths:
        try:
            text = p.read_text(encoding="utf-8")
        except OSError as exc:
            raise pe.SourceError(f"{p}: {exc}") from exc
        for ln in text.split("\n"):
            slugs = closure_decl.closed_in_line(ln)
            if not slugs:
                continue
            month = closure_decl.CANON_RE.match(ln).group(1)[:7]
            # The segment sits right after the `closes:` declaration; a legacy line without one is "not recorded".
            decl = closure_decl.DECL_RE.match(ln)
            m = EPIC_SEG_RE.match(ln, decl.end()) if decl else None
            keys = (EPIC_REF_RE.findall(m.group(1)) or [NO_EPIC]) if m else [UNRECORDED]
            # A line of N slugs under epic E is N closures for E (a multi-epic line counts for each).
            for k in keys:
                out[month][k] += len(slugs)
    return out


def done_pct(closed: int, open_: int) -> int | None:
    """Share of an epic's closed entries, %: closed / (closed + open); None — no entries at all.

    Closed means only journal lines with an `epic:` segment; closures before it was introduced
    (`RECORDED_SINCE`) are not attributed to an epic, so the share of old epics is understated — the
    consumer shows that alongside."""
    total = closed + open_
    return round(100 * closed / total) if total else None


def stats(cat: plan.Catalog, paths: list[Path]) -> dict:
    open_by: dict[str, int] = defaultdict(int)
    for rec in cat.records.values():
        if rec.kind == EPIC_KIND or not rec.entry.live:
            continue
        for e in epics_of(cat, rec.slug) or [NO_EPIC]:
            open_by[e] += 1
    by_month = closures_by_month(paths)
    closed_by: dict[str, int] = defaultdict(int)
    for v in by_month.values():
        for e, n in v.items():
            closed_by[e] += n
    epics = [{"slug": r.slug, "title": r.title, "status": r.status,
              "nextReview": r.entry.fields.get("Next review", "").strip(), "open": open_by.get(r.slug, 0),
              "closed": closed_by.get(r.slug, 0),
              "donePct": done_pct(closed_by.get(r.slug, 0), open_by.get(r.slug, 0))}
             for r in sorted(cat.records.values(), key=lambda r: r.slug) if r.kind == EPIC_KIND]
    # Rows, not dicts: the JSON feeds a dashboard that takes an array of rows per source.
    closures = [{"month": m, "epic": e, "closed": n}
                for m, v in sorted(by_month.items()) for e, n in sorted(v.items())]
    return {"schemaVersion": plan.SCHEMA_VERSION, "generatedAt": dt.datetime.now().isoformat(timespec="seconds"),
            "recordedSince": RECORDED_SINCE, "epics": epics, "openNoEpic": open_by.get(NO_EPIC, 0), "closures": closures}


def cmd_stats(args: argparse.Namespace) -> int:
    cat = plan.load(plan.catalog_root(), staged=False)
    if cat.violations:
        return usage(f"catalog is not intact ({len(cat.violations)} violations) — see plan.py validate")
    data = stats(cat, journal_paths())
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    month = args.month or dt.date.today().isoformat()[:7]
    closed = {r["epic"]: r["closed"] for r in data["closures"] if r["month"] == month}
    print(f"| Epic | Closed in {month} | Open now | Done |\n|---|--:|--:|--:|")
    for e in sorted(data["epics"], key=lambda e: (-closed.get(e["slug"], 0), -e["open"], e["slug"])):
        pct = "—" if e["donePct"] is None else f"{e['donePct']}%"
        print(f"| {e['slug']} | {closed.get(e['slug'], 0)} | {e['open']} | {pct} |")
    print(f"| no epic | {closed.get(NO_EPIC, 0)} | {data['openNoEpic']} | — |")
    print(f"| epic not recorded | {closed.get(UNRECORDED, 0)} | — | — |")
    print(f"\nThe epic is recorded in the closure line since {data['recordedSince']}: earlier closures are not attributed to epics,"
          " so \"Done\" of old epics is understated.")
    return 0


def main(argv: list[str] | None = None) -> int:
    """CLI entry (`sk-epics`): `close` and `stats` of `plan.py`, exposed under their own name."""
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ("-h", "--help"):
        print("usage: sk-epics {close,stats} ...\n\n"
              "  close <SLUG>... [--date D] [--dry-run]   git rm closed entries, print the DONE line start with the epic\n"
              "  stats [--month YYYY-MM] [--json]         closures per epic from the journal, open ones from the catalog\n\n"
              "Same as `sk-plan close` / `sk-plan stats`.")
        return 0 if argv else 2
    if argv[0] not in ("close", "stats"):
        print(f"sk-epics: unknown command {argv[0]!r}; expected close or stats", file=sys.stderr)
        return 2
    return plan.main(argv)


if __name__ == "__main__":
    sys.exit(main())
