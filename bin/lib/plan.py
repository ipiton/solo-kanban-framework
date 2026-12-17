#!/usr/bin/env python3
"""plan.py — file-per-entry catalog: link reads and the integrity gate.

Layout: `<catalog-root>/<kind>/<SLUG>.md`, one file = exactly one entry in the `planning_entry`
canon (bracket header + `  Key: value` fields). The root belongs to the resolver alone
(`planning-source.sh --catalog-root`, override `SOLO_KANBAN_PLANNING_DIR`): there is no second copy of the
planning-dir rule here. Valid kinds are `planning_entry.CATALOG_KINDS`.

While `CATALOG_KINDS` is empty (before cut-over), any path under the root is stray: filling the
catalog before cut-over would give the registry a second source of truth.
A link target is looked up in the catalog only, not in monolith files.

Usage:
  plan.py validate [--staged]         — violations, one `<path>: <code> <detail>` per line
  plan.py list [--kind K]… [--live|--dead] [--tag T]… [--match RE] [--json]
                                      — entry selection: `slug kind status [tags] title`, ordered by (kind, slug);
                                        0 rows is a trustworthy zero (catalog is intact)
  plan.py show <SLUG> [--json]
  plan.py children <SLUG> [--json]    — entries with <SLUG> in Parent
  plan.py blockers <SLUG> [--json]    — entries from BlockedBy <SLUG> with Status != done
  plan.py dedup [--base <ref>]        — duplicate candidates for the branch's new entries (`dedup.py`;
                                        1 — candidates, 3 — the axis did not answer)
  plan.py close <SLUG>… [--date D] [--dry-run]
                                      — git rm the entries + the start of a DONE line `closes: … — epic: … — `
  plan.py stats [--month YYYY-MM] [--json]
                                      — closures per epic from the journal and open ones from the catalog

Exit codes: 0 — clean / answer given · 1 — integrity violations (validate) or a query on a broken
catalog · 2 — usage, unknown SLUG · 3 — source not read, conflict stage in the index, any
unhandled exception. 3 is not 0: "could not read" does not mean "clean".
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import planning_entry as pe  # noqa: E402
    import sk_config  # noqa: E402
except Exception as _exc:  # noqa: BLE001
    # The import runs before `main()` and its `except`: without this branch the interpreter would
    # return 1, and here 1 means "integrity violated" although no verdict was reached at all.
    print(f"plan: no verdict — planning_entry failed to import: {type(_exc).__name__}: {_exc}",
          file=sys.stderr)
    sys.exit(3)

SCHEMA_VERSION = 1
LINK_VALUE = re.compile(rf"{pe.SLUG_PATTERN}(?:, {pe.SLUG_PATTERN})*")
REGULAR_MODES = frozenset({"100644", "100755"})
KEEP_FILE = ".gitkeep"  # keeps an empty kind directory in git
ROOT_README = "README.md"  # the only file allowed in the catalog root
# The child -> epic link is `Parent` only; prose like "epic [`X.md`]" in `Refs` of these kinds is a violation.
EPIC_PROSE_KINDS = ("bugs", "backlog", "epics", "tech-debt")
EPIC_PROSE = re.compile(r"epic \[`[^`]+\.md`\]")


class UsageError(Exception):
    """Usage error or unknown SLUG (exit 2)."""


@dataclass
class Node:
    """A non-catalog node under the root: path relative to the root, type, and blob sha (`--staged` only)."""

    rel: str
    kind: str  # file | symlink | other
    blob: str = ""


@dataclass
class Record:
    slug: str
    kind: str
    path: str
    entry: pe.Entry
    links: dict[str, list[str]] = field(default_factory=dict)

    @property
    def status(self) -> str:
        return self.entry.status_token

    @property
    def title(self) -> str:
        return self.entry.fields.get("Title", "").strip().split("\n")[0]

    def brief(self) -> dict[str, object]:
        return {"slug": self.slug, "kind": self.kind, "status": self.status, "title": self.title, "path": self.path,
                "tags": self.entry.tags}


@dataclass
class Catalog:
    root: Path
    present: bool = False
    records: dict[str, Record] = field(default_factory=dict)
    violations: list[str] = field(default_factory=list)

    def path(self, rel: str) -> str:
        return pe.display(self.root / rel)

    def flag(self, path: str, code: str, detail: str) -> None:
        self.violations.append(f"{path}: {code} {detail}")


def catalog_root() -> Path:
    # The resolver is the only carrier of the layout; its failure surfaces as SourceError => exit 3.
    out = pe._resolver("--catalog-root").strip()
    if not out:
        raise pe.SourceError("planning-source.sh --catalog-root returned an empty root")
    return Path(out)


def git(*args: str, stdin: bytes | None = None) -> bytes:
    res = subprocess.run(["git", "-C", str(pe.REPO_ROOT), *args], input=stdin, capture_output=True)
    if res.returncode != 0:
        raise pe.SourceError(f"git {args[0]} → exit {res.returncode}: {res.stderr.decode(errors='replace').strip()}")
    return res.stdout


def scan_disk(root: Path) -> tuple[set[str], list[Node]]:
    """All paths under the root; symlinks are not followed: an anomaly must become a violation, not a skip."""
    dirs: set[str] = set()
    nodes: list[Node] = []

    def walk(d: Path, prefix: str) -> None:
        try:
            with os.scandir(d) as it:
                items = sorted(it, key=lambda e: e.name)
        except OSError as exc:
            raise pe.SourceError(f"{d}: {exc}") from exc
        for e in items:
            rel = prefix + e.name
            if e.is_symlink():
                nodes.append(Node(rel, "symlink"))
            elif e.is_dir(follow_symlinks=False):
                dirs.add(rel)
                walk(Path(e.path), rel + "/")
            else:
                nodes.append(Node(rel, "file" if e.is_file(follow_symlinks=False) else "other"))

    walk(root, "")
    return dirs, nodes


def drop_ignored(root: Path, dirs: set[str], nodes: list[Node]) -> tuple[set[str], list[Node]]:
    """Drop what git ignores (`.DS_Store`, `*.orig`, editor swap files) from the disk view.

    Such files never reach the index, so judging them would diverge from `--staged` and make
    query commands fail on junk with a clean `git status`. A tracked file is never considered
    ignored by git — it is judged as usual.
    """
    try:
        base = root.resolve().relative_to(pe.REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return dirs, nodes  # root outside the repository (test override) — no .gitignore rules apply
    paths = sorted(dirs) + [n.rel for n in nodes]
    if not paths:
        return dirs, nodes
    res = subprocess.run(["git", "-C", str(pe.REPO_ROOT), "check-ignore", "--stdin", "-z"],
                         input="".join(f"{base}/{p}\0" for p in paths).encode("utf-8", "surrogateescape"),
                         capture_output=True)
    if res.returncode not in (0, 1):  # 1 means "nothing is ignored", not a failure
        raise pe.SourceError(f"git check-ignore → exit {res.returncode}: {res.stderr.decode(errors='replace').strip()}")
    ignored = {p[len(base) + 1:] for p in res.stdout.decode("utf-8", "surrogateescape").split("\0") if p}
    return {d for d in dirs if d not in ignored}, [n for n in nodes if n.rel not in ignored]


def check_switches(cat: Catalog) -> None:
    """The cut-over switches agree with each other.

    A kind moves into the catalog by two edits: `CATALOG_KINDS` (what is judged here) and the
    resolver glob (where `planning_entry check` and other readers get the kind from). One
    without the other means either a second source of truth or an entire stray kind directory.
    """
    where = "planning_entry.CATALOG_KINDS"
    catalog, migrated = tuple(pe.CATALOG_KINDS), tuple(pe.MIGRATED_KINDS)
    for k in catalog:
        if k not in migrated:
            cat.flag(where, "switch-mismatch", f"{k} is outside MIGRATED_KINDS")
    prefix = cat.root.name + "/"
    globs: dict[str, list[str]] = {}
    for ln in pe._resolver("--layout").splitlines():
        kind, _, glob = ln.partition("\t")
        globs.setdefault(kind, []).append(glob)
    for k in catalog:
        want = [f"{prefix}{k}/*.md"]
        if globs.get(k) != want:
            cat.flag(where, "switch-mismatch", f"resolver layout for {k}: {globs.get(k, [])}, expected {want}")
    for kind, gs in globs.items():
        if kind not in catalog and any(g.startswith(prefix) for g in gs):
            cat.flag(where, "switch-mismatch", f"the resolver reads {kind} from the catalog, but it is not in CATALOG_KINDS")


def scan_index(root: Path) -> tuple[set[str], list[Node]]:
    """Paths, mode and sha from the index; directories are derived from paths. The disk is not read."""
    try:
        base = root.resolve().relative_to(pe.REPO_ROOT.resolve()).as_posix()
    except ValueError:
        raise UsageError(f"--staged: catalog root {root} is outside the repository {pe.REPO_ROOT} — the index cannot see it") from None
    dirs: set[str] = set()
    nodes: list[Node] = []
    for rec in git("ls-files", "-s", "-z", "--", f":(literal){base}").split(b"\0"):
        if not rec:
            continue
        meta, _, path = rec.decode("utf-8", "surrogateescape").partition("\t")
        mode, sha, stage = meta.split(" ")
        if stage != "0":
            raise pe.SourceError(f"{path}: conflict stage {stage} in the index — no verdict")
        if not path.startswith(base + "/"):
            raise pe.SourceError(f"{path}: the catalog root in the index is not a directory")
        rel = path[len(base) + 1:]
        parts = rel.split("/")
        dirs.update("/".join(parts[:i]) for i in range(1, len(parts)))
        kind = "file" if mode in REGULAR_MODES else "symlink" if mode == "120000" else "other"
        nodes.append(Node(rel, kind, sha))
    return dirs, nodes


def add_record(cat: Catalog, node: Node, text: str) -> None:
    kind, name = node.rel.split("/")
    path = cat.path(node.rel)
    entries, violations = pe.parse(text, kind)
    for v in violations:
        if v.code != "no-entries":  # 0 entries is judged by entry-count below
            cat.flag(path, v.code, f"line {v.line}" + (f" {v.key}" if v.key else ""))
    if len(entries) != 1:
        cat.flag(path, "entry-count", f"entries {len(entries)}, expected 1")
        return
    entry = entries[0]
    if entry.slug != name[: -len(".md")]:
        cat.flag(path, "slug-filename", f"SLUG {entry.slug} != file name")
    if prev := cat.records.get(entry.slug):
        cat.flag(path, "slug-duplicate", f"{entry.slug} already in {prev.path}")
        return
    cat.records[entry.slug] = Record(entry.slug, kind, path, entry)


def check_links(cat: Catalog) -> None:
    for rec in cat.records.values():
        if rec.kind in EPIC_PROSE_KINDS and EPIC_PROSE.search(rec.entry.fields.get("Refs", "")):
            cat.flag(rec.path, "epic-link-prose", "Refs: epic link in prose — replace with `Parent: <SLUG>`")
        for key in pe.LINK_KEYS:
            if key not in rec.entry.fields:
                continue
            value = rec.entry.fields[key].strip()
            if not LINK_VALUE.fullmatch(value):
                cat.flag(rec.path, "link-malformed", f"{key}: {value!r}")
                continue
            rec.links[key] = value.split(", ")
            for target in rec.links[key]:
                if target == rec.slug:
                    cat.flag(rec.path, "link-self", f"{key}: {target}")
                elif target not in cat.records:
                    cat.flag(rec.path, "link-dangling", f"{key}: {target}")


def load(root: Path, staged: bool) -> Catalog:
    cat = Catalog(root)
    if staged:
        dirs, nodes = scan_index(root)
        cat.present = bool(nodes)
    else:
        if root.is_symlink() or (root.exists() and not root.is_dir()):
            raise pe.SourceError(f"{root}: the catalog root is not a directory")
        dirs, nodes = set(), []
        if root.exists():
            cat.present = True
            dirs, nodes = drop_ignored(root, *scan_disk(root))

    check_switches(cat)
    kinds = tuple(pe.CATALOG_KINDS)
    # "No catalog => nothing to check" holds only while nothing has moved into it. A kind from
    # CATALOG_KINDS with no files at all is a deleted registry, not emptiness (otherwise a
    # `git rm` of the whole catalog would pass the gate green).
    # `<kind>/.gitkeep` keeps an empty kind alive in git (a fresh project has no entries yet);
    # `git rm -r` of the kind removes it too, so the deleted-registry case is still caught.
    for k in kinds:
        if not any(n.rel.startswith(k + "/") for n in nodes):
            cat.flag(cat.path(k), "kind-missing", f"kind from CATALOG_KINDS has no files (add {k}/{KEEP_FILE} to an empty kind)")
    nodes = [n for n in nodes if not (n.rel.count("/") == 1 and n.rel.endswith("/" + KEEP_FILE))]
    for d in sorted(dirs):
        parts = d.split("/")
        if len(parts) == 1 and d not in kinds:
            cat.flag(cat.path(d), "stray-dir", "kind outside CATALOG_KINDS")
        elif len(parts) == 2 and parts[0] in kinds:
            cat.flag(cat.path(d), "stray-file", "subdirectory inside a kind directory")

    todo: list[Node] = []
    for node in nodes:
        parts = node.rel.split("/")
        if len(parts) == 1:
            if node.rel == ROOT_README and node.kind == "file":
                continue  # the catalog's own description, shipped by the planning template
            cat.flag(cat.path(node.rel), "stray-file", "file in the catalog root")
        elif parts[0] not in kinds or len(parts) > 2:
            continue  # the path is already covered by its directory violation (stray-dir / subdirectory)
        elif node.kind != "file":
            cat.flag(cat.path(node.rel), "stray-file", "symlink" if node.kind == "symlink" else "not a regular file")
        elif not parts[1].endswith(".md"):
            cat.flag(cat.path(node.rel), "stray-file", "not *.md")
        else:
            todo.append(node)

    blobs = pe.read_blobs([n.blob for n in todo]) if staged else {}
    for node in todo:
        try:
            raw = blobs[node.blob] if staged else (root / node.rel).read_bytes()
            text = raw.decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise pe.SourceError(f"{cat.path(node.rel)}: {exc}") from exc
        add_record(cat, node, text)
    check_links(cat)
    return cat


def cmd_validate(args: argparse.Namespace) -> int:
    root = catalog_root()
    cat = load(root, args.staged)
    for v in cat.violations:
        print(v)
    if not cat.present and not cat.violations:
        print(f"entry catalog is absent: {pe.display(root)} — nothing to check", file=sys.stderr)
        return 0
    print(f"entries {len(cat.records)}, violations {len(cat.violations)}", file=sys.stderr)
    return 1 if cat.violations else 0


def load_whole() -> Catalog | None:
    """The catalog for a query, or None: a partial answer over a broken catalog is indistinguishable from a full one — refuse instead."""
    cat = load(catalog_root(), staged=False)
    if cat.violations:
        print(f"plan: catalog is not intact ({len(cat.violations)} violations) — no answer, see plan.py validate",
              file=sys.stderr)
        return None
    return cat


def cmd_list(args: argparse.Namespace) -> int:
    """Select catalog entries by kind x liveness x tags x text. Zero rows on an intact catalog is a trustworthy zero."""
    kinds = tuple(pe.CATALOG_KINDS)
    if unknown := [k for k in args.kind if k not in kinds]:
        raise UsageError(f"list: unknown kind {', '.join(unknown)}; allowed: {', '.join(kinds)}")
    try:
        match = re.compile(args.match) if args.match is not None else None
    except re.error as exc:
        raise UsageError(f"list: --match does not compile: {exc}") from None
    cat = load_whole()
    if cat is None:
        return 1
    # A tag is hierarchical: `--tag Drawing` takes `Drawing/Sub`, but `--tag ML` does not take `[ML+Extra]`.
    rows = sorted((r for r in cat.records.values()
                   if (not args.kind or r.kind in args.kind)
                   and (args.live is None or r.entry.live == args.live)
                   and all(any(t == want or t.startswith(want + "/") for t in r.entry.tags) for want in args.tag)
                   and (match is None or match.search(r.entry.text))),
                  key=lambda r: (r.kind, r.slug))
    if args.json:
        print(json.dumps({"schemaVersion": SCHEMA_VERSION, "command": "list", "result": [r.brief() for r in rows]},
                         ensure_ascii=False, indent=2))
        return 0
    for r in rows:
        print(f"{r.slug}\t{r.kind}\t{r.status or '-'}\t{''.join(f'[{t}]' for t in r.entry.tags)}\t{r.title[:90]}")
    return 0


def cmd_query(args: argparse.Namespace) -> int:
    cat = load_whole()
    if cat is None:
        return 1
    rec = cat.records.get(args.slug)
    if rec is None:
        raise UsageError(f"no entry {args.slug} in catalog {pe.display(cat.root)}")

    if args.cmd == "show":
        result: object = {**rec.brief(), "links": {k: rec.links.get(k, []) for k in pe.LINK_KEYS},
                          "fields": {k: v.strip() for k, v in rec.entry.fields.items()}}
        rows = [rec]
    else:
        if args.cmd == "children":
            # `--transitive`: closure over `Parent` — children of an epic's slice entry belong to the
            # epic although they carry no `Parent` on the epic itself (reachability rule). `seen` breaks cycles.
            seen, frontier = set(), {rec.slug}
            while frontier:
                found = {r.slug for r in cat.records.values()
                         if r.slug not in seen and frontier & set(r.links.get("Parent", []))} - {rec.slug}
                seen |= found
                frontier = found if args.transitive else set()
            rows = [cat.records[s] for s in seen]
        else:
            rows = [cat.records[t] for t in rec.links.get("BlockedBy", []) if cat.records[t].status != "done"]
        rows.sort(key=lambda r: r.slug)
        result = [r.brief() for r in rows]

    if args.json:
        print(json.dumps({"schemaVersion": SCHEMA_VERSION, "command": args.cmd, "result": result},
                         ensure_ascii=False, indent=2))
        return 0
    for r in rows:
        print(f"{r.slug}\t{r.status or '-'}\t{r.title[:90]}")
    if args.cmd == "show":
        print(f"# {rec.path}\n{rec.entry.text}")
    return 0


def cmd_dedup(args: argparse.Namespace) -> int:
    # Not through `git()`: its failure is SourceError => 3, while an unresolvable `--base` is a usage error => 2.
    for cmd in (["rev-parse", "--verify", "--quiet", f"{args.base}^{{commit}}"], ["merge-base", "HEAD", args.base]):
        res = subprocess.run(["git", "-C", str(pe.REPO_ROOT), *cmd], capture_output=True, text=True)
        if res.returncode != 0:
            raise UsageError(f"dedup: git {' '.join(cmd)} → exit {res.returncode} {res.stderr.strip()}")
    # Imported here, not in the header: an import at the top would turn every subcommand into
    # exit 3 when dedup.py is unavailable. An import failure is caught by `main()` => 3.
    import dedup

    return dedup.run(res.stdout.strip(), args.base)


def _epics():
    # Lazy import for the same reason as `dedup`.
    import plan_epics

    return plan_epics


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="File-per-entry planning catalog")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("validate", help="catalog integrity gate")
    p.add_argument("--staged", action="store_true", help="judge the index, not the working tree")
    p.set_defaults(func=cmd_validate)
    p = sub.add_parser("list", help="select catalog entries (TSV slug kind status tags title)")
    p.add_argument("--kind", action="append", default=[], help="catalog kind (repeatable; default all)")
    live = p.add_mutually_exclusive_group()
    live.add_argument("--live", dest="live", action="store_const", const=True, default=None, help="live entries only")
    live.add_argument("--dead", dest="live", action="store_const", const=False, help="finished entries only")
    p.add_argument("--tag", action="append", default=[], help="header tag or its prefix `T/` (repeatable, AND)")
    p.add_argument("--match", help="Python regex over the entry text")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_list)
    for name in ("show", "children", "blockers"):
        p = sub.add_parser(name)
        p.add_argument("slug")
        p.add_argument("--json", action="store_true")
        if name == "children":
            p.add_argument("--transitive", action="store_true", help="all descendants along the Parent chain")
        p.set_defaults(func=cmd_query)
    p = sub.add_parser("dedup", help="duplicate candidates among the branch's new entries (warning)")
    p.add_argument("--base", default=f"origin/{sk_config.integration_branch()}",
                   help="integration branch ref (default origin/<integration_branch>)")
    p.set_defaults(func=cmd_dedup)
    p = sub.add_parser("close", help="remove closed entries (git rm) and print the start of the DONE line with the epic")
    p.add_argument("slugs", nargs="+")
    p.add_argument("--date", help="date of the DONE line (default today)")
    p.add_argument("--dry-run", action="store_true", help="only print the line, do not remove files")
    p.set_defaults(func=lambda a: _epics().cmd_close(a))
    p = sub.add_parser("stats", help="closures per epic for a month and entries open now (`plan_epics.py`)")
    p.add_argument("--month", help="YYYY-MM for the table (default current)")
    p.add_argument("--json", action="store_true", help="all journal months — for a dashboard")
    p.set_defaults(func=lambda a: _epics().cmd_stats(a))

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except UsageError as exc:
        print(f"plan: {exc}", file=sys.stderr)
        return 2
    except pe.SourceError as exc:
        print(f"plan: {exc}", file=sys.stderr)
        return 3
    except Exception as exc:  # noqa: BLE001 — an exception means "no verdict", not "integrity violated"
        print(f"plan: no verdict — {type(exc).__name__}: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
