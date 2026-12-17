#!/usr/bin/env python3
"""Judge reading witness: `judge_quote.py` and its merge into `gate.py`.

What it protects. Incident: the judge read the integration branch instead of the
feature branch, gave `25 / likely false-positive` => DROP => `gate: pass` on unfixed
code. The gate now compares the quote of the line the judge must return with the file
of ITS OWN tree. The test holds both sides of that check: a foreign read closes the
gate (E1, E2, E4, E5), an honest one does not (E7, F2 -- a small judge model wrapped
the correct line in backticks 2 times out of 2 and the gate falsely gave `blocked`).

Two halves:
- unit cases of `check_finding`/`check_quotes` -- one per state and boundary;
- `gate.py` runs in a sandbox (a copy of `gate.py`, `triage.py`, `judge_quote.py`,
  `sk_config.py` next to each other) -- where the gate outcome and the artifact write
  matter (I1, I2/W1, D2, I6).

Run: `python3 tests/test_judge_quote.py` (standalone, no pytest needed; also collectable by pytest).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

LIB_DIR = Path(__file__).resolve().parents[1] / "bin" / "lib"
sys.path.insert(0, str(LIB_DIR))
import judge_quote as jq  # noqa: E402
import triage  # noqa: E402

LINE = "    required = [f for f in findings if _is_required(f)]"
MAIN_LINE = "    required = findings"  # the same line "on main": a foreign tree
WITNESS = "src/witness.py"

CHECKS = []


def check(fn):
    CHECKS.append(fn)
    return fn


def tree(tmp: Path, text: str = f"first line\n{LINE}\nlast\n", path: str = WITNESS) -> Path:
    """A tree root with one witness file; line 2 is `LINE`."""
    target = tmp / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return tmp


def fnd(quote=LINE, line=2, severity="HIGH", **kw):
    base = {"id": "F1", "path": WITNESS, "line": 2, "severity": severity,
            "judge_score": 25, "description": "issue F1", "evidence_class": "code-read",
            "claim_type": "normative", "judge_quote_line": line, "judge_quote": quote}
    base.update(kw)
    return base


def state(finding, root):
    return jq.check_finding(finding, root)[0]


def expect(got, want, what):
    if got != want:
        raise AssertionError(f"{what}: got {got!r}, expected {want!r}")


# -- Unit: states of one finding ------------------------------------------------

@check
def e1_foreign_tree_is_mismatch(tmp):
    """E1: a quote of the line from `main` against the branch file => `mismatch` (the core of the incident)."""
    root = tree(tmp)
    expect(state(fnd(MAIN_LINE + " # long tail", 2), root), "mismatch", "foreign line")
    expect(state(fnd(), root), "match", "own line")


@check
def e2_missing_quote_or_line(tmp):
    """E2: CRITICAL/HIGH without a quote or with a bad number => `missing`, not a skip."""
    root = tree(tmp)
    for line in (None, 0, -3, True, 2.0, "2"):
        expect(state(fnd(line=line), root), "missing", f"judge_quote_line={line!r}")
    for quote in (None, 5, ["x"]):
        expect(state(fnd(quote=quote), root), "missing", f"judge_quote={quote!r}")


@check
def e4_line_past_eof(tmp):
    """E4: a number past the end of the file => `mismatch` (a tree of another length), not an exception."""
    root = tree(tmp)
    expect(state(fnd(line=99), root), "mismatch", "line 99")
    # A three-line file with a trailing \\n: "line 4" is the empty split tail, the
    # quote is not empty => mismatch, not IndexError.
    expect(state(fnd(line=4), root), "mismatch", "line = number of lines + 1")


@check
def e5_path_outside_root(tmp):
    """E5/I5: `..`, an absolute path, a symlink outward => `unverifiable`; the file is not opened."""
    outside = tmp / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text(f"x\n{LINE}\n", encoding="utf-8")
    root = tree(tmp / "repo")
    (root / "link").symlink_to(outside, target_is_directory=True)
    for path in ("../outside/secret.txt", str(outside / "secret.txt"), "link/secret.txt",
                 "src/../../outside/secret.txt", "", "  ", 7):
        # The line would match if the file had been opened: `unverifiable` proves it was not.
        expect(state(fnd(judge_quote_path=path), root), "unverifiable", f"path={path!r}")
    expect(state(fnd(judge_quote_path="src"), root), "unverifiable", "path to a directory")


@check
def e6_trivial_and_echo(tmp):
    """E6: a guessable quote (`}`) => `trivial`; a quote from `description` => `echo`."""
    root = tree(tmp, "}\nreturn nil\n" + LINE + "\n")
    expect(state(fnd("}", 1), root), "trivial", "`}`")
    # MIN_QUOTE_CHARS boundary: 7 non-blank chars -- trivial, 8 -- already checked.
    root7 = tree(tmp / "b", "abc defg\nabcd efgh\n")
    expect(state(fnd("abc defg", 1), root7), "trivial", "7 chars")
    expect(state(fnd("abcd efgh", 2), root7), "match", "8 chars")
    desc = f"The line `{LINE.strip()}` skips the check"
    expect(state(fnd(LINE, 3, description=desc), root), "echo", "echo of description")


@check
def e7_whitespace_normalized(tmp):
    """E7: tabs, CRLF and trailing blanks do not make an honest quote `mismatch`."""
    root = tree(tmp, "x\r\n\tvalue = compute(a,  b)   \r\ny\r\n")
    expect(state(fnd("value = compute(a, b)", 2), root), "match", "CRLF/tab/tail")


@check
def f2_judge_wrapping_is_unwrapped(tmp):
    """F2/D4: the judge's wrapping -- quotes, the Read prefix `  154\\t` -- does not break an honest quote."""
    root = tree(tmp)
    for quote in (f"`{LINE}`", f'"{LINE}"', f"'{LINE}'", f"     2\t{LINE}", f"   2\t`{LINE}`"):
        expect(state(fnd(quote), root), "match", f"wrapping {quote[:12]!r}")
    # The file line itself is in quotes: matches the original quote, without unwrapping.
    quoted = tree(tmp / "q", '[\n"value_with_quotes_inside",\n]\n')
    expect(state(fnd('"value_with_quotes_inside",', 2), quoted), "match", "quotes in the file")
    # Quotes do not pad up to the threshold and do not hide the echo.
    expect(state(fnd('"abc"', 2), root), "trivial", "quotes around a short one")
    expect(state(fnd(f"`{LINE}`", description=f"see {LINE.strip()}"), root), "echo",
           "echo in quotes")
    expect(state(fnd(f"`{MAIN_LINE} # long tail`"), root), "mismatch", "foreign line in quotes")


