#!/usr/bin/env python3
"""planning_entry.py - the canonical entry form of the planning registries and the single place that parses it.

WHY. The `Status` field of one and the same entry used to be read by four consumers with
four regexes, and they diverged silently: one inbox script did not see the form `  - **Status**:`
(0 of 22 unblocked entries), a writer did not find the field and inserted a second `Status`.
Each consumer was "right" relative to its own copy of the rule. The cure is one entry form,
one parser, and a gate that rejects everything that is not canon.

Canon (kinds from `migrated_kinds()`):
  - the header is a line matching `planning-source.sh --canon` for the kind, with >= `min_tags`
    bracket tags (`KIND_SHAPE`) plus a slug;
  - a field is `^  <Key>: <value>` (exactly two spaces, no list marker, no bold); the value
    continues on the following lines up to the next field, entry header, or markdown heading
    `## `...`###### ` (a `### Epic:` heading closes the entry instead of sticking to it);
  - `Status` - the first alphabetic token is in the kind's `status_enum`, the rest is a free
    tail; an entry is alive (`live`) iff the token is not in the kind's `terminal`; an entry
    without `Status` is alive;
  - link fields `LINK_KEYS` are optional; their integrity is judged by `plan.py`, not by this module.

The module accepts ONE form of a field. A linter that accepts both forms legalizes the
divergence it was created against.

Usage:
  planning_entry.py list <kind> [--json]
  planning_entry.py list --kind K --path FILE [--json]   - `--json`: entry line + `fields` (whole values)
  planning_entry.py check [--staged] [<kind>...]      - without a kind judges exactly migrated_kinds()
  planning_entry.py check --kind K --path FILE
  planning_entry.py normalize <kind> | --kind K --path FILE

Exit codes: 0 - clean | 1 - form violations (`file:line code [key]`) | 2 - usage |
3 - source not read (resolver failure, 0 entries on a non-empty file).
3 is not 0: "could not read" is not "read, clean".
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import sk_config  # noqa: E402

REPO_ROOT = sk_config.repo_root()
RESOLVER = SCRIPT_DIR / "planning-source.sh"

# Link fields of an entry: the value is `SLUG(, SLUG)*`, the target is looked up in the entry catalog (`plan.py`).
# They are registered in `KIND_FIELDS` and not read "as is": an unknown key makes `parse`
# silently glue the line to the previous field.
LINK_KEYS: tuple[str, ...] = ("Parent", "BlockedBy", "DuplicateOf")

# Fields per kind: (required - exactly one each, optional - at most one each).
KIND_FIELDS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "bugs": (("Title", "Problem", "Impact", "Fix", "Refs", "Status"), ("Verify", *LINK_KEYS)),
    # BACKLOG - requests of varying maturity: no required fields, the vocabulary comes from a corpus measurement.
    "backlog": ((), ("Title", "Problem", "Fix", "Refs", "Status", "Impact", "DoD", "Acceptance",
                     "Anti-patterns to resist", "Verify", "Context", "Trigger", "Note", "Why",
                     "Deadline", "Blocked-by", *LINK_KEYS)),
    # TECH-DEBT - shape from a corpus measurement: no required fields (many entries have no Status);
    # `Trigger` is not registered - it lives inside the Status value.
    "tech-debt": ((), ("Title", "Problem", "Impact", "Fix", "Refs", "Status", "Verify", "Context",
                       "Acceptance", *LINK_KEYS)),
    # EPICS - the epic register: goal, status and review question; children are linked by their `Parent`, not by prose.
    "epics": (("Title", "Status", "Refs", "Review"), ("Last reviewed", "Next review", "Context", "Note",
                                                       *LINK_KEYS)),
}


class Shape(NamedTuple):
    min_tags: int               # at least this many bracket tags in the header
    status_enum: frozenset[str]  # allowed `Status` tokens
    terminal: frozenset[str]     # tokens at which the entry is not alive (`Entry.live`)


_BUGS_STATUS = frozenset({"open", "blocked", "deferred", "done"})
_BACKLOG_TERMINAL = frozenset({"done", "tombstone", "withdrawn", "moved", "rejected", "closed"})
# Entry shape per kind.
KIND_SHAPE: dict[str, Shape] = {
    "bugs": Shape(4, _BUGS_STATUS, frozenset({"done"})),
    "backlog": Shape(3, _BUGS_STATUS | _BACKLOG_TERMINAL | {"registry"}, _BACKLOG_TERMINAL),
    "tech-debt": Shape(4, _BUGS_STATUS, frozenset({"done"})),
    # Header `- [Epic][<Stream>] SLUG`; closing is `closed` + `git mv` of the charter into archive/.
    "epics": Shape(2, frozenset({"open", "closed"}), frozenset({"closed"})),
}

# The single switch: the gate (`check` without arguments) judges by canon only these kinds.
# Other corpora live in their old form until their own slices.
MIGRATED_KINDS: tuple[str, ...] = ("bugs", "backlog", "epics", "tech-debt")

# Switch of the "file per entry" layout: kinds whose entries live in the catalog
# `planning-source.sh --catalog-root`/<kind>/<SLUG>.md. Invariant: a subset of MIGRATED_KINDS,
# and the resolver layout for the kind is exactly `<catalog>/<kind>/*.md`; both are judged by
# `plan.py validate` (`switch-mismatch`), switches must not be flipped one at a time.
CATALOG_KINDS: tuple[str, ...] = ("bugs", "backlog", "epics", "tech-debt")

# The SLUG form is one for the header and for the link-field values (`plan.py` builds
# `LINK_VALUE` from it): a second copy would diverge at the first alphabet extension.
SLUG_PATTERN = r"[A-Z0-9][A-Z0-9-]*"

# A markdown heading closes an entry - one boundary decision for `parse` and `normalize`.
# Closing only on `## ` would let `### Epic:` and a preamble stick to the previous entry.
HEADING = re.compile(r"^#{2,6} ")
STATUS_TOKEN = re.compile(r"[^\W\d_]+")
# Header tag - the single copy of the rule (`Entry.tags`); canon excludes `]` inside a tag.
TAG = re.compile(r"\[([^\]]+)\]")


def trigger_is_ready(value: str) -> bool:
    """The condition is lifted iff the value OPENS with the word ready: `CEO ready` and `fix X` are conditions."""
    m = STATUS_TOKEN.match(value.strip())
    return m is not None and m.group(0) == "ready"


class SourceError(Exception):
    """The source was not read - no verdict was reached (exit 3)."""


@dataclass
class Violation:
    line: int
    code: str
    key: str = ""

    def render(self, fname: str) -> str:
        return f"{fname}:{self.line} {self.code}" + (f" {self.key}" if self.key else "")


@dataclass
class Entry:
    slug: str
    line: int
    text: str
    fields: dict[str, str] = field(default_factory=dict)
    status_token: str = ""
    kind: str = "bugs"

    @property
    def pullable(self) -> bool:
        """An executor may take the entry iff it is open and `Trigger:` is lifted. An entry
        with a condition is alive (`live`) but not executable."""
        return self.status_token == "open" and all(trigger_is_ready(v) for v in self._trigger_values())

    def _trigger_values(self) -> list[str]:
        """Condition values from the two forms of the corpus: the `Status` tail and a line of its own.

        Reads `text`, not `fields`: in tech-debt/bugs `Trigger` is not registered, and its line
        is glued to the previous field. The label is stripped (`- `, `**`) so that all readers
        see the same thing; `Status` is the first line of the value."""
        values: list[str] = []
        seen: set[str] = set()
        for ln in self.text.split("\n")[1:]:
            key, sep, value = ln.strip().partition(":")
            label = key.strip().removeprefix("- ").replace("**", "").strip().lower()
            if not sep or label not in ("status", "trigger") or label in seen:
                continue
            seen.add(label)
            norm = value.replace("**", "").strip().lower()
            if label == "trigger":
                values.append(norm)
            elif "trigger:" in norm:
                values.append(norm.split("trigger:", 1)[1])
        return values

    @property
    def closed(self) -> bool:
        """A request to close (`Status: done`); a cleanup step checks it against the DONE journal.

        NOT "the entry is dead": `tombstone`/`withdrawn`/... in backlog give `closed == False` -
        they must not be removed. Dead iff `not live`."""
        return self.status_token == "done"

    @property
    def live(self) -> bool:
        """The entry is alive iff the `Status` token is not terminal for the kind; without `Status` - alive."""
        return self.status_token not in KIND_SHAPE[self.kind].terminal

    @property
    def tags(self) -> list[str]:
        """Bracket tags of the header in order, without brackets: `- [Medium][Drawing][main] SLUG` =>
        `["Medium", "Drawing", "main"]`. The slug contains no brackets, so the whole first line is scanned."""
        return TAG.findall(self.text.split("\n", 1)[0])


def _resolver(*args: str) -> str:
    try:
        res = subprocess.run(["bash", str(RESOLVER), *args], capture_output=True, text=True)
    except OSError as exc:
        raise SourceError(f"resolver failed to start: {exc}") from exc
    if res.returncode != 0:
        raise SourceError(f"planning-source.sh {' '.join(args)} -> exit {res.returncode}: {res.stderr.strip()}")
    return res.stdout


@lru_cache(maxsize=None)
def header_re(kind: str) -> re.Pattern[str]:
    """The header regex belongs to the resolver, not to a copy here (a copy is the mechanism of divergence)."""
    for ln in _resolver("--canon").splitlines():
        k, _, ere = ln.partition("\t")
        if k == kind and ere:
            return re.compile(ere)
    raise SourceError(f"kind '{kind}' has no header canon in planning-source.sh --canon")


@lru_cache(maxsize=None)
def header_shape(kind: str) -> re.Pattern[str]:
    """Canonical header beyond the resolver regex: >= `min_tags` tags and the slug as the last word."""
    return re.compile(rf"^- (?:\[[^\]]+\]){{{KIND_SHAPE[kind].min_tags},}} ({SLUG_PATTERN})$")


@lru_cache(maxsize=None)
def _layout() -> tuple[tuple[str, str], ...]:
    """Resolver layout - one call per process. The `kind_for` cache is keyed by file name,
    and with a catalog every one of hundreds of files would start the resolver anew."""
    pairs = (ln.partition("\t") for ln in _resolver("--layout").splitlines())
    return tuple((k, glob) for k, _, glob in pairs if glob)


def kind_for(name: str) -> str | None:
    """Kind of a file by the resolver layout (`name` is a path relative to the planning dir)."""
    for k, glob in _layout():
        if fnmatch.fnmatch(name, glob):
            return k
    return None


def migrated_kinds() -> tuple[str, ...]:
    return MIGRATED_KINDS


def catalog_kinds() -> tuple[str, ...]:
    return CATALOG_KINDS


def strip_html_comments(text: str) -> str:
    """Cut <!-- ... --> while keeping line numbering.

    A `<!--` in inline code is a quotation, not a comment: an entry may write `` `<!--`/`-->` ``
    in `Title`, and a greedy cut would swallow the whole next `Problem` line.
    """
    return re.sub(r"(?<!`)<!--.*?-->", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.DOTALL)


def _key_patterns(kind: str) -> tuple[tuple[str, ...], tuple[str, ...], re.Pattern[str], re.Pattern[str]]:
    required, optional = KIND_FIELDS[kind]
    keys = "|".join(required + optional)
    canon = re.compile(rf"^  ({keys}): ?(.*)$")
    # Any variant of a known key: indent, list marker, bold before/after, `:` inside bold.
    anyform = re.compile(rf"^\s*(?:- )?\**\s*({keys})\**\s*:")
    return required, optional, canon, anyform


def parse(text: str, kind: str) -> tuple[list[Entry], list[Violation]]:
    """Parse the text of a corpus. Pure: reads no files, resolves no path."""
    if kind not in KIND_FIELDS:
        raise ValueError(f"kind '{kind}' is not described in KIND_FIELDS")
    required, optional, canon, anyform = _key_patterns(kind)
    head, shape, status_enum = header_re(kind), header_shape(kind), KIND_SHAPE[kind].status_enum
    lines = strip_html_comments(text).split("\n")

    entries: list[Entry] = []
    violations: list[Violation] = []
    cur: Entry | None = None
    cur_key = ""
    counts: dict[str, list[int]] = {}

    def close() -> None:
        if cur is None:
            return
        for k in required:
            if k not in counts:
                violations.append(Violation(cur.line, "field-missing", k))
        for k, at in counts.items():
            for ln in at[1:]:
                violations.append(Violation(ln, "field-duplicate", k))
        if "Status" in cur.fields:
            # The token opens the value: `open.`/`open,`/`open (...)` => open; `**open**` is not canon.
            if m := STATUS_TOKEN.match(cur.fields["Status"].lstrip()):
                cur.status_token = m.group(0).lower()
            if cur.status_token not in status_enum:
                violations.append(Violation(counts["Status"][0], "status-token-invalid", "Status"))
        cur.text = cur.text.rstrip("\n")
        entries.append(cur)

    for i, ln in enumerate(lines, 1):
        if ln.startswith("- ["):
            close()
            cur, cur_key, counts = None, "", {}
            if head.match(ln) and (hm := shape.match(ln)):
                cur = Entry(slug=hm.group(1), line=i, text=ln + "\n", kind=kind)
            else:
                violations.append(Violation(i, "header-noncanonical"))
            continue
        if HEADING.match(ln):
            close()
            cur, cur_key, counts = None, "", {}
            continue
        if cur is None:
            continue
        cur.text += ln + "\n"
        if m := canon.match(ln):
            cur_key = m.group(1)
            counts.setdefault(cur_key, []).append(i)
            if len(counts[cur_key]) == 1:
                cur.fields[cur_key] = m.group(2)
            continue
        if m := anyform.match(ln):
            violations.append(Violation(i, "field-noncanonical", m.group(1)))
            continue
        if cur_key and len(counts[cur_key]) == 1:
            cur.fields[cur_key] += "\n" + ln
    close()

    if not entries and text.strip():
        violations.append(Violation(1, "no-entries"))
    return entries, violations


def normalize(text: str, kind: str, fname: str) -> str:
    """Field labels -> canon. Idempotent; does not touch the content of entries.

    `  - **Key**: ` -> `  Key: `; a nested `    Verify:` / `    **Verify**:` is lifted into a field,
    only if the entry has no `Verify` field yet - otherwise the lift would create a duplicate, and then stop.
    """
    required, optional, _, _ = _key_patterns(kind)
    keys = "|".join(required + optional)
    bold = re.compile(rf"^  - \*\*({keys})\*\*: ?")
    nested_verify = re.compile(r"^    \**Verify\**: ?")
    has_verify = re.compile(r"^  (?:- \*\*)?Verify(?:\*\*)?: ")
    head = header_re(kind)

    raw = text.split("\n")
    clean = strip_html_comments(text).split("\n")
    out = list(raw)
    start: int | None = None

    def flush(end: int) -> None:
        if start is None:
            return
        block = range(start, end)
        verify_field = any(has_verify.match(clean[j]) for j in block)
        for j in block:
            if clean[j] != raw[j]:
                continue  # a line inside an HTML comment
            if m := bold.match(raw[j]):
                out[j] = f"  {m.group(1)}: " + raw[j][m.end():]
            elif m := nested_verify.match(raw[j]):
                if verify_field:
                    raise SourceError(f"{fname}:{j + 1} nested Verify in an entry that already has a Verify field - cannot lift")
                out[j] = "  Verify: " + raw[j][m.end():]

    for i, ln in enumerate(clean):
        if ln.startswith("- [") or HEADING.match(ln):
            flush(i)
            start = i + 1 if ln.startswith("- [") and head.match(ln) else None
    flush(len(clean))
    return "\n".join(out)


def sources(kind: str) -> list[Path]:
    return [Path(p) for p in _resolver(kind, "sources").splitlines() if p]


def display(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def read_blobs(objs: list[str]) -> dict[str, bytes]:
    """Objects (`<sha>` or `:<path>` of the index) in one `git cat-file --batch`.

    The answer to a request is `<sha> blob <size>\\n<bytes>\\n` or `<obj> missing\\n`. A truncated
    answer (git died midway) is a refusal at the first unread object, not a partial dictionary:
    otherwise the gate would judge a subset of the corpus and silently go green.
    """
    if not objs:
        return {}
    res = subprocess.run(["git", "-C", str(REPO_ROOT), "cat-file", "--batch"],
                         input="".join(o + "\n" for o in objs).encode(), capture_output=True)
    out = res.stdout
    blobs: dict[str, bytes] = {}
    pos = 0
    for obj in objs:
        name = obj[1:] if obj.startswith(":") else obj
        nl = out.find(b"\n", pos)
        if nl < 0:
            raise SourceError(f"{name}: git cat-file answer truncated (exit {res.returncode}: "
                              f"{res.stderr.decode(errors='replace').strip()})")
        header = out[pos:nl].decode(errors="replace")
        if header.endswith(" missing"):
            raise SourceError(f"{name}: not in the index")
        parts = header.split(" ")
        if len(parts) != 3 or parts[1] != "blob" or not parts[2].isdigit():
            raise SourceError(f"{name}: not a blob in the index ({header})")
        end = nl + 1 + int(parts[2])
        if end + 1 > len(out):
            raise SourceError(f"{name}: git cat-file answer truncated at the blob body")
        blobs[obj] = out[nl + 1:end]
        pos = end + 1
    return blobs


def read_text(path: Path, staged: bool, blobs: dict[str, bytes] | None = None) -> str:
    """Source text; with `staged` - from `blobs` (a `read_blobs` batch), otherwise by a separate request."""
    if not staged:
        try:
            return path.read_text(encoding="utf-8")
        except OSError as exc:
            raise SourceError(f"{path}: {exc}") from exc
    # `--staged` judges the index blob, not the disk: the gate trigger is the staged set, and
    # the oracle must match it.
    obj = f":{display(path)}"
    raw = (blobs if blobs is not None else read_blobs([obj]))[obj]
    try:
        # Line endings as with a plain `git show` with `text=True`: parity is held by code, not by data.
        return raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError as exc:
        raise SourceError(f"{display(path)}: {exc}") from exc


def targets(args: argparse.Namespace, kinds: list[str]) -> list[tuple[str, Path]]:
    if args.path:
        if not args.kind:
            print("planning_entry: --path requires --kind", file=sys.stderr)
            raise SystemExit(2)
        return [(args.kind, Path(args.path))]
    return [(k, p) for k in kinds for p in sources(k)]


def check_kind(kind: str) -> str:
    if kind not in KIND_FIELDS:
        print(f"planning_entry: kind '{kind}' is not described (known: {', '.join(KIND_FIELDS)})", file=sys.stderr)
        raise SystemExit(2)
    return kind


def cmd_check(args: argparse.Namespace) -> int:
    kinds = [check_kind(k) for k in args.kinds] if args.kinds else list(migrated_kinds())
    if not kinds and not args.path:
        return 0  # nothing to judge: no corpus is migrated yet
    n_entries = n_viol = 0
    failed_read = False
    pairs = targets(args, kinds)
    # The whole staged set in one batch: a `git show` per file would cost ~17 ms x 690.
    blobs = read_blobs([f":{display(p)}" for _, p in pairs]) if args.staged else None
    for kind, path in pairs:
        entries, violations = parse(read_text(path, args.staged, blobs), check_kind(kind))
        n_entries += len(entries)
        for v in violations:
            if v.code == "no-entries":
                failed_read = True
                print(f"{display(path)}: 0 entries in a non-empty file - source not read", file=sys.stderr)
                continue
            n_viol += 1
            print(v.render(display(path)))
    print(f"{n_entries} entries, {n_viol} violations", file=sys.stderr)
    if failed_read:
        return 3
    return 1 if n_viol else 0


def cmd_list(args: argparse.Namespace) -> int:
    kinds = [check_kind(args.kind_pos)] if args.kind_pos else []
    if not kinds and not args.path:
        print("planning_entry list: need <kind> or --kind K --path F", file=sys.stderr)
        return 2
    rows = []
    for kind, path in targets(args, kinds):
        entries, _ = parse(read_text(path, False), check_kind(kind))
        rows += [{"slug": e.slug, "file": display(path), "line": e.line, "token": e.status_token,
                  "pullable": e.pullable, "closed": e.closed, "live": e.live,
                  "fields": {k: v.strip() for k, v in e.fields.items()}} for e in entries]
    if not rows:
        print("planning_entry list: 0 entries - source not read", file=sys.stderr)
        return 3
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        for r in rows:
            print(f"{r['file']}:{r['line']}\t{r['token'] or '-'}\t{r['slug']}")
    return 0


def cmd_normalize(args: argparse.Namespace) -> int:
    kinds = [check_kind(args.kind_pos)] if args.kind_pos else []
    if not kinds and not args.path:
        print("planning_entry normalize: need <kind> or --kind K --path F", file=sys.stderr)
        return 2
    plan = []
    for kind, path in targets(args, kinds):
        text = read_text(path, False)
        plan.append((path, text, normalize(text, check_kind(kind), display(path))))
    # Write only after all files are normalized: a stop on one file leaves no half-migration.
    for path, before, after in plan:
        if after != before:
            path.write_text(after, encoding="utf-8")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Canonical entry form of the planning registries")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("check", help="form gate")
    p.add_argument("kinds", nargs="*")
    p.add_argument("--staged", action="store_true", help="judge the index blob, not the working tree")
    p.set_defaults(func=cmd_check)

    for name, func in (("list", cmd_list), ("normalize", cmd_normalize)):
        p = sub.add_parser(name)
        p.add_argument("kind_pos", nargs="?", metavar="kind")
        if name == "list":
            p.add_argument("--json", action="store_true")
        p.set_defaults(func=func)

    for p in sub.choices.values():
        p.add_argument("--kind", help="kind of the file given by --path")
        p.add_argument("--path", help="judge one file instead of the resolver sources")

    args = ap.parse_args()
    if args.kind:
        check_kind(args.kind)
    try:
        return args.func(args)
    except SourceError as exc:
        print(f"planning_entry: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
