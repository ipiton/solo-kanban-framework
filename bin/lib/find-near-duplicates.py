#!/usr/bin/env python3
"""find-near-duplicates.py - find planning entries that retell each other.

WHY. The rule "before writing an entry, search for an existing one BY MEANING, not by slug -
a slug detector is blind to aliases" is declarative text, i.e. it is enforced by the agent's
diligence and nothing else. This script gives the same rule a mechanical form: coverage by
12-word shingles finds a pair whose slug AND heading wording do not match.

THIS IS A REPORT, NOT A GATE. On a live corpus the method yields few pairs above the
threshold and only some of them are real duplicates. With that density a blocking check on
every commit would earn false positives and the right to be bypassed. So the exit code is
ALWAYS 0, and the script is worth running occasionally - when revising the backlog or
sorting debt, not from a pre-commit hook.

SECOND CONSUMER - `dedup.py` (`sk-dedup`, a warning at finalize). It loads this file via
`importlib` and takes `parse_text`, `find_pairs`, `SHINGLE_SIZE`, `MIN_SHINGLES`, `MAX_DF`:
an implicit API, renaming or changing a signature breaks the lexical axis of `dedup`.

WHY SHINGLES, NOT VECTORS. Shingles need no model, index or network, run in seconds and give
a REPRODUCIBLE number that can be re-measured later by the same run.

THE SLUG HERE IS A REPORT LABEL, NOT A MATCHING KEY. Entry bodies are compared; slug
extraction only affects the readability of an output line. Every side of a pair is also
printed as `file:line`, which is always unambiguous.

KNOWN LIMITS (not defects, the scope of the predicate):
  * A pair inside one file and a pair between files are not told apart.
  * Entries shorter than MIN_SHINGLES distinct shingles are not judged at all: on a two-line
    body a 25% coverage is reached by a chance match of a boilerplate phrase.
  * Shingles occurring in more than MAX_DF entries are dropped from the index as boilerplate.
    This lowers the coverage of both sides of a pair symmetrically, so it does not shift the
    threshold, but the absolute number of shared shingles in the output is understated.
  * The script finds a retelling of TEXT. Two entries about one subject written in different
    words it will not find - a limit of the method, not of the settings.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

# The canon module lives next door; the catalog globs are taken from the resolver through it.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import planning_entry  # noqa: E402
import sk_config  # noqa: E402

# Shingle length in words. 12 is the donor's value; a shorter length (8) gives noise from
# common boilerplate phrases, a longer one (16) loses a retelling with reordering.
SHINGLE_SIZE = 12

# Entries with fewer distinct shingles are not judged (see "Known limits").
MIN_SHINGLES = 20

# A shingle occurring in more than this many entries is treated as boilerplate.
MAX_DF = 12

# File-per-entry catalogs added to the corpus by the resolver's globs.
CATALOG_SOURCES = ("bugs", "backlog", "tech-debt")

ENTRY_HEADER = re.compile(r"^- \[")
# Unicode letters and digits, no underscore: tokenisation does not depend on the language.
WORD = re.compile(r"[^\W_]+")


class Entry:
    """One planning entry: address, report label and the set of shingles."""

    __slots__ = ("label", "path", "line", "shingles")

    def __init__(self, label: str, path: str, line: int, shingles: set[str]) -> None:
        self.label = label
        self.path = path
        self.line = line
        self.shingles = shingles

    @property
    def where(self) -> str:
        return f"{self.path}:{self.line}"


def label_of(header: str) -> str:
    """Report label of an entry - the last token of the header.

    Deliberately naive: the `file:line` address is printed next to it and stays right even
    when the label is a prose tail.
    """
    tokens = header.rstrip().split()
    return tokens[-1] if tokens else "?"


def shingles_of(text: str, size: int) -> set[str]:
    words = WORD.findall(text.lower())
    if len(words) < size:
        return set()
    return {" ".join(words[i : i + size]) for i in range(len(words) - size + 1)}


def parse_entries(path: Path, root: Path, size: int) -> list[Entry]:
    """Parse a planning file into entries (read from disk + `parse_text`)."""
    try:
        rel = str(path.relative_to(root))
    except ValueError:
        # A file outside the root (given by an absolute path) is printed as is.
        rel = str(path)
    return parse_text(path.read_text(encoding="utf-8"), rel, size)


def parse_text(text: str, rel: str, size: int) -> list[Entry]:
    """Parse the text of a planning file into entries; `rel` is the address for the report.

    Separate from reading the file so that git blobs can be judged without temporary files
    (`dedup.py`). The entry body is the header plus the INDENTED lines that follow. A line
    without indentation (a section header, prose between entries, a separator) closes the
    entry: otherwise section text would be attributed to the previous entry and inflate its
    coverage.
    """
    entries: list[Entry] = []
    header: str | None = None
    header_line = 0
    body: list[str] = []

    def flush() -> None:
        if header is None:
            return
        shingles = shingles_of(header + " " + " ".join(body), size)
        entries.append(Entry(label_of(header), rel, header_line, shingles))

    for number, raw in enumerate(text.splitlines(), start=1):
        if ENTRY_HEADER.match(raw):
            flush()
            header, header_line, body = raw, number, []
        elif header is not None:
            if raw.startswith((" ", "\t")):
                body.append(raw)
            elif raw.strip() == "":
                continue  # a blank line inside an entry breaks the list but not the topic
            else:
                flush()
                header, body = None, []
    flush()
    return entries


def find_pairs(entries: list[Entry], threshold: float, max_df: int):
    """Duplicate candidates through an inverted index over shingles.

    The measure is containment relative to the SMALLER entry: `shared / min(|A|, |B|)`. Not
    Jaccard: a short entry fully retold inside a long one is a real duplicate, and Jaccard
    would drown it in the denominator.
    """
    index: dict[str, list[int]] = defaultdict(list)
    for i, entry in enumerate(entries):
        for shingle in entry.shingles:
            index[shingle].append(i)

    shared: dict[tuple[int, int], int] = defaultdict(int)
    for ids in index.values():
        if len(ids) > max_df:
            continue
        for a in range(len(ids)):
            for b in range(a + 1, len(ids)):
                shared[(ids[a], ids[b])] += 1

    found = []
    for (a, b), count in shared.items():
        cov_a = count / len(entries[a].shingles)
        cov_b = count / len(entries[b].shingles)
        best = max(cov_a, cov_b)
        if best >= threshold:
            found.append((best, cov_a, cov_b, count, a, b))
    found.sort(key=lambda row: row[0], reverse=True)
    return found, len(index)


def catalog_files(root: Path) -> list[Path]:
    """Catalog files by the resolver's globs, expanded from `root`.

    A resolver failure and an empty catalog are a warning on stderr, not a traceback: the
    contract of the script is exit code 0 always, but it may not silently narrow the corpus.
    """
    base = root / sk_config.planning_rel(root)
    try:
        globs = [g for k, g in planning_entry._layout() if k in CATALOG_SOURCES]
    except planning_entry.SourceError as exc:
        print(f"WARNING: catalog layout not obtained ({exc}) - catalogs {CATALOG_SOURCES} are not judged",
              file=sys.stderr)
        return []
    files = sorted({p for g in globs for p in base.glob(g)})
    if not files:
        print(f"WARNING: catalogs {CATALOG_SOURCES} are empty for the globs {globs} - corpus without them",
              file=sys.stderr)
    return files


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Report on planning entries that retell each other. "
        "The exit code is always 0 - this is a report, not a gate.",
    )
    parser.add_argument("files", nargs="*", type=Path,
                        help="planning files; by default the entry catalogs (bugs, backlog, tech-debt)")
    parser.add_argument("--root", type=Path, default=None,
                        help="repository root (default: the repository of $CLAUDE_PROJECT_DIR or the cwd)")
    parser.add_argument("--min-coverage", type=float, default=0.25, metavar="X",
                        help="coverage threshold of the smaller entry, a fraction (default 0.25)")
    parser.add_argument("--shingle-size", type=int, default=SHINGLE_SIZE, metavar="N",
                        help=f"shingle length in words (default {SHINGLE_SIZE})")
    parser.add_argument("--max-df", type=int, default=MAX_DF, metavar="N",
                        help=f"in how many entries a shingle counts as boilerplate (default {MAX_DF})")
    parser.add_argument("--top", type=int, default=25, metavar="N",
                        help="how many pairs to print (0 - all)")
    args = parser.parse_args()

    root = args.root or sk_config.repo_root()
    if args.root is not None:
        # The resolver must read the same planning dir as this script.
        os.environ["SOLO_KANBAN_PLANNING_DIR"] = str(sk_config.planning_dir(root))
    targets = args.files or catalog_files(root)

    entries: list[Entry] = []
    missing: list[Path] = []
    for target in targets:
        path = target if target.is_absolute() else root / target
        if not path.is_file():
            missing.append(target)
            continue
        entries.extend(parse_entries(path, root, args.shingle_size))

    if missing:
        for path in missing:
            print(f"WARNING: file does not exist, skipped: {path}", file=sys.stderr)

    total = len(entries)
    judged = [e for e in entries if len(e.shingles) >= MIN_SHINGLES]
    if not judged:
        print("Nothing to judge: no entry of sufficient length.")
        return 0

    pairs, shingle_count = find_pairs(judged, args.min_coverage, args.max_df)

    print(f"Entries found: {total}; judged: {len(judged)} "
          f"(the rest are shorter than {MIN_SHINGLES} distinct {args.shingle_size}-grams)")
    print(f"Distinct {args.shingle_size}-grams: {shingle_count}")
    print(f"Pairs with coverage >={args.min_coverage:.0%}: {len(pairs)}")

    if not pairs:
        print("\nWARNING: Empty is NOT proof that there are no duplicates: the method finds a retelling "
              "of text, not two entries about one subject in different words.")
        return 0

    shown = pairs if args.top == 0 else pairs[: args.top]
    print()
    for _, cov_a, cov_b, count, a, b in shown:
        left, right = judged[a], judged[b]
        print(f"{cov_a:>4.0%} / {cov_b:>4.0%}  shared {args.shingle_size}-grams: {count}")
        print(f"    {left.label}")
        print(f"      {left.where}")
        print(f"    {right.label}")
        print(f"      {right.where}")
        print()

    if args.top and len(pairs) > args.top:
        print(f"...{len(pairs) - args.top} more pairs below; the full list - with `--top 0`.")

    print("Coverage is the share of an entry's shingles found in the other. High coverage is a "
          "candidate, not a verdict: read both entries in full and decide - extend the existing "
          "one or file a neighbour.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