@check
def e9_non_utf8_file(tmp):
    """E9: a file with broken bytes => `unverifiable`, not UnicodeDecodeError."""
    (tmp / WITNESS).parent.mkdir(parents=True)
    (tmp / WITNESS).write_bytes(b"x\n\xff\xfe broken line here\n")
    expect(state(fnd("broken line here"), tmp), "unverifiable", "non-UTF-8")


@check
def e10_deleted_file_quotes_other_file(tmp):
    """E10: `path` is deleted entirely, `judge_quote_path` is another changed file => `match`."""
    root = tree(tmp)
    finding = fnd(path="src/deleted.go", judge_quote_path=WITNESS)
    expect(state(finding, root), "match", "quote from another file")
    # Explicit null = no field => fallback to `path`.
    expect(state(fnd(judge_quote_path=None), root), "match", "judge_quote_path: null")


# -- Unit: run result ------------------------------------------------------------

def quotes(tmp, data, prior=None, root=None):
    path = tmp / "in.json"
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return jq.check_quotes(path, root or tmp, prior)


@check
def e3_medium_not_required(tmp):
    """E3: without CRITICAL/HIGH => `not_required`; lower-case severity is checked (as in triage)."""
    tree(tmp)
    expect(quotes(tmp, {"findings": [fnd(None, None, "MEDIUM"), fnd(None, None, "LOW")]}),
           ("not_required", []), "MEDIUM/LOW without quotes")
    got = quotes(tmp, {"findings": [fnd(None, None, "high")]})[0]
    expect(got, "failed", "lower-case `high`")


@check
def d2_skip_after_fix_needs_trusted_prior(tmp):
    """F1/D2: `resolved_findings` skips the check only on top of a proven previous run.

    Catches the bypass via review-fix: an input after a fix on top of `quote_failed`
    gave `pass` on unverified quotes.
    """
    tree(tmp)
    data = {"findings": [fnd("totally different line text")], "resolved_findings": []}
    for prior in ("match", "not_required", "skipped_after_fix"):
        expect(quotes(tmp, data, prior), ("skipped_after_fix", []), f"prior={prior}")
    for prior in (None, "failed", "unavailable", "bogus", ["match"]):
        expect(quotes(tmp, data, prior)[0], "failed", f"prior={prior!r}")


@check
def f6_failures_carry_no_file_text(tmp):
    """F6/D3: `quote_failures` has no text of the file that was read -- only id/state/path/line."""
    tree(tmp, "x\nprivate_marker_line_from_ignored_file\n")
    _, failures = quotes(tmp, {"findings": [fnd("not the secret line at all")]})
    expect(sorted(failures[0]), ["id", "line", "path", "state"], "failure keys")
    expect("private_marker" in json.dumps(failures), False, "file text in the artifact")


