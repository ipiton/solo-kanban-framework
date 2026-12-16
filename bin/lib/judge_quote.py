"""Witness of the deep-review judge's reading: a verbatim quote of a line from the reviewed tree.

Why. `check_tree` in `gate.py` catches a gate run from a foreign tree, but not a
judge that read a foreign tree: no finding field is derived from its reads. The
failure mode: the judge read the integration branch instead of the feature branch
and gave `25 / likely false-positive` => DROP => `gate: pass` on unfixed code. A
quote of a line whose number was chosen by the orchestrator among the lines changed
by the diff makes such a read observable: on a foreign tree the line is different
or missing.

Mandatory only where a tree error opens the gate -- the severities that have FIX in
`triage.MATRIX`. A falsely high score only causes an extra fix, i.e. is fail-safe,
and needs no quote.

Finding contract:
  `judge_quote_line` (int >= 1), `judge_quote` (str) -- mandatory for CRITICAL/HIGH;
  `judge_quote_path` (str) -- optional, defaults to the finding's `path`.

No function of this module raises: the gate must write the artifact in every
outcome (invariant W1), and the input is written by a model. Any surprise in the
input is a failed check, i.e. `blocked`, not a traceback.
"""
import json
import re
from pathlib import Path

# In sync with `triage.MATRIX`: the severities that have FIX. The link is held by a
# test, not by an import: this module must not depend on triage being importable.
REQUIRED_SEVERITIES = ("CRITICAL", "HIGH")

# Shorter -- a quote could be guessed without opening the file (`}`, `return nil`).
MIN_QUOTE_CHARS = 8

# Max length of the error text in the outer `except`: a diagnostic, not a dump.
DETAIL_MAX_CHARS = 200

# Outcomes of the previous run after which a review-fix input may skip the check:
# the quotes were already proven (or not required). `skipped_after_fix` is only
# issued on top of those, so it is transitive.
TRUSTED_PRIOR = ("match", "not_required", "skipped_after_fix")

# Wrapping an honest judge adds to a line: the `cat -n`/Read prefix (`  154\t`)
# and one pair of backticks or quotes around the text.
_LINE_NO_PREFIX = re.compile(r"^\s*\d+\t")
_WRAPPERS = ("`", '"', "'")


def normalize(text: str) -> str:
    """Collapse any whitespace: tabs, CRLF and trailing spaces do not change the line's meaning."""
    return " ".join(text.split())


def unwrap(quote: str) -> str:
    """A quote without the judge's wrapping: the Read line number and one pair of quotes.

    A small judge model returned a correct line in backticks => `mismatch` on an
    honest read. The comparison is made both with the original quote and with the
    cleaned one (`check_finding`), so a file line that itself starts with a quote
    also matches.
    """
    text = _LINE_NO_PREFIX.sub("", quote, count=1).strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in _WRAPPERS:
        text = text[1:-1]
    return text


def _clean(value):
    """A string from the input fit for the artifact: a lone surrogate must not break the write."""
    if not isinstance(value, str):
        return value
    return value.encode("utf-8", "backslashreplace").decode("utf-8")


def _resolve_inside(root: Path, rel):
    """A path inside the tree root, or None. No file is opened outside (Spec I5).

    `resolve()` expands both `..` and symlinks -- so the check runs on the final
    path, not on the string from the input.
    """
    if not isinstance(rel, str) or not rel.strip():
        return None
    try:
        if Path(rel).is_absolute():
            return None
        base = root.resolve()
        target = (base / rel).resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    if target != base and base not in target.parents:
        return None
    return target


def _read_line(target: Path, number: int):
    """(state, line). `mismatch` with None -- the number is past the end of the file.

    Split only on `\\n`: `splitlines()` also splits on `\\x0c`, `\\u2028`, and the
    numbers would diverge from the editor's and `grep -n`'s. `\\r` is removed by normalization.
    """
    try:
        if not target.is_file():
            return "unverifiable", None
        lines = target.read_bytes().decode("utf-8").split("\n")
    except (OSError, UnicodeDecodeError, ValueError):
        return "unverifiable", None
    if number > len(lines):
        # A foreign tree is shorter or longer -- a signal, not an input error.
        return "mismatch", None
    return "ok", lines[number - 1]