@check
def i7_never_raises(tmp):
    """I7: junk in place of any field gives a state, not an exception (W1 starts here)."""
    tree(tmp)
    junk = [None, 0, -1, True, 1.5, float("nan"), 10 ** 26, "", "\x00", "a\udc80b", [], {}, [1]]
    for value in junk:
        for key in ("severity", "judge_quote", "judge_quote_line", "judge_quote_path",
                    "path", "description", "id"):
            jq.check_finding(fnd(**{key: value}), tmp)
            quotes(tmp, {"findings": [fnd(**{key: value})]})
        quotes(tmp, {"findings": value})
        quotes(tmp, {"findings": [value]})
    for raw in ("", "[]", "null", "{", '"x"', "1e999"):
        expect(quotes(tmp, raw)[0], "failed", f"input {raw!r}")
    expect(jq.check_quotes(tmp / "absent.json", tmp)[0], "failed", "no input file")


@check
def f5_surrogate_is_cleaned(tmp):
    """F5: a lone surrogate in `id`/`path` comes back as an encodable string."""
    tree(tmp)
    _, failures = quotes(tmp, {"findings": [fnd(id="F\udc80", judge_quote_path="a\udc80b")]})
    json.dumps(failures, ensure_ascii=False).encode("utf-8")  # would have raised before the fix


@check
def f5_emit_survives_surrogate(tmp):
    """F5, second line: `emit` writes the artifact even if a surrogate got past `_clean`
    (any other payload field coming from the model's input)."""
    import gate as gate_module
    out = tmp / "v.json"
    gate_module.emit({"gate": "blocked", "detail": "x\udc80y"}, out)
    expect(json.loads(out.read_text(encoding="utf-8"))["gate"], "blocked", "artifact written")


@check
def i3_required_matches_triage_matrix(tmp):
    """I3: `REQUIRED_SEVERITIES` = severities with FIX in `triage.MATRIX`.

    A matrix drift without editing the module fails towards fail-open: a new
    FIX severity would pass the gate without a quote.
    """
    with_fix = {sev for sev, row in triage.MATRIX.items() if "FIX" in row.values()}
    expect(set(jq.REQUIRED_SEVERITIES), with_fix, "REQUIRED_SEVERITIES")


@check
def cli_prints_json(tmp):
    """The `sk-judge-quote` entry point prints the run result as JSON and exits 1 on `failed`."""
    tree(tmp)
    (tmp / "in.json").write_text(json.dumps({"findings": [fnd()]}), encoding="utf-8")
    proc = subprocess.run([sys.executable, str(LIB_DIR / "judge_quote.py"),
                           str(tmp / "in.json"), "--root", str(tmp)],
                          capture_output=True, text=True, timeout=60)
    expect(proc.returncode, 0, "exit on match")
    expect(json.loads(proc.stdout)["quote_check"], "match", "quote_check")
    (tmp / "bad.json").write_text(json.dumps({"findings": [fnd("wrong line text here")]}),
                                  encoding="utf-8")
    proc = subprocess.run([sys.executable, str(LIB_DIR / "judge_quote.py"),
                           str(tmp / "bad.json"), "--root", str(tmp)],
                          capture_output=True, text=True, timeout=60)
    expect(proc.returncode, 1, "exit on failed")


# -- The gate in a sandbox ---------------------------------------------------------

def clean_env():
    return {k: v for k, v in os.environ.items()
            if not k.startswith(("SOLO_KANBAN_", "CLAUDE_PLUGIN_OPTION_"))
            and k != "CLAUDE_PROJECT_DIR"}


def gate(tmp, findings, *, module="real", prior=None, quote_text=LINE):
    """Run gate.py with its neighbours in `tmp/sb`. Returns (exit, artifact or None)."""
    sb = tmp / "sb"
    lib = sb / "bin" / "lib"
    lib.mkdir(parents=True)
    shutil.copy2(LIB_DIR / "gate.py", lib / "gate.py")
    shutil.copy2(LIB_DIR / "triage.py", lib / "triage.py")
    shutil.copy2(LIB_DIR / "sk_config.py", lib / "sk_config.py")
    if module == "real":
        shutil.copy2(LIB_DIR / "judge_quote.py", lib / "judge_quote.py")
    elif module is not None:
        (lib / "judge_quote.py").write_text(module, encoding="utf-8")
    tree(sb, f"first line\n{quote_text}\nlast\n")
    data = {"diff_loc": 100, "competencies": ["security"], "reviewer_model": "sonnet",
            "judge_model": "haiku", "coverage_unknown": [{"zone": "z"}]}
    data.update(findings)
    # ASCII escaping: the surrogate reaches the gate as `\udc80` in JSON, as from a model.
    (sb / "in.json").write_text(json.dumps(data), encoding="utf-8")
    out = sb / "out" / "review-verdict.json"
    if prior is not None:
        out.parent.mkdir()
        out.write_text(json.dumps({"quote_check": prior}), encoding="utf-8")
    proc = subprocess.run([sys.executable, str(lib / "gate.py"), "--findings", "in.json",
                           "--slug", "jq-selftest", "--emit", str(out)],
                          capture_output=True, text=True, timeout=60, cwd=str(sb),
                          env=clean_env())
    doc = json.loads(out.read_text(encoding="utf-8")) if out.exists() else None
    return proc.returncode, doc