def check_finding(finding: dict, root: Path):
    """(state, quote path, number).

    States: `match` / `missing` / `trivial` / `echo` / `mismatch` / `unverifiable`.
    The line that was read does not go into the result: the path comes from the
    model's input, and the text of any file inside the root (including gitignored
    env files) would end up in a committed artifact. The operator reads
    `path:line` themselves.
    """
    path = finding.get("judge_quote_path")
    if path is None:  # explicit null in JSON = no field
        path = finding.get("path")
    line = finding.get("judge_quote_line")
    quote = finding.get("judge_quote")
    shown_path = path if isinstance(path, str) else None
    shown_line = line if isinstance(line, int) and not isinstance(line, bool) else None

    if shown_line is None or shown_line < 1 or not isinstance(quote, str):
        return "missing", shown_path, shown_line
    # Thresholds judge the cleaned quote: quote marks must not pad it up to MIN_QUOTE_CHARS.
    wanted = normalize(unwrap(quote))
    if len(wanted.replace(" ", "")) < MIN_QUOTE_CHARS:
        return "trivial", shown_path, shown_line
    description = finding.get("description")
    if isinstance(description, str) and wanted in normalize(description):
        return "echo", shown_path, shown_line

    target = _resolve_inside(root, path)
    if target is None:
        return "unverifiable", shown_path, shown_line
    state, actual = _read_line(target, shown_line)
    if state != "ok":
        return state, shown_path, shown_line
    if normalize(actual) in (wanted, normalize(quote)):
        return "match", shown_path, shown_line
    return "mismatch", shown_path, shown_line


def _is_required(finding) -> bool:
    severity = finding.get("severity") if isinstance(finding, dict) else None
    # `.upper()` -- as in triage: otherwise `high` would slip past the check.
    return isinstance(severity, str) and severity.upper() in REQUIRED_SEVERITIES


def _failure(fid, state, path, line) -> dict:
    return {"id": _clean(fid) if isinstance(fid, (str, int)) and not isinstance(fid, bool) else None,
            "state": state, "path": _clean(path), "line": line}


def check_quotes(findings_path: Path, root: Path, prior=None):
    """(quote_check, quote_failures) for a run.

    quote_check: `not_required` / `match` / `failed` / `skipped_after_fix`.
    `prior` -- the `quote_check` of the artifact this run will overwrite (None -- none).
    An unreadable input or one of the wrong shape is `failed`: silence here would be fail-open.
    """
    try:
        return _check_quotes(findings_path, root, prior)
    except Exception as exc:  # last line of W1: the module does not crash the gate
        return "failed", [_failure(None, "unverifiable", None, None)
                          | {"detail": _clean(f"{type(exc).__name__}: {exc}"[:DETAIL_MAX_CHARS])}]


def _check_quotes(findings_path: Path, root: Path, prior):
    try:
        data = json.loads(Path(findings_path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return "failed", [_failure(None, "unverifiable", None, None)]
    if not isinstance(data, dict):
        return "failed", [_failure(None, "unverifiable", None, None)]
    # Input after review-fix: lines are shifted by the fix, and the check is skipped
    # -- but only if the previous run PROVED the quotes. The `resolved_findings` key
    # alone cannot be a skip: review-fix on top of `quote_failed` would give `pass`
    # on an unverified read. Otherwise -- the ordinary check of the remaining
    # findings: fixed ones are removed from the input (a conservative outcome), and
    # DROPs from a foreign tree still turn red.
    if "resolved_findings" in data and prior in TRUSTED_PRIOR:
        return "skipped_after_fix", []
    findings = data.get("findings")
    if not isinstance(findings, list):
        return "failed", [_failure(None, "unverifiable", None, None)]

    required = [f for f in findings if _is_required(f)]
    if not required:
        return "not_required", []
    failures = []
    for finding in required:
        state, path, line = check_finding(finding, root)
        if state != "match":
            failures.append(_failure(finding.get("id"), state, path, line))
    return ("failed" if failures else "match"), failures


def main(argv=None) -> int:
    """CLI: `sk-judge-quote <findings.json> [--root DIR] [--prior STATE]` -- print the result as JSON.

    Diagnostic entry point; the gate calls `check_quotes` directly. Exit 0 for
    `match` / `not_required` / `skipped_after_fix`, 1 for `failed`.
    """
    import argparse
    import sys
    parser = argparse.ArgumentParser(
        prog="sk-judge-quote",
        description="Check the judge's verbatim line quotes of CRITICAL/HIGH findings "
                    "against the files of the tree. Prints {quote_check, quote_failures} as JSON.")
    parser.add_argument("findings", help="findings JSON (same input as sk-review-gate)")
    parser.add_argument("--root", default=".", help="tree root the quotes are checked against (default: cwd)")
    parser.add_argument("--prior", default=None,
                        help="quote_check of the previous artifact (enables skipped_after_fix)")
    args = parser.parse_args(argv)
    check, failures = check_quotes(Path(args.findings), Path(args.root), args.prior)
    json.dump({"quote_check": check, "quote_failures": failures}, sys.stdout,
              ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 1 if check == "failed" else 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