def verdict(doc):
    return (doc["gate"], doc["reason"], doc["quote_check"]) if doc else None


@check
def gate_e1_drop_on_foreign_read_blocks(tmp):
    """E1 through the gate: HIGH/25 (DROP => triage `pass`) with a quote of a foreign tree => `blocked`."""
    code, doc = gate(tmp, {"findings": [fnd(MAIN_LINE + " # long tail")]})
    expect(verdict(doc), ("blocked", "quote_failed", "failed"), "outcome")
    expect(code, 2, "exit")
    expect("pass" in doc["detail"], True, "triage outcome kept in detail")


@check
def gate_i1_match_keeps_triage_outcome(tmp):
    """I1: a correct quote does not change the triage outcome -- HIGH/75 stays `fix_required`."""
    _, doc = gate(tmp, {"findings": [fnd(f"`{LINE}`", judge_score=75)]})
    expect(verdict(doc), ("fix_required", "triage_fix_required", "match"), "outcome")


@check
def gate_e2_defer_without_quote_blocks(tmp):
    """E2 through the gate: HIGH/50 (DEFER) without a quote => `blocked`/`quote_failed` -- the P3 hole."""
    finding = fnd(judge_score=50)
    del finding["judge_quote"], finding["judge_quote_line"]
    _, doc = gate(tmp, {"findings": [finding]})
    expect(verdict(doc), ("blocked", "quote_failed", "failed"), "outcome")
    expect(doc["quote_failures"][0]["state"], "missing", "state")


@check
def gate_i2_unavailable_module_blocks_with_artifact(tmp):
    """I2/W1: the module is not next to it => `blocked`/`quote_unavailable`, artifact written."""
    code, doc = gate(tmp, {"findings": [fnd()]}, module=None)
    expect(verdict(doc), ("blocked", "quote_unavailable", "unavailable"), "outcome")
    expect(code, 2, "exit")


@check
def gate_f4_module_without_entrypoint(tmp):
    """F4: a neighbour without `check_quotes` => `unavailable` and an artifact, not AttributeError before emit."""
    _, doc = gate(tmp, {"findings": [fnd()]}, module="X = 1\n")
    expect(verdict(doc), ("blocked", "quote_unavailable", "unavailable"), "outcome")


@check
def gate_f5_surrogate_still_writes_artifact(tmp):
    """F5/W1: a surrogate in the input does not break the artifact write."""
    _, doc = gate(tmp, {"findings": [fnd("wrong line text here", judge_quote_path="a\udc80b")]})
    expect(verdict(doc), ("blocked", "quote_failed", "failed"), "outcome")


@check
def gate_d2_after_fix(tmp):
    """F1/D2 through the gate: previous `failed` => the check runs; previous `match` => skipped."""
    data = {"findings": [fnd("wrong line text here")], "resolved_findings": []}
    _, doc = gate(tmp / "a", data, prior="failed")
    expect(verdict(doc), ("blocked", "quote_failed", "failed"), "on top of failed")
    _, doc = gate(tmp / "b", data, prior="match")
    expect(verdict(doc)[2], "skipped_after_fix", "on top of match")
    _, doc = gate(tmp / "c", data)
    expect(verdict(doc)[2], "failed", "without a previous artifact")


@check
def gate_early_blocked_keeps_reason(tmp):
    """D1 phase 2: on an early `blocked` (broken input) `reason` is not overwritten by `quote_failed`."""
    sb = tmp / "x"
    _, doc = gate(sb, {"findings": "not a list"})
    expect(doc["gate"], "blocked", "gate")
    expect(doc["reason"].startswith("triage_"), True, f"reason={doc['reason']}")
    expect("judge quotes not confirmed" in doc["detail"], True, "quote failure in detail")


def main() -> int:
    failures = 0
    for fn in CHECKS:
        with tempfile.TemporaryDirectory() as tmp:
            try:
                fn(Path(tmp).resolve())
            except Exception as exc:  # noqa: BLE001 -- a per-case report, not a traceback
                failures += 1
                print(f"FAIL {fn.__name__}: {type(exc).__name__}: {exc}")
                continue
        print(f"ok   {fn.__name__}")
    print(f"\nTOTAL: {len(CHECKS) - failures}/{len(CHECKS)} passed")
    return 1 if failures else 0


def test_judge_quote_checks():
    """pytest entry point: every check must pass."""
    assert main() == 0


if __name__ == "__main__":
    sys.exit(main())
